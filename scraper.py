import argparse
import asyncio
import re
from datetime import datetime, timezone

import aiohttp
from bs4 import BeautifulSoup
from pydantic import ValidationError

from models import FailedFetch, Individual, RunnerResult, Split
from storage import (
    YearPaths,
    append_jsonl,
    export_csv,
    load_jsonl,
    write_jsonl,
)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; research-scraper/1.0)"}
ALLOWED_PAGE_SIZES = (25, 50, 100, 1000)


def base_url(year: int) -> str:
    return f"https://results.tcslondonmarathon.com/{year}/"


def _cell_text(li, selector):
    el = li.select_one(selector)
    if not el:
        return None
    for lbl in el.select(".visible-xs-block, .visible-xs-inline, .list-label"):
        lbl.extract()
    text = el.get_text(" ", strip=True)
    return text or None


def parse_list_page(html: str) -> list[Individual]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[Individual] = []
    for li in soup.select('li[class*="event-"][class*="list-group-item"]'):
        link = li.select_one('a[href*="idp="]')
        if not link:
            continue
        m = re.search(r"idp=([A-Z0-9]+)", link.get("href", ""))
        if not m:
            continue
        idp = m.group(1)

        places = li.select(".type-place")
        name_el = li.select_one(".type-fullname")

        try:
            out.append(
                Individual(
                    idp=idp,
                    name=name_el.get_text(strip=True) if name_el else "",
                    runner_number=_cell_text(li, ".type-field:not(.hidden-xs)") or "",
                    event=_cell_text(li, ".type-event_name") or "",
                    category=_cell_text(li, ".type-age_class") or "",
                    club=_cell_text(li, ".type-field.hidden-xs"),
                    place_overall=places[0].get_text(strip=True) if len(places) > 0 else None,
                    place_gender=places[1].get_text(strip=True) if len(places) > 1 else None,
                    place_category=places[2].get_text(strip=True) if len(places) > 2 else None,
                    finish_time=_cell_text(li, ".split.type-time:not(.hidden-xs)"),
                )
            )
        except ValidationError as e:
            print(f"  WARN: skipping list row idp={idp}: {e.errors()[0]}")
    return out


def parse_splits(html: str) -> list[Split]:
    soup = BeautifulSoup(html, "html.parser")
    splits: list[Split] = []
    for table in soup.find_all("table"):
        header = table.find("th", class_="desc")
        if not header or header.get_text(strip=True) != "Split":
            continue
        for row in table.select("tbody tr"):
            cells = row.find_all(["th", "td"])
            if len(cells) < 7:
                continue
            distance = cells[0].get_text(strip=True)
            splits.append(
                Split(
                    distance=distance,
                    time_of_day=cells[1].get_text(strip=True),
                    elapsed=cells[2].get_text(strip=True),
                    diff=cells[3].get_text(strip=True),
                    min_per_km=cells[4].get_text(strip=True),
                    kmh=cells[5].get_text(strip=True),
                    place=cells[6].get_text(strip=True),
                )
            )
        break
    return splits


async def fetch_list_page(session, url, page, num_results):
    params = {
        "content": "list",
        "fpid": "search",
        "pid": "search",
        "lang": "EN_CAP",
        "event": "ALL",
        "num_results": num_results,
        "page": page,
    }
    async with session.get(url, params=params) as resp:
        resp.raise_for_status()
        html = await resp.text()
    return parse_list_page(html)


async def scrape_list_pages(session, url, max_pages, num_results):
    individuals: list[Individual] = []
    page = 1
    while True:
        if max_pages and page > max_pages:
            break
        rows = await fetch_list_page(session, url, page, num_results)
        if not rows:
            break
        individuals.extend(rows)
        print(f"  list page {page}: {len(rows)} runners (total {len(individuals)})")
        page += 1
    return individuals


async def fetch_detail_with_retry(session, url, sem, ind, max_attempts=3):
    async with sem:
        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                async with session.get(
                    url,
                    params={"content": "detail", "idp": ind.idp, "lang": "EN_CAP"},
                ) as resp:
                    resp.raise_for_status()
                    html = await resp.text()
                splits = parse_splits(html)
                return "ok", RunnerResult(individual=ind, splits=splits)
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                last_exc = e
                if attempt < max_attempts:
                    await asyncio.sleep(4 ** (attempt - 1))  # 1s, 4s, 16s
            except ValidationError as e:
                # parse hit an unexpected value — don't retry, log and move on
                return "fail", FailedFetch(
                    idp=ind.idp,
                    name=ind.name,
                    error_type="ValidationError",
                    error_message=str(e.errors()[0])[:500],
                    attempts=attempt,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                )
        return "fail", FailedFetch(
            idp=ind.idp,
            name=ind.name,
            error_type=type(last_exc).__name__ if last_exc else "Unknown",
            error_message=str(last_exc)[:500] if last_exc else "",
            attempts=max_attempts,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2026,
                    help="Race year (drives source URL and output filenames).")
    ap.add_argument("--max-pages", type=int, default=None)
    ap.add_argument("--max-detail", type=int, default=None)
    ap.add_argument("--results-per-page", type=int, default=1000)
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--skip-export", action="store_true")
    args = ap.parse_args()

    if args.results_per_page not in ALLOWED_PAGE_SIZES:
        raise SystemExit(
            f"--results-per-page must be one of {ALLOWED_PAGE_SIZES} "
            f"(others are silently clamped to 25 by the platform)"
        )

    paths = YearPaths.for_year(args.year)
    url = base_url(args.year)
    print(f"=== Year {args.year}  ·  source {url} ===")

    timeout = aiohttp.ClientTimeout(total=30)
    connector = aiohttp.TCPConnector(limit=args.concurrency)
    async with aiohttp.ClientSession(
        headers=HEADERS, timeout=timeout, connector=connector
    ) as session:
        if paths.individuals.exists():
            individuals = list(load_jsonl(paths.individuals, Individual))
            print(f"Loaded {len(individuals)} individuals from {paths.individuals}")
        else:
            print("=== Step 1: list pages ===")
            individuals = await scrape_list_pages(
                session, url, args.max_pages, args.results_per_page
            )
            write_jsonl(paths.individuals, individuals)
            print(f"Wrote {len(individuals)} individuals to {paths.individuals}")

        done = {r.individual.idp for r in load_jsonl(paths.splits, RunnerResult)}
        todo = [i for i in individuals if i.idp not in done]
        if args.max_detail:
            todo = todo[: args.max_detail]
        print(f"=== Step 2: details ===  done={len(done)}  todo={len(todo)}")

        sem = asyncio.Semaphore(args.concurrency)
        tasks = [
            asyncio.create_task(fetch_detail_with_retry(session, url, sem, ind))
            for ind in todo
        ]
        ok = fail = 0
        for i, coro in enumerate(asyncio.as_completed(tasks), 1):
            status, payload = await coro
            if status == "ok":
                append_jsonl(paths.splits, payload)
                ok += 1
            else:
                append_jsonl(paths.failures, payload)
                fail += 1
            if i % 100 == 0 or i == len(tasks):
                print(f"  {i}/{len(tasks)}  ok={ok}  fail={fail}")

        if not args.skip_export:
            print("=== Step 3: export CSV ===")
            n = export_csv(paths)
            print(f"Wrote {n} rows to {paths.csv}")


if __name__ == "__main__":
    asyncio.run(main())
