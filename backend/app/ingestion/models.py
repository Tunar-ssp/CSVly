"""Pydantic models describing an ingested dataset and its profile."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class SemanticType(StrEnum):
    INTEGER = "integer"
    FLOAT = "float"
    NUMERIC_TEXT = "numeric_text"  # numbers stored as strings ("1 200,50", "$40")
    DATETIME = "datetime"
    DATE_TEXT = "date_text"  # dates stored as strings
    BOOLEAN = "boolean"
    CATEGORICAL = "categorical"
    TEXT = "text"
    IDENTIFIER = "identifier"  # high-cardinality unique-ish column
    CONSTANT = "constant"
    EMPTY = "empty"  # all null


class IngestWarning(BaseModel):
    """A typed, translatable warning. `key` maps to frontend i18n."""

    key: str
    column: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    severity: str = "warning"  # info | warning


class ColumnProfile(BaseModel):
    name: str
    dtype: str  # raw Polars dtype string
    semantic_type: SemanticType
    null_count: int
    null_pct: float
    unique_count: int | None = None
    # numeric stats
    min: Any | None = None
    max: Any | None = None
    mean: float | None = None
    std: float | None = None
    # categorical / text
    top_values: list[dict[str, Any]] | None = None  # [{value, count}]
    sample_values: list[str] | None = None


class FileMeta(BaseModel):
    filename: str
    size_bytes: int
    format: str  # csv | excel
    encoding: str | None = None
    separator: str | None = None
    sheet_name: str | None = None
    lazy_profiled: bool = False


class DataProfile(BaseModel):
    file: FileMeta
    row_count: int
    column_count: int
    duplicate_row_count: int
    columns: list[ColumnProfile]
    warnings: list[IngestWarning] = Field(default_factory=list)
    date_range: dict[str, str] | None = None  # {column, min, max} of primary date col

    def to_llm_json(self, max_columns: int = 60) -> dict[str, Any]:
        """Compact representation injected into the LLM system prompt."""
        cols = []
        for c in self.columns[:max_columns]:
            entry: dict[str, Any] = {
                "name": c.name,
                "type": c.semantic_type.value,
                "dtype": c.dtype,
                "nulls": c.null_count,
            }
            if c.unique_count is not None:
                entry["unique"] = c.unique_count
            if c.mean is not None:
                entry["stats"] = {"min": c.min, "max": c.max, "mean": round(c.mean, 4)}
            elif c.min is not None:
                entry["range"] = [str(c.min), str(c.max)]
            if c.top_values:
                entry["top"] = [
                    {"v": str(t["value"])[:60], "n": t["count"]} for t in c.top_values[:5]
                ]
            elif c.sample_values:
                entry["samples"] = [s[:60] for s in c.sample_values[:3]]
            cols.append(entry)
        return {
            "rows": self.row_count,
            "columns": self.column_count,
            "duplicate_rows": self.duplicate_row_count,
            "fields": cols,
            "warnings": [
                {"key": w.key, "column": w.column, **w.params} for w in self.warnings[:20]
            ],
            "truncated_columns": max(0, self.column_count - max_columns),
        }


class NeedsSheetChoice(BaseModel):
    """Returned when an Excel workbook has multiple sheets."""

    sheets: list[str]
