"""Defensive extraction of JSON and code from LLM output."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json|python|py)?\s*\n?(.*?)```", re.DOTALL)


def strip_fences(text: str) -> str:
    m = _FENCE_RE.search(text)
    return m.group(1).strip() if m else text.strip()


def extract_code(text: str) -> str:
    """Pull Python code out of a possibly-fenced LLM reply."""
    return strip_fences(text)


def _repair_json(s: str) -> str:
    # trailing commas before } or ]
    s = re.sub(r",\s*([}\]])", r"\1", s)
    # Python literals
    s = re.sub(r"\bTrue\b", "true", s)
    s = re.sub(r"\bFalse\b", "false", s)
    s = re.sub(r"\bNone\b", "null", s)
    s = re.sub(r"\bNaN\b", "null", s)
    return s


def extract_json(text: str) -> Any | None:
    """Best-effort JSON extraction: fences → raw → first {...}/[...] span → repairs."""
    candidates: list[str] = []
    fenced = strip_fences(text)
    candidates.append(fenced)
    if fenced != text.strip():
        candidates.append(text.strip())
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if 0 <= start < end:
            candidates.append(text[start : end + 1])
    for candidate in candidates:
        for attempt in (candidate, _repair_json(candidate)):
            try:
                return json.loads(attempt)
            except (json.JSONDecodeError, ValueError):
                continue
    return None
