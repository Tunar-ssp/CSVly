"""Suggested-questions prompt (the 'blank screen' solver)."""

from __future__ import annotations

import json

from app.ingestion.models import DataProfile

SYSTEM = """\
You generate clickable question suggestions for a data-analysis chat.
Given a dataset profile, propose 4 short, concrete questions a business user would ask.
Rules:
- Reference REAL column names/values from the profile.
- Mix types: one ranking (top N), one aggregate/comparison, one trend if a date column
  exists, one data-quality question if the profile shows warnings.
- Each under 60 characters, phrased as a natural question or command.
- Answer in {language_name}.
Return JSON: {{"suggestions": ["...", "...", "...", "..."]}}"""

_LANGUAGE_NAMES = {"az": "Azerbaijani", "en": "English"}


def build(profile: DataProfile, language: str) -> tuple[str, str]:
    system = SYSTEM.format(language_name=_LANGUAGE_NAMES.get(language, "English"))
    prompt = json.dumps(profile.to_llm_json(), ensure_ascii=False, default=str)
    return system, prompt


FALLBACK = {
    "az": [
        "Dataset haqqında ümumi məlumat ver",
        "Boş dəyərlər hansı sütunlardadır?",
        "İlk 10 sətri göstər",
    ],
    "en": [
        "Give me an overview of this dataset",
        "Which columns have missing values?",
        "Show the first 10 rows",
    ],
}
