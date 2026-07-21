"""Suggested-questions prompt (the 'blank screen' solver)."""

from __future__ import annotations

import json

from app.ingestion.models import DataProfile

SYSTEM = """\
You generate clickable question suggestions for a data-analysis chat.
Given a dataset profile, propose 4 short, concrete, GENUINELY INSIGHTFUL questions —
things an analyst would actually want to know from THIS dataset, not generic filler.
Rules:
- Reference REAL column names and, where useful, real values from the profile
  (top_values, min/max, date range). Prefer the columns with the most analytical
  value (numeric measures, categories with few distinct values, date columns).
- Mix depth: 1 ranking/comparison over a meaningful measure, 1 relationship question
  (correlation / "what drives X" when 2+ numeric columns exist), 1 trend or forecast
  if a date column exists, 1 data-quality question ONLY if warnings show a real issue
  (otherwise a distribution/outlier question instead).
- Never suggest something trivially visible in the profile (row count, column list).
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
