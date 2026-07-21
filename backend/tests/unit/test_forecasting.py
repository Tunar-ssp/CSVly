from datetime import date, timedelta

import polars as pl
import pytest

from app.agent.tools.base import ToolArgError
from app.agent.tools.forecasting import ForecastTrend, _fit_linear, _mape, _predict_linear


@pytest.fixture
def tool():
    return ForecastTrend()


def daily_df(n=120, start=date(2024, 1, 1), slope=2.0, base=100.0):
    dates = [start + timedelta(days=i) for i in range(n)]
    values = [base + slope * i for i in range(n)]
    return pl.DataFrame({"ds": dates, "y": values})


class TestModels:
    def test_linear_fit_recovers_slope(self):
        y = [10.0 + 3.0 * t for t in range(20)]
        intercept, slope = _fit_linear(y)
        assert abs(slope - 3.0) < 1e-9
        assert abs(intercept - 10.0) < 1e-9

    def test_linear_prediction_extends_trend(self):
        y = [5.0 + 2.0 * t for t in range(10)]
        assert _predict_linear(y, 2) == pytest.approx([25.0, 27.0])

    def test_mape_ignores_zero_actuals(self):
        assert _mape([0.0, 100.0], [50.0, 110.0]) == 10.0
        assert _mape([0.0], [5.0]) is None


class TestForecastTrend:
    def test_linear_series_forecasts_accurately(self, tool):
        df = daily_df(n=200)
        result = tool.run(df, {"date_column": "ds", "value_column": "y", "aggregate": "mean"})
        data = result.data
        assert data["model"] in ("linear", "holt")
        assert data["backtest_mape_pct"] is not None and data["backtest_mape_pct"] < 5
        # perfectly linear daily data aggregated weekly still rises monotonically
        forecast_values = [v for _, v in data["forecast"]]
        assert forecast_values == sorted(forecast_values)

    def test_chart_connects_history_and_forecast(self, tool):
        df = daily_df(n=90)
        result = tool.run(df, {"date_column": "ds", "value_column": "y", "periods": 4})
        chart = result.chart
        assert chart is not None and chart["type"] == "line"
        history, forecast = chart["series"]
        n_hist = sum(1 for v in history["data"] if v is not None)
        assert history["data"][n_hist:] == [None] * 4
        # forecast series overlaps the last actual point, then 4 predictions
        assert sum(1 for v in forecast["data"] if v is not None) == 5
        assert len(chart["x"]) == n_hist + 4

    def test_count_metric_without_value_column(self, tool):
        df = daily_df(n=100).drop("y")
        result = tool.run(df, {"date_column": "ds"})
        assert result.data["metric"] == "count"

    def test_string_dates_are_parsed(self, tool):
        df = daily_df(n=80).with_columns(pl.col("ds").cast(pl.String))
        result = tool.run(df, {"date_column": "ds", "value_column": "y"})
        assert len(result.data["forecast"]) == 6

    def test_monthly_granularity_labels(self, tool):
        df = daily_df(n=500)  # >1 year span -> auto month
        result = tool.run(df, {"date_column": "ds", "value_column": "y"})
        assert result.data["granularity"] == "1mo"
        label, _ = result.data["forecast"][0]
        assert len(label) == 7 and label[4] == "-"  # YYYY-MM

    def test_too_few_points_rejected(self, tool):
        df = daily_df(n=3)
        with pytest.raises(ToolArgError, match="too few"):
            tool.run(df, {"date_column": "ds", "value_column": "y"})

    def test_unparseable_dates_rejected(self, tool):
        df = pl.DataFrame({"ds": ["not-a-date"] * 20, "y": [1.0] * 20})
        with pytest.raises(ToolArgError, match="parse_dates"):
            tool.run(df, {"date_column": "ds", "value_column": "y"})

    def test_non_numeric_value_rejected(self, tool):
        df = daily_df(n=30).with_columns(pl.lit("x").alias("txt"))
        with pytest.raises(ToolArgError, match="not numeric"):
            tool.run(df, {"date_column": "ds", "value_column": "txt"})

    def test_nulls_dropped(self, tool):
        df = daily_df(n=60)
        df = df.with_columns(
            pl.when(pl.int_range(pl.len()) % 5 == 0).then(None).otherwise(pl.col("y")).alias("y")
        )
        result = tool.run(df, {"date_column": "ds", "value_column": "y"})
        assert result.data["backtest_mape_pct"] is not None

    def test_periods_capped(self, tool):
        df = daily_df(n=100)
        result = tool.run(df, {"date_column": "ds", "value_column": "y", "periods": 500})
        assert len(result.data["forecast"]) == 36
