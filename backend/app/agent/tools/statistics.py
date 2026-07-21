"""Advanced-calculation tools: pivot tables, multi-aggregation groupby,
rolling windows, regression, hypothesis tests, outlier flagging and fuzzy
dedup. Same in-process, no-sandbox pattern as analysis.py/forecasting.py —
numpy/scipy/rapidfuzz are lightweight, dependency-free-enough to run in the
main API process (unlike sklearn/statsmodels, which stay sandbox-only).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl
from rapidfuzz import fuzz
from scipy import stats as sp_stats

from app.agent.tools.base import (
    AnalysisResult,
    AnalysisTool,
    MutationTool,
    ToolArgError,
    require_column,
    require_columns,
)


def _jsonable(v: Any) -> Any:
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    return v


_PIVOT_AGGS = {"sum", "mean", "count", "min", "max", "median", "first", "last"}


class PivotTable(AnalysisTool):
    name = "pivot_table"
    description = (
        "Cross-tabulate: one column's values become new columns, another column's values "
        "become rows, cells are an aggregation of a value column. Answers 'break X down by "
        "Y and Z' / spreadsheet-pivot-table questions."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "index": {"type": "string", "description": "Column whose values become rows"},
                "columns": {"type": "string", "description": "Column whose values become new columns"},
                "values": {"type": "string", "description": "Numeric column to aggregate in cells"},
                "agg": {"type": "string", "enum": sorted(_PIVOT_AGGS)},
            },
            "required": ["index", "columns", "values"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        index, columns, values = args.get("index"), args.get("columns"), args.get("values")
        if not index or not columns or not values:
            raise ToolArgError("'index', 'columns' and 'values' are all required.")
        require_columns(df, [index, columns, values])
        agg = args.get("agg") or "sum"
        if agg not in _PIVOT_AGGS:
            raise ToolArgError(f"Unknown agg {agg!r}. Use one of {sorted(_PIVOT_AGGS)}.")
        if agg != "count" and not df.get_column(values).dtype.is_numeric():
            raise ToolArgError(f"'values' column {values!r} is not numeric.")
        n_cols = df.get_column(columns).n_unique()
        if n_cols > 40:
            raise ToolArgError(
                f"{columns!r} has {n_cols} distinct values — too many pivot columns. "
                "Pick a lower-cardinality column, or filter first."
            )
        try:
            pivoted = df.pivot(on=columns, index=index, values=values, aggregate_function=agg)
        except Exception as e:
            raise ToolArgError(f"Could not pivot: {e}") from e
        pivoted = pivoted.sort(index)
        rows = [{k: _jsonable(v) for k, v in row.items()} for row in pivoted.head(200).to_dicts()]
        return AnalysisResult(data={"columns": pivoted.columns, "rows": rows})


_MULTI_AGGS = {"sum", "mean", "count", "min", "max", "median", "std"}


class MultiGroupAggregate(AnalysisTool):
    name = "multi_group_aggregate"
    description = (
        "Group by one or more columns and compute several aggregations per value column in "
        "one call, e.g. aggregations=[{'column': 'price', 'aggs': ['mean','sum']}]. Use this "
        "instead of group_aggregate when the user wants more than one statistic or grouping "
        "column at once."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "group_by": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "One or more columns to group by",
                },
                "aggregations": {
                    "type": "array",
                    "description": "List of {column, aggs} — aggs is a list of function names",
                    "items": {
                        "type": "object",
                        "properties": {
                            "column": {"type": "string"},
                            "aggs": {"type": "array", "items": {"type": "string", "enum": sorted(_MULTI_AGGS)}},
                        },
                        "required": ["column", "aggs"],
                    },
                },
                "limit": {"type": "integer", "description": "Max groups to return, default 50"},
            },
            "required": ["group_by", "aggregations"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        group_by = args.get("group_by") or []
        if isinstance(group_by, str):
            group_by = [group_by]
        aggregations = args.get("aggregations") or []
        if not group_by:
            raise ToolArgError("'group_by' must be a non-empty list of columns.")
        if not aggregations:
            raise ToolArgError("'aggregations' must be a non-empty list of {column, aggs}.")
        require_columns(df, group_by)
        limit = max(1, min(int(args.get("limit") or 50), 200))

        exprs: list[pl.Expr] = []
        for entry in aggregations:
            column, aggs = entry.get("column"), entry.get("aggs") or []
            if not column:
                raise ToolArgError("Each aggregations entry needs a 'column'.")
            require_column(df, column)
            aggs = [aggs] if isinstance(aggs, str) else aggs
            for agg in aggs:
                if agg not in _MULTI_AGGS:
                    raise ToolArgError(f"Unknown agg {agg!r}. Use one of {sorted(_MULTI_AGGS)}.")
                if agg != "count" and not df.get_column(column).dtype.is_numeric():
                    raise ToolArgError(f"Aggregation {agg!r} needs a numeric column; {column!r} is not.")
                exprs.append(getattr(pl.col(column), agg)().alias(f"{column}_{agg}"))
        if not exprs:
            raise ToolArgError("No valid aggregations given.")

        result = df.group_by(group_by).agg(exprs).sort(group_by).head(limit)
        rows = [{k: _jsonable(v) for k, v in row.items()} for row in result.to_dicts()]
        return AnalysisResult(data={"columns": result.columns, "rows": rows})


_ROLLING_STATS = {"mean", "sum", "std", "min", "max"}


class RollingStats(AnalysisTool):
    name = "rolling_stats"
    description = (
        "Rolling-window statistic over a numeric column (moving average, moving sum, etc), "
        "in row order or sorted by a date/order column first. Good for smoothing noisy series "
        "or spotting momentum."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": {"type": "string", "description": "Numeric column to roll over"},
                "window": {"type": "integer", "description": "Window size in rows, default 7"},
                "stat": {"type": "string", "enum": sorted(_ROLLING_STATS)},
                "order_by": {
                    "type": "string",
                    "description": "Optional column to sort by first (e.g. a date column)",
                },
            },
            "required": ["column"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        column = args.get("column") or ""
        require_column(df, column)
        if not df.get_column(column).dtype.is_numeric():
            raise ToolArgError(f"{column!r} is not numeric.")
        stat = args.get("stat") or "mean"
        if stat not in _ROLLING_STATS:
            raise ToolArgError(f"Unknown stat {stat!r}. Use one of {sorted(_ROLLING_STATS)}.")
        window = max(2, min(int(args.get("window") or 7), 1000))
        order_by = args.get("order_by")
        work = df
        if order_by:
            require_column(df, order_by)
            work = work.sort(order_by)
        if work.height < window:
            raise ToolArgError(f"Only {work.height} rows — need at least {window} for this window.")

        rolling_fn = getattr(pl.col(column), f"rolling_{stat}")
        result = work.with_columns(rolling_fn(window_size=window).alias("__rolling"))
        labels = (
            [str(v) for v in result.get_column(order_by).to_list()]
            if order_by
            else list(range(1, result.height + 1))
        )
        values = [_jsonable(v) for v in result.get_column("__rolling").to_list()]
        chart = {
            "type": "line",
            "title": f"rolling {stat}({column}, window={window})",
            "x": [str(x) for x in labels[-500:]],
            "series": [{"name": f"rolling_{stat}", "data": values[-500:]}],
        }
        return AnalysisResult(
            data={
                "window": window,
                "stat": stat,
                "points": list(zip(labels[-50:], values[-50:], strict=True)),
            },
            chart=chart,
        )


class LinearRegression(AnalysisTool):
    name = "linear_regression"
    description = (
        "Fit AND evaluate an ordinary-least-squares linear regression: one or more numeric "
        "predictor columns against one numeric target column. Does a random train/test split "
        "(default 20% test when the data is big enough) and returns coefficients, intercept, "
        "p-values, train/test R-squared and RMSE. Use for 'what drives X', 'build/test a "
        "regression model', 'predict X from Y' requests."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Numeric column to predict"},
                "predictors": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "One or more numeric predictor columns",
                },
                "test_size": {
                    "type": "number",
                    "description": "Held-out test fraction (0-0.5). Default 0.2 when >=50 rows, "
                    "0 (no split) otherwise.",
                },
            },
            "required": ["target", "predictors"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        target = args.get("target") or ""
        predictors = args.get("predictors") or []
        if isinstance(predictors, str):
            predictors = [predictors]
        if not target or not predictors:
            raise ToolArgError("'target' and a non-empty 'predictors' list are required.")
        require_columns(df, [target, *predictors])
        for c in [target, *predictors]:
            if not df.get_column(c).dtype.is_numeric():
                raise ToolArgError(f"{c!r} is not numeric.")
        if target in predictors:
            raise ToolArgError("'target' cannot also be a predictor.")

        clean = df.select([target, *predictors]).drop_nulls()
        n_total, k = clean.height, len(predictors)
        if n_total < k + 2:
            raise ToolArgError(
                f"Only {n_total} complete rows for {k} predictor(s) — not enough to fit."
            )

        raw_test = args.get("test_size")
        if raw_test is None:
            test_size = 0.2 if n_total >= 50 else 0.0
        else:
            try:
                test_size = float(raw_test)
            except (TypeError, ValueError):
                raise ToolArgError("'test_size' must be a number between 0 and 0.5.") from None
            if not 0 <= test_size <= 0.5:
                raise ToolArgError("'test_size' must be between 0 and 0.5.")

        y_all = clean.get_column(target).to_numpy().astype(float)
        X_all = np.column_stack(
            [np.ones(n_total), *(clean.get_column(p).to_numpy().astype(float) for p in predictors)]
        )
        n_test = int(n_total * test_size)
        if n_test > 0 and n_total - n_test >= k + 2:
            rng = np.random.default_rng(42)  # deterministic split: reproducible answers
            idx = rng.permutation(n_total)
            test_idx, train_idx = idx[:n_test], idx[n_test:]
            X, y = X_all[train_idx], y_all[train_idx]
            X_test, y_test = X_all[test_idx], y_all[test_idx]
        else:
            n_test = 0
            X, y = X_all, y_all
            X_test = y_test = None
        n = len(y)

        try:
            coefs, _residuals_ss, rank, _ = np.linalg.lstsq(X, y, rcond=None)
        except np.linalg.LinAlgError as e:
            raise ToolArgError(f"Regression failed: {e}") from e
        if rank < X.shape[1]:
            raise ToolArgError("Predictors are collinear (perfectly correlated) — drop one.")

        def _metrics(Xm, ym) -> tuple[float, float]:
            pred = Xm @ coefs
            ss_res = float(np.sum((ym - pred) ** 2))
            ss_tot = float(np.sum((ym - ym.mean()) ** 2))
            r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
            rmse = float(np.sqrt(ss_res / len(ym)))
            return r2, rmse

        r_squared, rmse_train = _metrics(X, y)
        y_hat = X @ coefs
        ss_res = float(np.sum((y - y_hat) ** 2))

        dof = n - X.shape[1]
        p_values: list[float | None] = [None] * X.shape[1]
        if dof > 0 and ss_res > 0:
            sigma2 = ss_res / dof
            try:
                cov = sigma2 * np.linalg.inv(X.T @ X)
                se = np.sqrt(np.diag(cov))
                t_stats = coefs / se
                p_values = [float(2 * (1 - sp_stats.t.cdf(abs(t), dof))) for t in t_stats]
            except np.linalg.LinAlgError:
                pass

        data: dict[str, Any] = {
            "n_rows_train": n,
            "r_squared_train": round(r_squared, 4),
            "rmse_train": round(rmse_train, 4),
            "intercept": round(float(coefs[0]), 6),
            "coefficients": [
                {
                    "predictor": p,
                    "coef": round(float(coefs[i + 1]), 6),
                    "p_value": round(p_values[i + 1], 4) if p_values[i + 1] is not None else None,
                }
                for i, p in enumerate(predictors)
            ],
        }
        if X_test is not None:
            r2_test, rmse_test = _metrics(X_test, y_test)
            data["n_rows_test"] = n_test
            data["r_squared_test"] = round(r2_test, 4)
            data["rmse_test"] = round(rmse_test, 4)
        return AnalysisResult(data=data)


_TEST_KINDS = {"ttest", "chi_square", "anova"}


class StatisticalTest(AnalysisTool):
    name = "statistical_test"
    description = (
        "Run a hypothesis test. 'ttest': compare the mean of a numeric column between two "
        "groups defined by a categorical column (needs exactly 2 groups). 'anova': compare "
        "means across 3+ groups. 'chi_square': test independence between two categorical "
        "columns. Returns the statistic, p-value and a plain-language verdict at p<0.05."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": sorted(_TEST_KINDS)},
                "value_column": {"type": "string", "description": "Numeric column (ttest/anova)"},
                "group_column": {"type": "string", "description": "Categorical grouping column (ttest/anova/chi_square)"},
                "column_b": {"type": "string", "description": "Second categorical column (chi_square only)"},
            },
            "required": ["kind"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        kind = args.get("kind") or ""
        if kind not in _TEST_KINDS:
            raise ToolArgError(f"Unknown kind {kind!r}. Use one of {sorted(_TEST_KINDS)}.")
        if kind in ("ttest", "anova"):
            return self._group_mean_test(df, args, kind)
        return self._chi_square(df, args)

    def _group_mean_test(self, df: pl.DataFrame, args: dict[str, Any], kind: str) -> AnalysisResult:
        value_column, group_column = args.get("value_column"), args.get("group_column")
        if not value_column or not group_column:
            raise ToolArgError("'value_column' and 'group_column' are required.")
        require_columns(df, [value_column, group_column])
        if not df.get_column(value_column).dtype.is_numeric():
            raise ToolArgError(f"{value_column!r} is not numeric.")
        clean = df.select([value_column, group_column]).drop_nulls()
        groups = {
            str(name): g.get_column(value_column).to_numpy().astype(float)
            for name, g in clean.group_by(group_column)
        }
        groups = {k: v for k, v in groups.items() if len(v) >= 2}
        if kind == "ttest":
            if len(groups) != 2:
                raise ToolArgError(f"'ttest' needs exactly 2 groups with data; found {len(groups)}.")
            (name_a, a), (name_b, b) = groups.items()
            stat, p = sp_stats.ttest_ind(a, b, equal_var=False)
            data = {
                "kind": "ttest",
                "group_a": {"name": name_a, "n": len(a), "mean": round(float(a.mean()), 4)},
                "group_b": {"name": name_b, "n": len(b), "mean": round(float(b.mean()), 4)},
            }
        else:
            if len(groups) < 3:
                raise ToolArgError(f"'anova' needs at least 3 groups with data; found {len(groups)}.")
            stat, p = sp_stats.f_oneway(*groups.values())
            data = {
                "kind": "anova",
                "groups": [
                    {"name": k, "n": len(v), "mean": round(float(v.mean()), 4)} for k, v in groups.items()
                ],
            }
        data.update(
            statistic=round(float(stat), 4),
            p_value=round(float(p), 6),
            significant_at_0_05=bool(p < 0.05),
        )
        return AnalysisResult(data=data)

    def _chi_square(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        col_a, col_b = args.get("group_column"), args.get("column_b")
        if not col_a or not col_b:
            raise ToolArgError("'chi_square' needs 'group_column' and 'column_b'.")
        require_columns(df, [col_a, col_b])
        clean = df.select([col_a, col_b]).drop_nulls()
        table = clean.pivot(on=col_b, index=col_a, values=col_a, aggregate_function="len").fill_null(0)
        matrix = table.drop(col_a).to_numpy().astype(float)
        if matrix.shape[0] < 2 or matrix.shape[1] < 2:
            raise ToolArgError("Need at least 2 distinct values in each column for a chi-square test.")
        stat, p, dof, _ = sp_stats.chi2_contingency(matrix)
        return AnalysisResult(
            data={
                "kind": "chi_square",
                "statistic": round(float(stat), 4),
                "p_value": round(float(p), 6),
                "degrees_of_freedom": int(dof),
                "significant_at_0_05": bool(p < 0.05),
            }
        )


_OUTLIER_METHODS = {"iqr", "zscore"}


class FlagOutliers(AnalysisTool):
    name = "flag_outliers"
    description = (
        "Read-only: detect statistical outliers in a numeric column and return them without "
        "deleting anything (unlike remove_outliers, which is destructive). Use this first to "
        "show the user what would be removed."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": {"type": "string"},
                "method": {"type": "string", "enum": sorted(_OUTLIER_METHODS)},
                "threshold": {"type": "number"},
            },
            "required": ["column"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        column = args.get("column") or ""
        require_column(df, column)
        if not df.get_column(column).dtype.is_numeric():
            raise ToolArgError(f"{column!r} is not numeric.")
        method = args.get("method") or "iqr"
        if method not in _OUTLIER_METHODS:
            raise ToolArgError(f"Unknown method {method!r}. Use one of {sorted(_OUTLIER_METHODS)}.")
        threshold = float(args.get("threshold") or (1.5 if method == "iqr" else 3.0))

        series = df.get_column(column)
        col = pl.col(column)
        if method == "iqr":
            q1, q3 = series.quantile(0.25), series.quantile(0.75)
            if q1 is None or q3 is None:
                raise ToolArgError(f"{column!r} has no data to compute quartiles.")
            iqr = q3 - q1
            lo, hi = q1 - threshold * iqr, q3 + threshold * iqr
            is_outlier = col.is_not_null() & ~col.is_between(lo, hi)
        else:
            mean, std = series.mean(), series.std()
            if mean is None or not std:
                raise ToolArgError(f"{column!r} has no variance.")
            is_outlier = col.is_not_null() & (((col - mean) / std).abs() > threshold)

        flagged = df.filter(is_outlier)
        rows = [{k: _jsonable(v) for k, v in row.items()} for row in flagged.head(50).to_dicts()]
        return AnalysisResult(
            data={
                "method": method,
                "threshold": threshold,
                "outlier_count": flagged.height,
                "total_rows": df.height,
                "sample_rows": rows,
            }
        )


class DedupeSimilarRows(MutationTool):
    name = "dedupe_similar_rows"
    description = (
        "Remove near-duplicate rows based on fuzzy text similarity in one column (e.g. "
        "'Acme Inc' vs 'ACME, Inc.'), unlike drop_duplicates which only catches exact matches. "
        "Keeps the first occurrence of each similar-text cluster."
    )
    destructive = True
    summary_key = "event.dedupe_similar_rows"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": {"type": "string", "description": "Text column to compare"},
                "threshold": {
                    "type": "number",
                    "description": "Similarity 0-100 to consider a duplicate (default 90)",
                },
            },
            "required": ["column"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column = args.get("column")
        if not column:
            raise ToolArgError("'column' is required.")
        require_column(df, column)
        if df.get_column(column).dtype != pl.String:
            raise ToolArgError(f"{column!r} is not a text column.")
        threshold = float(args.get("threshold") or 90.0)
        if not 0 < threshold <= 100:
            raise ToolArgError("'threshold' must be between 0 and 100.")
        if df.height > 20_000:
            raise ToolArgError(
                "Too many rows for fuzzy dedup (pairwise comparison is O(n^2)) — filter to "
                "under 20,000 rows first."
            )
        return {"column": column, "threshold": threshold}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        column, threshold = args["column"], args["threshold"]
        values = df.get_column(column).to_list()
        keep = [True] * len(values)
        kept_norms: list[str] = []
        for i, v in enumerate(values):
            if v is None:
                continue
            norm = " ".join(v.lower().replace(",", " ").split())
            if any(fuzz.ratio(norm, kept) >= threshold for kept in kept_norms):
                keep[i] = False
            else:
                kept_norms.append(norm)
        return df.filter(pl.Series(keep))

    def summary_params_for(self, before, after, args) -> dict:
        return {
            "column": args["column"],
            "threshold": args["threshold"],
            "rows_removed": before.height - after.height,
        }

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c, t = args["column"], args["threshold"]
        return (
            "from rapidfuzz import fuzz as _fuzz\n"
            f"_values = df[{c!r}].to_list()\n"
            "_keep, _kept = [True] * len(_values), []\n"
            "for _i, _v in enumerate(_values):\n"
            "    if _v is None:\n"
            "        continue\n"
            "    _norm = ' '.join(_v.lower().replace(',', ' ').split())\n"
            f"    if any(_fuzz.ratio(_norm, _kn) >= {t!r} for _kn in _kept):\n"
            "        _keep[_i] = False\n"
            "    else:\n"
            "        _kept.append(_norm)\n"
            "df = df.filter(pl.Series(_keep))"
        )


ALL_STATISTICS: list[AnalysisTool] = [
    PivotTable(),
    MultiGroupAggregate(),
    RollingStats(),
    LinearRegression(),
    StatisticalTest(),
    FlagOutliers(),
]

STATISTICS_MUTATIONS: list[MutationTool] = [DedupeSimilarRows()]
