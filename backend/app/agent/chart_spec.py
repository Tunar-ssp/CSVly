"""Declarative chart specification travelling agent → frontend.

The agent (or an analysis tool) emits this JSON; the frontend renders it with
ECharts. No images cross the wire.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

MAX_POINTS = 500


class ChartSeries(BaseModel):
    name: str = ""
    data: list[float | int | None]


class ChartSpec(BaseModel):
    type: Literal["bar", "line", "area", "scatter", "pie", "histogram"]
    title: str = ""
    x: list[str | float | int | None] = Field(default_factory=list)
    series: list[ChartSeries]
    x_label: str = ""
    y_label: str = ""
    downsampled: bool = False

    @field_validator("series")
    @classmethod
    def _non_empty(cls, v: list[ChartSeries]) -> list[ChartSeries]:
        if not v or all(len(s.data) == 0 for s in v):
            raise ValueError("chart has no data")
        return v


def _coerce_number(v: Any) -> float | int | None:
    """Make arbitrary scalars (numpy, Decimal, strings) chart-safe."""
    if v is None or isinstance(v, bool):
        return None if v is None else int(v)
    if isinstance(v, (int, float)):
        return None if isinstance(v, float) and not math.isfinite(v) else v
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _downsample(xs: list[Any], series: list[dict], limit: int) -> tuple[list[Any], list[dict], bool]:
    n = max([len(xs)] + [len(s.get("data", [])) for s in series])
    if n <= limit:
        return xs, series, False
    step = math.ceil(n / limit)
    xs = xs[::step]
    series = [{**s, "data": s.get("data", [])[::step]} for s in series]
    return xs, series, True


def validate_chart(raw: Any) -> ChartSpec | None:
    """Best-effort coercion of an agent-supplied chart dict. None when hopeless."""
    if not isinstance(raw, dict):
        return None
    data = dict(raw)

    # accept a bare {"x": [...], "y": [...]} shorthand
    if "series" not in data and "y" in data:
        data["series"] = [{"name": data.get("y_label", ""), "data": data.pop("y")}]

    series_raw = data.get("series")
    if not isinstance(series_raw, list):
        return None
    series = []
    for s in series_raw:
        if isinstance(s, list):  # bare array shorthand
            s = {"name": "", "data": s}
        if not isinstance(s, dict):
            continue
        series.append({"name": str(s.get("name", "")), "data": s.get("data", [])})

    xs = data.get("x", [])
    if not isinstance(xs, list):
        xs = []
    xs, series, downsampled = _downsample(xs, series, MAX_POINTS)
    for s in series:
        s["data"] = [_coerce_number(v) for v in s["data"]]
    xs = [None if v is None else (v if isinstance(v, (int, float)) else str(v)) for v in xs]

    chart_type = str(data.get("type", "bar")).lower()
    if chart_type not in ("bar", "line", "area", "scatter", "pie", "histogram"):
        chart_type = "bar"

    try:
        return ChartSpec(
            type=chart_type,  # type: ignore[arg-type]
            title=str(data.get("title", ""))[:120],
            x=xs,
            series=series,
            x_label=str(data.get("x_label", ""))[:60],
            y_label=str(data.get("y_label", ""))[:60],
            downsampled=downsampled,
        )
    except ValidationError:
        return None
