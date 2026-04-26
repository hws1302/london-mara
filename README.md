# London Marathon results scraper

![Projected finish distribution evolving over the course](output/projected_with_map_2026.gif)

Scrapes every finisher from [results.tcslondonmarathon.com](https://results.tcslondonmarathon.com/) — overall placings plus the 10 official splits per runner — into typed, resumable JSONL files plus a flat CSV. The animation above is built from a 2026 scrape.

## The projection

For any distance *d* along the course, each runner's projected finish assumes they hold the average pace they've run so far:

$$\text{projected}(d) = \frac{\text{elapsed}(d)}{d} \cdot 42.195$$

Between split points (5K, 10K, …, 40K, Finish) elapsed time is linearly interpolated — pace is held constant within a segment. Sweeping *d* from the gun to the finish gives a smoothly evolving distribution of projected finish times across the whole field. The closing 2-second hold compares the projection at 5K (amber) against where everyone actually finished (blue) — the gap is the field's collective positive split.

Full pipeline lives in [animations.ipynb](animations.ipynb).

## Data shape

After a run, `data/` contains:

```
individuals_<year>.jsonl   one Individual per finisher
splits_<year>.jsonl        one RunnerResult per finisher (Individual embedded + 10 splits)
failures_<year>.jsonl      one FailedFetch per error, if any
runners_<year>.csv         flat join: 10 base fields + 10 splits × 6 fields = 70 columns
```

Pydantic v2 schemas in [models.py](models.py). One row of the CSV:

| idp | name | runner_number | event | category | club | place_overall | place_gender | place_category | finish_time | 5K_time_of_day | 5K_elapsed | 5K_diff | 5K_min_per_km | 5K_kmh | 5K_place | … | Finish_place |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `XXXXXXXXXXXXXX` | `Bloggs, Joe (GBR)` | `12345` | `Mass` | `18-39` | *(null)* | `5000` | `700` | `500` | `03:30:00` | `10:15:00` | `00:25:00` | `25:00` | `05:00` | `12.00` | `1500` | … | `700` |

Times are kept as `HH:MM:SS` strings — parse to `timedelta` downstream if you need to compute with them.

## Run

Uses [`uv`](https://github.com/astral-sh/uv); no venv setup needed.

```bash
uv run python scraper.py --year 2026
```

Full run is 1–3 hours. Smoke test first:

```bash
uv run python scraper.py --year 2026 --max-pages 1 --results-per-page 25
```

Re-running picks up where it left off — any runner already in `splits_<year>.jsonl` is skipped.
