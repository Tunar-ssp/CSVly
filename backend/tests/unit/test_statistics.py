import polars as pl
import pytest

from app.agent.tools.base import ToolArgError
from app.agent.tools.statistics import (
    DedupeSimilarRows,
    FlagOutliers,
    LinearRegression,
    MultiGroupAggregate,
    PivotTable,
    RollingStats,
    StatisticalTest,
)


def sales_df():
    return pl.DataFrame(
        {
            "region": ["east", "east", "west", "west", "east", "west"],
            "product": ["a", "b", "a", "b", "a", "a"],
            "revenue": [100.0, 200.0, 150.0, 50.0, 120.0, 180.0],
        }
    )


class TestPivotTable:
    def test_pivots_region_by_product(self):
        result = PivotTable().run(sales_df(), {"index": "region", "columns": "product", "values": "revenue"})
        cols = set(result.data["columns"])
        assert {"region", "a", "b"} <= cols

    def test_unknown_column_rejected(self):
        with pytest.raises(ToolArgError):
            PivotTable().run(sales_df(), {"index": "nope", "columns": "product", "values": "revenue"})

    def test_high_cardinality_rejected(self):
        df = pl.DataFrame({"idx": range(50), "cat": [str(i) for i in range(50)], "v": range(50)})
        with pytest.raises(ToolArgError, match="too many"):
            PivotTable().run(df, {"index": "idx", "columns": "cat", "values": "v"})


class TestMultiGroupAggregate:
    def test_multiple_aggs_one_call(self):
        result = MultiGroupAggregate().run(
            sales_df(),
            {"group_by": ["region"], "aggregations": [{"column": "revenue", "aggs": ["mean", "sum"]}]},
        )
        assert set(result.data["columns"]) == {"region", "revenue_mean", "revenue_sum"}
        assert len(result.data["rows"]) == 2

    def test_non_numeric_column_rejected(self):
        with pytest.raises(ToolArgError):
            MultiGroupAggregate().run(
                sales_df(),
                {"group_by": ["region"], "aggregations": [{"column": "product", "aggs": ["mean"]}]},
            )

    def test_empty_aggregations_rejected(self):
        with pytest.raises(ToolArgError):
            MultiGroupAggregate().run(sales_df(), {"group_by": ["region"], "aggregations": []})


class TestRollingStats:
    def test_rolling_mean_smooths_series(self):
        df = pl.DataFrame({"v": [float(i) for i in range(20)]})
        result = RollingStats().run(df, {"column": "v", "window": 3, "stat": "mean"})
        assert result.data["window"] == 3
        assert result.chart is not None

    def test_window_larger_than_data_rejected(self):
        df = pl.DataFrame({"v": [1.0, 2.0, 3.0]})
        with pytest.raises(ToolArgError):
            RollingStats().run(df, {"column": "v", "window": 10})

    def test_non_numeric_rejected(self):
        df = pl.DataFrame({"v": ["a", "b", "c"]})
        with pytest.raises(ToolArgError):
            RollingStats().run(df, {"column": "v"})


class TestLinearRegression:
    def test_recovers_known_relationship(self):
        x = [float(i) for i in range(30)]
        y = [3.0 + 2.0 * xi for xi in x]
        df = pl.DataFrame({"x": x, "y": y})
        result = LinearRegression().run(df, {"target": "y", "predictors": ["x"]})
        assert result.data["r_squared_train"] == pytest.approx(1.0, abs=1e-6)
        assert result.data["coefficients"][0]["coef"] == pytest.approx(2.0, abs=1e-6)
        assert result.data["intercept"] == pytest.approx(3.0, abs=1e-6)

    def test_train_test_split_reports_holdout_metrics(self):
        x = [float(i) for i in range(100)]
        y = [3.0 + 2.0 * xi for xi in x]
        df = pl.DataFrame({"x": x, "y": y})
        result = LinearRegression().run(
            df, {"target": "y", "predictors": ["x"], "test_size": 0.25}
        )
        assert result.data["n_rows_test"] == 25
        assert result.data["n_rows_train"] == 75
        assert result.data["r_squared_test"] == pytest.approx(1.0, abs=1e-6)
        assert result.data["rmse_test"] == pytest.approx(0.0, abs=1e-6)

    def test_target_as_predictor_rejected(self):
        df = pl.DataFrame({"x": [1.0, 2.0, 3.0]})
        with pytest.raises(ToolArgError):
            LinearRegression().run(df, {"target": "x", "predictors": ["x"]})

    def test_insufficient_rows_rejected(self):
        df = pl.DataFrame({"x": [1.0], "y": [2.0]})
        with pytest.raises(ToolArgError):
            LinearRegression().run(df, {"target": "y", "predictors": ["x"]})

    def test_collinear_predictors_rejected(self):
        df = pl.DataFrame({"x": [float(i) for i in range(10)], "x2": [float(i) * 2 for i in range(10)], "y": [float(i) for i in range(10)]})
        with pytest.raises(ToolArgError, match="collinear"):
            LinearRegression().run(df, {"target": "y", "predictors": ["x", "x2"]})


