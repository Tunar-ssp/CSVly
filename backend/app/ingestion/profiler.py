"""DataProfile builder: per-column stats, duplicates, date range, warnings."""

from __future__ import annotations

import contextlib
import logging

import polars as pl

from app.ingestion import anomalies, type_inference
from app.ingestion.models import ColumnProfile, DataProfile, FileMeta, IngestWarning, SemanticType

log = logging.getLogger(__name__)

TOP_VALUES = 5
SAMPLE_VALUES = 3


def build_profile(
    df: pl.DataFrame, meta: FileMeta, load_warnings: list[IngestWarning] | None = None
) -> DataProfile:
    semantics = type_inference.infer(df)
    warnings = list(load_warnings or [])
    warnings.extend(anomalies.detect(df, semantics))

    duplicate_rows = 0
    if df.height > 0 and df.width > 0:
        try:
            duplicate_rows = df.height - df.unique().height
        except Exception:  # unhashable nested dtypes
            duplicate_rows = 0
    if duplicate_rows:
        warnings.append(
            IngestWarning(key="warning.duplicate_rows", params={"count": duplicate_rows})
        )

    columns = [_profile_column(df, sem) for sem in semantics]
    date_range = _primary_date_range(df, semantics)

    return DataProfile(
        file=meta,
        row_count=df.height,
        column_count=df.width,
        duplicate_row_count=duplicate_rows,
        columns=columns,
        warnings=warnings,
        date_range=date_range,
    )


def _profile_column(df: pl.DataFrame, sem: type_inference.ColumnSemantics) -> ColumnProfile:
    s = df.get_column(sem.name)
    total = s.len()
    null_count = s.null_count()
    profile = ColumnProfile(
        name=sem.name,
        dtype=str(s.dtype),
        semantic_type=sem.semantic_type,
        null_count=null_count,
        null_pct=round(100 * null_count / total, 2) if total else 0.0,
    )
    non_null = s.drop_nulls()
    if non_null.is_empty():
        return profile

    with contextlib.suppress(Exception):
        profile.unique_count = s.n_unique()

    dtype = s.dtype
    try:
        if dtype.is_numeric():
            profile.min = _scalar(non_null.min())
            profile.max = _scalar(non_null.max())
            mean, std = non_null.mean(), non_null.std()
            profile.mean = float(mean) if mean is not None else None
            profile.std = float(std) if std is not None else None
        elif dtype.is_temporal():
            profile.min = str(non_null.min())
            profile.max = str(non_null.max())
        if dtype == pl.String or sem.semantic_type in (
            SemanticType.CATEGORICAL,
            SemanticType.BOOLEAN,
        ):
            vc = (
                non_null.value_counts(sort=True)
                .head(TOP_VALUES)
                .rename({sem.name: "value"})
                .to_dicts()
            )
            if sem.semantic_type in (SemanticType.CATEGORICAL, SemanticType.BOOLEAN):
                profile.top_values = vc
            else:
                profile.sample_values = [str(d["value"]) for d in vc[:SAMPLE_VALUES]]
    except Exception as e:  # never let one weird column kill profiling
        log.warning("profiling column %r failed: %s", sem.name, e)
    return profile


def _scalar(v: object) -> object:
    """Make numeric scalars JSON-safe (handles inf/nan)."""
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return str(v)
    return v


def _primary_date_range(
    df: pl.DataFrame, semantics: list[type_inference.ColumnSemantics]
) -> dict[str, str] | None:
    for sem in semantics:
        if sem.semantic_type == SemanticType.DATETIME:
            s = df.get_column(sem.name).drop_nulls()
            if not s.is_empty():
                return {"column": sem.name, "min": str(s.min()), "max": str(s.max())}
    return None
