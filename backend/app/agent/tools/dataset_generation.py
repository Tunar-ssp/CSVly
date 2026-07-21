"""Generate a synthetic dataset when the user has nothing uploaded yet.

Not a MutationTool/AnalysisTool — like revert_to_version, this is a special
tool dispatched directly by the orchestrator because it creates a whole new
session dataset (a fresh v0), not a transform of an existing one. Only
offered in the system prompt/declarations while the session has no data.
"""

from __future__ import annotations

import random
from typing import Any

import polars as pl
from faker import Faker

GENERATE_DATASET_TOOL_NAME = "generate_sample_dataset"

_KINDS = {
    "name",
    "email",
    "company",
    "city",
    "country",
    "date",
    "integer",
    "float",
    "category",
    "boolean",
    "id",
}

GENERATE_DATASET_DECLARATION = {
    "name": GENERATE_DATASET_TOOL_NAME,
    "description": (
        "Create a real, working synthetic dataset directly in the app so the user can "
        "immediately explore/analyze it. Use this whenever the user asks for sample, test, "
        "example, or fake data and no file is uploaded yet. Never respond by just printing "
        "a CSV as text — always call this tool instead."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "columns": {
                "type": "array",
                "description": "The columns to generate, in order",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "kind": {"type": "string", "enum": sorted(_KINDS)},
                        "categories": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Only for kind='category': the allowed values to pick from",
                        },
                        "min": {"type": "number", "description": "Only for integer/float, default 0"},
                        "max": {"type": "number", "description": "Only for integer/float, default 1000"},
                    },
                    "required": ["name", "kind"],
                },
            },
            "row_count": {"type": "integer", "description": "Number of rows, default 100, max 5000"},
            "filename": {
                "type": "string",
                "description": "A descriptive file name, e.g. 'sample_sales.csv'",
            },
        },
        "required": ["columns"],
    },
}


class DatasetSpecError(Exception):
    """Invalid generation spec; message is fed back to the LLM verbatim."""


def generate_dataframe(columns: list[dict[str, Any]], row_count: Any) -> pl.DataFrame:
    if not columns:
        raise DatasetSpecError("'columns' must be a non-empty list.")
    try:
        n = max(1, min(int(row_count or 100), 5000))
    except (TypeError, ValueError):
        raise DatasetSpecError("'row_count' must be an integer.") from None

    fake = Faker()
    Faker.seed(random.randint(0, 1_000_000))
    data: dict[str, list[Any]] = {}
    seen: set[str] = set()
    for col in columns:
        name, kind = col.get("name"), col.get("kind")
        if not name or kind not in _KINDS:
            raise DatasetSpecError(
                f"Column {col!r} needs a 'name' and a 'kind' in {sorted(_KINDS)}."
            )
        if name in seen:
            raise DatasetSpecError(f"Duplicate column name {name!r}.")
        seen.add(name)
        try:
            data[name] = _column(fake, kind, col, n)
        except DatasetSpecError:
            raise
        except Exception as e:
            raise DatasetSpecError(f"Could not generate column {name!r} ({kind}): {e}") from e
    return pl.DataFrame(data)


def _column(fake: Faker, kind: str, spec: dict[str, Any], n: int) -> list[Any]:
    if kind == "name":
        return [fake.name() for _ in range(n)]
    if kind == "email":
        return [fake.unique.email() for _ in range(n)]
    if kind == "company":
        return [fake.company() for _ in range(n)]
    if kind == "city":
        return [fake.city() for _ in range(n)]
    if kind == "country":
        return [fake.country() for _ in range(n)]
    if kind == "date":
        return [fake.date_between(start_date="-3y", end_date="today") for _ in range(n)]
    if kind == "boolean":
        return [random.choice([True, False]) for _ in range(n)]
    if kind == "id":
        return list(range(1, n + 1))
    if kind == "category":
        categories = spec.get("categories") or ["A", "B", "C"]
        if not isinstance(categories, list) or not categories:
            raise DatasetSpecError(f"'categories' for {spec.get('name')!r} must be a non-empty list.")
        return [random.choice(categories) for _ in range(n)]
    if kind == "integer":
        lo, hi = int(spec.get("min", 0)), int(spec.get("max", 1000))
        if lo > hi:
            raise DatasetSpecError(f"'min' must be <= 'max' for {spec.get('name')!r}.")
        return [random.randint(lo, hi) for _ in range(n)]
    # float
    lo, hi = float(spec.get("min", 0)), float(spec.get("max", 1000))
    if lo > hi:
        raise DatasetSpecError(f"'min' must be <= 'max' for {spec.get('name')!r}.")
    return [round(random.uniform(lo, hi), 2) for _ in range(n)]