class TestStatisticalTest:
    def test_ttest_detects_difference(self):
        df = pl.DataFrame(
            {
                "value": [1.0] * 20 + [100.0] * 20,
                "grp": (["a"] * 20) + (["b"] * 20),
            }
        )
        result = StatisticalTest().run(df, {"kind": "ttest", "value_column": "value", "group_column": "grp"})
        assert result.data["significant_at_0_05"] is True

    def test_ttest_requires_exactly_two_groups(self):
        df = pl.DataFrame({"value": [1.0, 2.0, 3.0], "grp": ["a", "b", "c"]})
        with pytest.raises(ToolArgError, match="exactly 2"):
            StatisticalTest().run(df, {"kind": "ttest", "value_column": "value", "group_column": "grp"})

    def test_anova_three_groups(self):
        df = pl.DataFrame(
            {
                "value": [1.0, 2.0, 1.5] + [10.0, 11.0, 10.5] + [20.0, 21.0, 20.5],
                "grp": ["a"] * 3 + ["b"] * 3 + ["c"] * 3,
            }
        )
        result = StatisticalTest().run(df, {"kind": "anova", "value_column": "value", "group_column": "grp"})
        assert result.data["significant_at_0_05"] is True

    def test_chi_square_independence(self):
        df = pl.DataFrame(
            {
                "a": ["x", "x", "y", "y"] * 10,
                "b": ["p", "q", "p", "q"] * 10,
            }
        )
        result = StatisticalTest().run(df, {"kind": "chi_square", "group_column": "a", "column_b": "b"})
        assert "p_value" in result.data

    def test_unknown_kind_rejected(self):
        with pytest.raises(ToolArgError):
            StatisticalTest().run(sales_df(), {"kind": "bogus"})


class TestFlagOutliers:
    def test_flags_without_deleting(self):
        df = pl.DataFrame({"v": [1.0, 2.0, 3.0, 4.0, 1000.0]})
        result = FlagOutliers().run(df, {"column": "v", "method": "zscore", "threshold": 1.0})
        assert result.data["outlier_count"] >= 1
        assert result.data["total_rows"] == 5

    def test_no_variance_rejected(self):
        df = pl.DataFrame({"v": [5.0, 5.0, 5.0]})
        with pytest.raises(ToolArgError):
            FlagOutliers().run(df, {"column": "v", "method": "zscore"})


class TestDedupeSimilarRows:
    def test_removes_near_duplicates(self):
        df = pl.DataFrame({"name": ["Acme Inc", "ACME, Inc.", "Globex", "Globex Corp"]})
        tool = DedupeSimilarRows()
        validated = tool.validate(df, {"column": "name", "threshold": 80})
        result = tool.execute(df, validated)
        assert result.height < df.height

    def test_non_text_column_rejected(self):
        df = pl.DataFrame({"name": [1, 2, 3]})
        with pytest.raises(ToolArgError):
            DedupeSimilarRows().validate(df, {"column": "name"})

    def test_exported_code_matches_execute(self):
        df = pl.DataFrame({"name": ["Acme Inc", "ACME, Inc.", "Globex"]})
        tool = DedupeSimilarRows()
        validated = tool.validate(df, {"column": "name", "threshold": 80})
        expected = tool.execute(df, validated)
        code = tool.to_polars_code(validated)
        scope = {"df": df, "pl": pl}
        exec(code, scope)  # noqa: S102
        assert scope["df"].equals(expected)
