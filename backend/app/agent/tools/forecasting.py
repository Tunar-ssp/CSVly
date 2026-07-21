"""Deterministic time-series forecasting: aggregate a date column, fit
linear-trend (OLS) and Holt's linear exponential smoothing, backtest, forecast.

Pure python/polars — fast enough to run in-process like the other analysis
tools; no sandbox round-trip and no extra dependencies.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import polars as pl

from app.agent.tools.base import AnalysisResult, AnalysisTool, ToolArgError, require_column

_GRANULARITIES = {"day": "1d", "week": "1w", "month": "1mo", "auto": ""}
_METHODS = {"auto", "linear", "holt"}
_AGGS = {"sum", "mean", "count"}
MIN_POINTS = 6
MAX_PERIODS = 36


# ---------------------------------------------------------------- models


def _fit_linear(y: list[float]) -> tuple[float, float]:
    """Closed-form OLS on t = 0..n-1. Returns (intercept, slope)."""
    n = len(y)
    t_mean = (n - 1) / 2
    y_mean = sum(y) / n
    denom = sum((t - t_mean) ** 2 for t in range(n))
    slope = sum((t - t_mean) * (v - y_mean) for t, v in enumerate(y)) / denom if denom else 0.0
    return y_mean - slope * t_mean, slope


def _predict_linear(y: list[float], horizon: int) -> list[float]:
    intercept, slope = _fit_linear(y)
    n = len(y)
    return [intercept + slope * (n + h) for h in range(horizon)]


def _fit_holt(y: list[float], alpha: float, beta: float) -> tuple[float, float]:
    """Holt's linear method. Returns final (level, trend)."""
    level, trend = y[0], y[1] - y[0]
    for value in y[1:]:
        prev_level = level
        level = alpha * value + (1 - alpha) * (level + trend)
        trend = beta * (level - prev_level) + (1 - beta) * trend
    return level, trend


def _best_holt_params(y: list[float]) -> tuple[float, float]:
    """Small grid search minimizing one-step-ahead in-sample error."""
    grid = [0.2, 0.4, 0.6, 0.8]
    best, best_err = (0.4, 0.2), float("inf")
    for alpha in grid:
        for beta in grid:
            level, trend = y[0], y[1] - y[0]
            err = 0.0
            for value in y[1:]:
                err += (value - (level + trend)) ** 2
                prev_level = level
                level = alpha * value + (1 - alpha) * (level + trend)
                trend = beta * (level - prev_level) + (1 - beta) * trend
            if err < best_err:
                best, best_err = (alpha, beta), err
    return best


def _predict_holt(y: list[float], horizon: int) -> list[float]:
    alpha, beta = _best_holt_params(y)
    level, trend = _fit_holt(y, alpha, beta)
    return [level + (h + 1) * trend for h in range(horizon)]


def _mape(actual: list[float], predicted: list[float]) -> float | None:
    pairs = [(a, p) for a, p in zip(actual, predicted) if abs(a) > 1e-9]
    if not pairs:
        return None
    return round(100 * sum(abs((a - p) / a) for a, p in pairs) / len(pairs), 1)


