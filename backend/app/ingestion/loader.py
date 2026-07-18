"""File loading: CSV (any encoding/delimiter) and Excel (multi-sheet aware)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from app.errors import EmptyFileError, IngestionError, UnsupportedFormatError
from app.ingestion import encoding as enc
from app.ingestion.models import FileMeta, IngestWarning, NeedsSheetChoice

log = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".xlsm", ".parquet"}


@dataclass
class LoadResult:
    df: pl.DataFrame
    meta: FileMeta
    warnings: list[IngestWarning] = field(default_factory=list)


def load_file(
    path: Path,
    original_filename: str,
    *,
    sheet: str | None = None,
    infer_schema_rows: int = 10_000,
) -> LoadResult | NeedsSheetChoice:
    """Load an uploaded file into a Polars DataFrame.

    Returns NeedsSheetChoice when an Excel workbook has several sheets and
    none was selected yet.
    """
    size = path.stat().st_size
    if size == 0:
        raise EmptyFileError()

    ext = Path(original_filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFormatError(params={"extension": ext or "?"})

    with path.open("rb") as f:
        head = f.read(enc.SNIFF_BYTES)

    # Trust magic bytes over the extension (Excel renamed to .csv etc.)
    binary_format = enc.detect_binary_format(head)
    if binary_format == "excel":
        return _load_excel(path, original_filename, size, sheet)
    if binary_format == "parquet":
        return _load_parquet(path, original_filename, size)
    if ext in {".xlsx", ".xls", ".xlsm"}:
        # extension says Excel but magic bytes disagree — corrupt file
        raise IngestionError(params={"reason": "corrupt_excel"})
    return _load_csv(path, original_filename, size, head, infer_schema_rows)


_POLARS_DUP_RE = re.compile(r"^(.+)_duplicated_(\d+)$")


def _normalize_columns(df: pl.DataFrame) -> tuple[pl.DataFrame, list[IngestWarning]]:
    """Fix unnamed and duplicate column names; strip whitespace."""
    warnings: list[IngestWarning] = []
    seen: dict[str, int] = {}
    renames: dict[str, str] = {}
    for i, name in enumerate(df.columns):
        clean = name.strip() or f"column_{i + 1}"
        if not name.strip():
            warnings.append(IngestWarning(key="warning.unnamed_column", column=clean))
        # polars renames duplicate CSV headers to "<name>_duplicated_<n>" — make it friendlier
        dup = _POLARS_DUP_RE.match(clean)
        if dup and dup.group(1) in df.columns:
            clean = f"{dup.group(1)}_{int(dup.group(2)) + 2}"
            warnings.append(
                IngestWarning(
                    key="warning.duplicate_column", column=dup.group(1), params={"renamed": clean}
                )
            )
        base = clean
        if base in seen:
            seen[base] += 1
            clean = f"{base}_{seen[base]}"
            warnings.append(
                IngestWarning(key="warning.duplicate_column", column=base, params={"renamed": clean})
            )
        else:
            seen[base] = 0
        if clean != name:
            renames[name] = clean
    if renames:
        df = df.rename(renames)
    return df, warnings


def _load_csv(
    path: Path, filename: str, size: int, head: bytes, infer_schema_rows: int
) -> LoadResult:
    warnings: list[IngestWarning] = []
    detection = enc.detect_encoding(head)
    if detection.replaced_chars:
        warnings.append(
            IngestWarning(
                key="warning.encoding_replaced_chars",
                params={"encoding": detection.encoding, "count": detection.replaced_chars},
            )
        )
    text_sample = head.decode(detection.encoding, errors="replace")
    separator = enc.detect_delimiter(text_sample)

    read_kwargs: dict = {
        "separator": separator,
        "infer_schema_length": infer_schema_rows,
        "try_parse_dates": True,
        "null_values": ["", "NA", "N/A", "null", "NULL", "None", "nan", "NaN", "-"],
    }
    encoding_arg = "utf8" if detection.encoding.replace("-", "").lower() in {"utf8", "ascii"} else None

    try:
        if encoding_arg:
            df = pl.read_csv(path, encoding="utf8-lossy", **read_kwargs)
        else:
            # Non-UTF8: decode fully in Python, then parse
            text = path.read_bytes().decode(detection.encoding, errors="replace")
            df = pl.read_csv(text.encode("utf-8"), encoding="utf8", **read_kwargs)
    except pl.exceptions.NoDataError:
        raise EmptyFileError() from None
    except Exception as first_err:
        # Ragged rows / hard schema conflicts: permissive retry
        log.warning("strict CSV parse failed (%s); retrying permissively", first_err)
        try:
            source: Path | bytes = path
            if not encoding_arg:
                source = path.read_bytes().decode(detection.encoding, errors="replace").encode()
            df = pl.read_csv(
                source,
                separator=separator,
                encoding="utf8-lossy",
                infer_schema_length=infer_schema_rows,
                truncate_ragged_lines=True,
                ignore_errors=True,
                null_values=read_kwargs["null_values"],
            )
            warnings.append(IngestWarning(key="warning.ragged_rows"))
        except Exception as second_err:
            raise IngestionError(params={"reason": str(second_err)[:200]}) from second_err

    if df.height == 0 and df.width == 0:
        raise EmptyFileError()
    if df.height == 0:
        warnings.append(IngestWarning(key="warning.header_only"))

    df, col_warnings = _normalize_columns(df)
    warnings.extend(col_warnings)

    meta = FileMeta(
        filename=filename,
        size_bytes=size,
        format="csv",
        encoding=detection.encoding,
        separator=separator,
    )
    return LoadResult(df=df, meta=meta, warnings=warnings)


def _load_excel(
    path: Path, filename: str, size: int, sheet: str | None
) -> LoadResult | NeedsSheetChoice:
    import fastexcel

    try:
        reader = fastexcel.read_excel(path)
    except Exception as e:
        raise IngestionError(params={"reason": str(e)[:200]}) from e

    sheets = reader.sheet_names
    if not sheets:
        raise EmptyFileError()
    if sheet is None and len(sheets) > 1:
        return NeedsSheetChoice(sheets=sheets)
    target = sheet or sheets[0]
    if target not in sheets:
        raise IngestionError(params={"reason": f"sheet '{target}' not found"})

    try:
        df = reader.load_sheet_by_name(target).to_polars()
    except Exception as e:
        raise IngestionError(params={"reason": str(e)[:200]}) from e

    warnings: list[IngestWarning] = []
    if df.height == 0:
        warnings.append(IngestWarning(key="warning.header_only"))
    df, col_warnings = _normalize_columns(df)
    warnings.extend(col_warnings)

    meta = FileMeta(filename=filename, size_bytes=size, format="excel", sheet_name=target)
    return LoadResult(df=df, meta=meta, warnings=warnings)


def _load_parquet(path: Path, filename: str, size: int) -> LoadResult:
    try:
        df = pl.read_parquet(path)
    except Exception as e:
        raise IngestionError(params={"reason": str(e)[:200]}) from e
    if df.width == 0:
        raise EmptyFileError()
    df, warnings = _normalize_columns(df)
    meta = FileMeta(filename=filename, size_bytes=size, format="parquet")
    return LoadResult(df=df, meta=meta, warnings=warnings)
