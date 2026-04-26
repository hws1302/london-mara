import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Type, TypeVar

from pydantic import BaseModel

from models import (
    SPLIT_DISTANCES,
    FailedFetch,
    Individual,
    RunnerResult,
    Split,
)

DATA_DIR = Path("data")

M = TypeVar("M", bound=BaseModel)


@dataclass(frozen=True)
class YearPaths:
    year: int
    individuals: Path
    splits: Path
    failures: Path
    csv: Path

    @classmethod
    def for_year(cls, year: int, data_dir: Path = DATA_DIR) -> "YearPaths":
        return cls(
            year=year,
            individuals=data_dir / f"individuals_{year}.jsonl",
            splits=data_dir / f"splits_{year}.jsonl",
            failures=data_dir / f"failures_{year}.jsonl",
            csv=data_dir / f"runners_{year}.csv",
        )


def append_jsonl(path: Path, model: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(model.model_dump_json() + "\n")


def write_jsonl(path: Path, models: list[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for m in models:
            f.write(m.model_dump_json() + "\n")


def load_jsonl(path: Path, model_cls: Type[M]) -> Iterator[M]:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            yield model_cls.model_validate_json(line)


SPLIT_FIELDS = ("time_of_day", "elapsed", "diff", "min_per_km", "kmh", "place")


def _flatten(result: RunnerResult) -> dict:
    ind = result.individual
    row: dict = {
        "idp": ind.idp,
        "name": ind.name,
        "runner_number": ind.runner_number,
        "event": ind.event,
        "category": ind.category,
        "club": ind.club,
        "place_overall": ind.place_overall,
        "place_gender": ind.place_gender,
        "place_category": ind.place_category,
        "finish_time": ind.finish_time,
    }
    by_distance = {s.distance: s for s in result.splits}
    for d in SPLIT_DISTANCES:
        s = by_distance.get(d)
        for f in SPLIT_FIELDS:
            row[f"{d}_{f}"] = getattr(s, f) if s else None
    return row


def export_csv(paths: YearPaths) -> int:
    """Join individuals + splits jsonl, write a flat CSV. Returns row count."""
    individuals: dict[str, Individual] = {
        i.idp: i for i in load_jsonl(paths.individuals, Individual)
    }
    results_by_idp: dict[str, RunnerResult] = {
        r.individual.idp: r for r in load_jsonl(paths.splits, RunnerResult)
    }

    fieldnames = [
        "idp", "name", "runner_number", "event", "category", "club",
        "place_overall", "place_gender", "place_category", "finish_time",
    ] + [f"{d}_{f}" for d in SPLIT_DISTANCES for f in SPLIT_FIELDS]

    paths.csv.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with paths.csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for idp, ind in individuals.items():
            result = results_by_idp.get(idp) or RunnerResult(individual=ind, splits=[])
            writer.writerow(_flatten(result))
            n += 1
    return n
