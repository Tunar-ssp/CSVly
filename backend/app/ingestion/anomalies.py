"""Anomaly detectors producing typed, translatable IngestWarnings."""

from __future__ import annotations

import re

import polars as pl

from app.ingestion.models import IngestWarning, SemanticType
from app.ingestion.type_inference import _DATE_TEXT_RES, _NUMERIC_TEXT_RE, ColumnSemantics

_AMBIGUOUS_DATE_RE = re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-]\d{2,4}$")


def detect(df: pl.DataFrame, semantics: list[ColumnSemantics]) -> list[IngestWarning]:
    warnings: list[IngestWarning] = []
    for sem in semantics:
        s = df.get_column(sem.name)
        null_count = s.null_count()
        total = s.len()

        if sem.semantic_type == SemanticType.EMPTY and total > 0:
            warnings.append(IngestWarning(key="warning.all_null_column", column=sem.name))
            continue
        if sem.semantic_type == SemanticType.CONSTANT:
            warnings.append(
                IngestWarning(key="warning.constant_column", column=sem.name, severity="info")
            )

        if total and null_count / total >= 0.3:
            warnings.append(
                IngestWarning(
                    key="warning.high_null_ratio",
                    column=sem.name,
                    params={"count": null_count, "pct": round(100 * null_count / total, 1)},
                )
            )

        if s.dtype == pl.String and sem.semantic_type not in (
            SemanticType.EMPTY,
            SemanticType.CONSTANT,
        ):
            sample = s.drop_nulls().head(2_000).to_list()
            _detect_string_anomalies(sem, sample, warnings)
    return warnings


def _detect_string_anomalies(
    sem: ColumnSemantics, sample: list[str], warnings: list[IngestWarning]
) -> None:
    non_empty = [v.strip() for v in sample if v and v.strip()]
    if not non_empty:
        return

    if sem.semantic_type == SemanticType.NUMERIC_TEXT:
        bad = [v for v in non_empty if not _NUMERIC_TEXT_RE.match(v)]
        warnings.append(
            IngestWarning(
                key="warning.numeric_stored_as_text",
                column=sem.name,
                params={"examples": [b[:40] for b in bad[:3]]} if bad else {},
            )
        )
    # Mostly numeric but polluted by text → likely dirty numeric column
    elif sem.semantic_type in (SemanticType.CATEGORICAL, SemanticType.TEXT):
        if 0.5 <= sem.numeric_text_ratio < 0.9:
            bad = [v for v in non_empty if not _NUMERIC_TEXT_RE.match(v)]
            warnings.append(
                IngestWarning(
                    key="warning.text_in_numeric_column",
                    column=sem.name,
                    params={"examples": [b[:40] for b in bad[:3]]},
                )
            )

    if sem.semantic_type == SemanticType.DATE_TEXT:
        formats_seen = {
            i for v in non_empty for i, rx in enumerate(_DATE_TEXT_RES) if rx.match(v)
        }
        if len(formats_seen) > 1:
            warnings.append(IngestWarning(key="warning.mixed_date_formats", column=sem.name))
        # DMY/MDY ambiguity: both positions ≤ 12 for every value we saw
        parts = [_AMBIGUOUS_DATE_RE.match(v) for v in non_empty]
        matched = [m for m in parts if m]
        if matched and all(int(m.group(1)) <= 12 and int(m.group(2)) <= 12 for m in matched):
            warnings.append(IngestWarning(key="warning.ambiguous_date_order", column=sem.name))
