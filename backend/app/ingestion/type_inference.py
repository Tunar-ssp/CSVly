"""Semantic type inference beyond raw Polars dtypes.

Detects numbers stored as text, dates stored as text, boolean-ish columns,
identifiers, constants, and empty columns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import polars as pl

from app.ingestion.models import SemanticType

SAMPLE_SIZE = 2_000

# "1 200,50" / "$1,200.50" / "40 AZN" / "-3.5%"
_NUMERIC_TEXT_RE = re.compile(
    r"^\s*[-+]?[$€₼£]?\s*\d{1,3}([ ,. ]?\d{3})*([.,]\d+)?\s*(%|[A-Za-z]{1,4})?\s*$"
)
_DATE_TEXT_RES = [
    re.compile(r"^\d{4}-\d{1,2}-\d{1,2}([ T].*)?$"),  # ISO
    re.compile(r"^\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$"),  # DMY / MDY
    re.compile(r"^\d{1,2}\s+[A-Za-zА-Яа-яƏəİıÖöÜüĞğŞşÇç]{3,}\s+\d{4}$"),  # 12 Jan 2025
]
_BOOL_SETS = [
    {"true", "false"},
    {"yes", "no"},
    {"y", "n"},
    {"0", "1"},
    {"bəli", "xeyr"},
    {"hə", "yox"},
]


@dataclass
class ColumnSemantics:
    name: str
    semantic_type: SemanticType
    numeric_text_ratio: float = 0.0
    date_text_ratio: float = 0.0


def _classify_string_column(values: list[str]) -> tuple[SemanticType, float, float]:
    non_empty = [v.strip() for v in values if v and v.strip()]
    if not non_empty:
        return SemanticType.EMPTY, 0.0, 0.0

    numeric_hits = sum(1 for v in non_empty if _NUMERIC_TEXT_RE.match(v))
    date_hits = sum(1 for v in non_empty if any(rx.match(v) for rx in _DATE_TEXT_RES))
    n = len(non_empty)
    numeric_ratio, date_ratio = numeric_hits / n, date_hits / n

    lowered = {v.lower() for v in non_empty}
    if any(lowered <= bs for bs in _BOOL_SETS) and len(lowered) > 0:
        return SemanticType.BOOLEAN, numeric_ratio, date_ratio
    if date_ratio >= 0.9:
        return SemanticType.DATE_TEXT, numeric_ratio, date_ratio
    if numeric_ratio >= 0.9:
        return SemanticType.NUMERIC_TEXT, numeric_ratio, date_ratio

    unique_ratio = len(set(non_empty)) / n
    if unique_ratio > 0.95 and n >= 50:
        return SemanticType.IDENTIFIER, numeric_ratio, date_ratio
    if unique_ratio <= 0.5 or len(set(non_empty)) <= 30:
        return SemanticType.CATEGORICAL, numeric_ratio, date_ratio
    return SemanticType.TEXT, numeric_ratio, date_ratio


def infer_column(df: pl.DataFrame, name: str) -> ColumnSemantics:
    s = df.get_column(name)
    dtype = s.dtype

    non_null = s.len() - s.null_count()
    if non_null == 0:
        return ColumnSemantics(name, SemanticType.EMPTY)

    n_unique = s.n_unique()
    if n_unique <= 1:
        return ColumnSemantics(name, SemanticType.CONSTANT)

    if dtype.is_integer():
        # An all-unique integer column in a big table is likely an id
        if n_unique == non_null and non_null >= 100:
            return ColumnSemantics(name, SemanticType.IDENTIFIER)
        return ColumnSemantics(name, SemanticType.INTEGER)
    if dtype.is_float():
        return ColumnSemantics(name, SemanticType.FLOAT)
    if dtype.is_temporal():
        return ColumnSemantics(name, SemanticType.DATETIME)
    if dtype == pl.Boolean:
        return ColumnSemantics(name, SemanticType.BOOLEAN)

    if dtype == pl.String:
        sample = s.drop_nulls().head(SAMPLE_SIZE).to_list()
        sem, num_ratio, date_ratio = _classify_string_column(sample)
        return ColumnSemantics(name, sem, num_ratio, date_ratio)

    return ColumnSemantics(name, SemanticType.TEXT)


def infer(df: pl.DataFrame) -> list[ColumnSemantics]:
    return [infer_column(df, name) for name in df.columns]