def _backtest(y: list[float], predictor) -> float | None:
    holdout = max(2, len(y) // 5)
    train = y[:-holdout]
    if len(train) < 3:
        return None
    return _mape(y[-holdout:], predictor(train, holdout))


# ---------------------------------------------------------------- tool


class ForecastTrend(AnalysisTool):
    name = "forecast_trend"
    description = (
        "Forecast future values of a time series. Aggregates the data by a date column "
        "(day/week/month), fits linear-trend and Holt exponential-smoothing models, "
        "backtests them (MAPE) and forecasts the next periods with a chart. "
        "value_column omitted = forecast the row count per period (e.g. signups)."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "date_column": {"type": "string", "description": "Date/datetime column"},
                "value_column": {
                    "type": "string",
                    "description": "Numeric column to aggregate; omit to count rows per period",
                },
                "aggregate": {"type": "string", "enum": sorted(_AGGS)},
                "granularity": {"type": "string", "enum": sorted(_GRANULARITIES)},
                "periods": {"type": "integer", "description": f"Periods ahead (default 6, max {MAX_PERIODS})"},
                "method": {"type": "string", "enum": sorted(_METHODS)},
            },
            "required": ["date_column"],
        }

    # ---- helpers

    def _date_series(self, df: pl.DataFrame, column: str) -> pl.Series:
        s = df.get_column(column)
        if s.dtype in (pl.Date, pl.Datetime):
            return s
        if s.dtype == pl.String:
            try:
                parsed = s.str.to_datetime(strict=False, time_unit="us")
            except pl.exceptions.ComputeError:
                # no format could even be inferred across the column
                raise ToolArgError(
                    f"Could not parse most values of {column!r} as dates. "
                    "Run parse_dates on it first (possibly with an explicit format)."
                ) from None
            non_null = s.drop_nulls().len()
            if non_null and parsed.drop_nulls().len() < non_null * 0.5:
                raise ToolArgError(
                    f"Could not parse most values of {column!r} as dates. "
                    "Run parse_dates on it first (possibly with an explicit format)."
                )
            return parsed
        raise ToolArgError(f"{column!r} is {s.dtype}, not a date column.")

    @staticmethod
    def _auto_granularity(span_days: int) -> str:
        if span_days >= 365:
            return "1mo"
        if span_days >= 60:
            return "1w"
        return "1d"

    @staticmethod
    def _step(last: datetime | date, every: str, count: int) -> list[str]:
        """Labels for future periods after `last`."""
        labels = []
        if every == "1mo":
            year, month = last.year, last.month
            for _ in range(count):
                month += 1
                if month > 12:
                    month, year = 1, year + 1
                labels.append(f"{year}-{month:02d}")
        else:
            delta = timedelta(days=7 if every == "1w" else 1)
            cursor = last
            for _ in range(count):
                cursor = cursor + delta
                labels.append(str(cursor)[:10])
        return labels

    # ---- run

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        date_column = args.get("date_column") or ""
        require_column(df, date_column)
        value_column = args.get("value_column")
        aggregate = args.get("aggregate") or ("count" if not value_column else "sum")
        if aggregate not in _AGGS:
            raise ToolArgError(f"Unknown aggregate {aggregate!r}. Use one of {sorted(_AGGS)}.")
        if value_column:
            require_column(df, value_column)
            if not df.get_column(value_column).dtype.is_numeric():
                raise ToolArgError(
                    f"{value_column!r} is not numeric — cast_column it first, or omit "
                    "value_column to forecast the row count per period."
                )
        elif aggregate != "count":
            aggregate = "count"
        method = args.get("method") or "auto"
        if method not in _METHODS:
            raise ToolArgError(f"Unknown method {method!r}. Use one of {sorted(_METHODS)}.")
        periods = max(1, min(int(args.get("periods") or 6), MAX_PERIODS))
        granularity = args.get("granularity") or "auto"
        if granularity not in _GRANULARITIES:
            raise ToolArgError(f"Unknown granularity {granularity!r}. Use one of {sorted(_GRANULARITIES)}.")

        dates = self._date_series(df, date_column)
        work = df.with_columns(dates.alias("__ds")).drop_nulls(subset=["__ds"])
        if value_column:
            work = work.drop_nulls(subset=[value_column])
        if work.height < MIN_POINTS:
            raise ToolArgError(
                f"Only {work.height} rows have a usable date in {date_column!r} — too few "
                "to forecast. Explain to the user that more time-series data is needed."
            )

        span_days = (work.get_column("__ds").max() - work.get_column("__ds").min()).days  # type: ignore[union-attr]
        every = _GRANULARITIES[granularity] or self._auto_granularity(span_days)

        agg_expr = (
            pl.len().cast(pl.Float64).alias("__y")
            if aggregate == "count"
            else getattr(pl.col(value_column), aggregate)().cast(pl.Float64).alias("__y")
        )
        series = (
            work.sort("__ds")
            .group_by_dynamic("__ds", every=every)
            .agg(agg_expr)
            .drop_nulls(subset=["__y"])
        )
        if series.height < MIN_POINTS:
            raise ToolArgError(
                f"Only {series.height} {every} periods in the data — too few to forecast. "
                "Try a finer granularity or explain that more data is needed."
            )

        y = series.get_column("__y").to_list()
        history_labels = [
            f"{d.year}-{d.month:02d}" if every == "1mo" else str(d)[:10]
            for d in series.get_column("__ds").to_list()
        ]

        # choose model by backtest MAPE
        mape_linear = _backtest(y, _predict_linear)
        mape_holt = _backtest(y, _predict_holt)
        if method == "linear":
            chosen, mape = "linear", mape_linear
        elif method == "holt":
            chosen, mape = "holt", mape_holt
        elif (mape_holt is not None) and (mape_linear is None or mape_holt <= mape_linear):
            chosen, mape = "holt", mape_holt
        else:
            chosen, mape = "linear", mape_linear

        predictor = _predict_holt if chosen == "holt" else _predict_linear
        forecast = [round(v, 2) for v in predictor(y, periods)]
        future_labels = self._step(series.get_column("__ds").to_list()[-1], every, periods)

        _, slope = _fit_linear(y)
        metric_name = f"{aggregate}({value_column})" if value_column else "count"
        chart = {
            "type": "line",
            "title": f"{metric_name} forecast by {every}",
            "x": history_labels + future_labels,
            "series": [
                {"name": metric_name, "data": [round(v, 2) for v in y] + [None] * periods},
                {
                    # last actual point repeated so the two lines connect visually
                    "name": "forecast",
                    "data": [None] * (len(y) - 1) + [round(y[-1], 2), *forecast],
                },
            ],
        }
        data = {
            "granularity": every,
            "metric": metric_name,
            "model": chosen,
            "backtest_mape_pct": mape,
            "trend_per_period": round(slope, 3),
            "history_tail": list(zip(history_labels[-6:], [round(v, 2) for v in y[-6:]])),
            "forecast": list(zip(future_labels, forecast)),
        }
        return AnalysisResult(data=data, chart=chart)
