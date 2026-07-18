"""Encoding and delimiter detection for raw uploaded bytes."""

from __future__ import annotations

import csv
from dataclasses import dataclass

from charset_normalizer import from_bytes

SNIFF_BYTES = 256 * 1024
CANDIDATE_DELIMITERS = [",", ";", "\t", "|"]

EXCEL_MAGIC_ZIP = b"PK\x03\x04"  # xlsx
EXCEL_MAGIC_OLE = b"\xd0\xcf\x11\xe0"  # legacy xls
PARQUET_MAGIC = b"PAR1"


@dataclass
class TextDetection:
    encoding: str
    had_bom: bool
    replaced_chars: int  # chars lost to decode errors (0 when clean)


def detect_binary_format(head: bytes) -> str | None:
    """Return 'excel' / 'parquet' if magic bytes say so, else None (treat as text)."""
    if head.startswith(EXCEL_MAGIC_ZIP) or head.startswith(EXCEL_MAGIC_OLE):
        return "excel"
    if head.startswith(PARQUET_MAGIC):
        return "parquet"
    return None


def detect_encoding(sample: bytes) -> TextDetection:
    had_bom = sample.startswith(b"\xef\xbb\xbf")
    try:
        sample.decode("utf-8")
        return TextDetection("utf-8", had_bom, 0)
    except UnicodeDecodeError:
        pass
    best = from_bytes(sample).best()
    encoding = best.encoding if best else "utf-8"
    try:
        sample.decode(encoding)
        replaced = 0
    except (UnicodeDecodeError, LookupError):
        decoded = sample.decode(encoding, errors="replace")
        replaced = decoded.count("�")
    return TextDetection(encoding, had_bom, replaced)


def detect_delimiter(text_sample: str) -> str:
    """csv.Sniffer with a frequency-based fallback. Defaults to ','."""
    lines = [ln for ln in text_sample.splitlines() if ln.strip()][:50]
    if not lines:
        return ","
    sample = "\n".join(lines)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="".join(CANDIDATE_DELIMITERS))
        return dialect.delimiter
    except csv.Error:
        pass
    # Fallback: the candidate appearing most consistently across lines
    best_delim, best_score = ",", -1.0
    for d in CANDIDATE_DELIMITERS:
        counts = [ln.count(d) for ln in lines]
        if not counts or min(counts) == 0:
            continue
        # consistency: high mean count, low spread
        mean = sum(counts) / len(counts)
        spread = max(counts) - min(counts)
        score = mean - spread * 2
        if score > best_score:
            best_delim, best_score = d, score
    return best_delim
