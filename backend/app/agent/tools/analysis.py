"""Cheap read-only analysis tools executed in-process (no sandbox needed).

They cover the most common questions instantly; anything beyond them goes
through the sandboxed `run_analysis_code` tool.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from app.agent.tools.base import AnalysisResult, AnalysisTool, ToolArgError, require_column


def _jsonable(v: Any) -> Any:
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


class DescribeColumn(AnalysisTool):
    name = "describe_column"
    description = "Summary statistics for one column (count, nulls, min/max/mean/std or top values)."

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"column": {"type": "string"}},
            "required": ["column"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        column = args.get("column") or ""
        require_column(df, column)
        s = df.get_column(column)
        out: dict[str, Any] = {
            "column": column,
            "dtype": str(s.dtype),
            "count": s.len(),
            "nulls": s.null_count(),
            "unique": s.n_unique(),
        }
        non_null = s.drop_nulls()
        if not non_null.is_empty():
            if s.dtype.is_numeric():
                out.update(
                    min=_jsonable(non_null.min()),
                    max=_jsonable(non_null.max()),
                    mean=_jsonable(float(non_null.mean())),
                    std=_jsonable(float(non_null.std()) if non_null.len() > 1 else 0.0),
                    median=_jsonable(non_null.median()),
                )
            elif s.dtype.is_temporal():
                out.update(min=str(non_null.min()), max=str(non_null.max()))
            else:
                vc = non_null.value_counts(sort=True).head(10).rename({column: "value"})
                out["top_values"] = [
                    {"value": str(d["value"]), "count": d["count"]} for d in vc.to_dicts()
                ]
        return AnalysisResult(data=out)


class ValueCounts(AnalysisTool):
    name = "value_counts"
    description = (
        "Frequency table of a column's values (top N, default 10). "
        "Good for 'top products', 'most common categories' questions."
    )

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": {"type": "string"},
                "limit": {"type": "integer", "description": "Max rows to return, default 10"},
            },
            "required": ["column"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        column = args.get("column") or ""
        require_column(df, column)
        limit = max(1, min(int(args.get("limit") or 10), 50))
        vc = (
            df.get_column(column)
            .drop_nulls()
            .value_counts(sort=True)
            .head(limit)
            .rename({column: "value"})
        )
        rows = [{"value": str(d["value"]), "count": d["count"]} for d in vc.to_dicts()]
        chart = None
        if 1 < len(rows) <= 30:
            chart = {
                "type": "bar",
                "title": column,
                "x": [r["value"] for r in rows],
                "series": [{"name": "count", "data": [r["count"] for r in rows]}],
            }
        return AnalysisResult(data=rows, chart=chart)


class GroupAggregate(AnalysisTool):
    name = "group_aggregate"
    description = (
        "Group by one column and aggregate another: sum, mean, count, min, max, median. "
        "Answers questions like 'revenue by category' or 'average price per region'."
    )

    _AGGS = {"sum", "mean", "count", "min", "max", "median"}

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "group_by": {"type": "string"},
                "column": {"type": "string", "description": "Column to aggregate (optional for count)"},
                "agg": {"type": "string", "enum": sorted(self._AGGS)},
                "limit": {"type": "integer", "description": "Top N groups, default 20"},
            },
            "required": ["group_by", "agg"],
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        group_by = args.get("group_by") or ""
        agg = args.get("agg") or ""
        require_column(df, group_by)
        if agg not in self._AGGS:
            raise ToolArgError(f"Unknown agg {agg!r}. Use one of {sorted(self._AGGS)}.")
        limit = max(1, min(int(args.get("limit") or 20), 100))

        if agg == "count":
            result = df.group_by(group_by).len(name="value")
        else:
            column = args.get("column") or ""
            require_column(df, column)
            if not df.get_column(column).dtype.is_numeric():
                raise ToolArgError(f"Aggregation {agg!r} needs a numeric column; {column!r} is not.")
            expr = getattr(pl.col(column), agg)().alias("value")
            result = df.group_by(group_by).agg(expr)

        result = result.sort("value", descending=True, nulls_last=True).head(limit)
        rows = [
            {"group": str(d[group_by]), "value": _jsonable(d["value"])} for d in result.to_dicts()
        ]
        chart = None
        if 1 < len(rows) <= 30:
            chart = {
                "type": "bar",
                "title": f"{agg}({args.get('column', '*')}) by {group_by}",
                "x": [r["group"] for r in rows],
                "series": [{"name": agg, "data": [r["value"] for r in rows]}],
            }
        return AnalysisResult(data=rows, chart=chart)


class Correlation(AnalysisTool):
    name = "correlation"
    description = "Pearson correlation between two numeric columns, or full matrix when omitted."

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"column_a": {"type": "string"}, "column_b": {"type": "string"}},
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        a, b = args.get("column_a"), args.get("column_b")
        numeric = [c for c in df.columns if df.get_column(c).dtype.is_numeric()]
        if a and b:
            require_column(df, a)
            require_column(df, b)
            for c in (a, b):
                if c not in numeric:
                    raise ToolArgError(f"{c!r} is not numeric.")
            pair = df.select([a, b]).drop_nulls()
            if pair.height < 2:
                raise ToolArgError("Not enough non-null rows to correlate.")
            corr = pair.select(pl.corr(a, b)).item()
            return AnalysisResult(data={"column_a": a, "column_b": b, "pearson": _jsonable(corr)})
        if len(numeric) < 2:
            raise ToolArgError("Need at least two numeric columns for a correlation matrix.")
        numeric = numeric[:10]  # keep the matrix readable
        matrix = {}
        clean = df.select(numeric).drop_nulls()
        if clean.height < 2:
            raise ToolArgError("Not enough complete rows to correlate.")
        for x in numeric:
            matrix[x] = {
                y: _jsonable(round(clean.select(pl.corr(x, y)).item() or 0.0, 4)) for y in numeric
            }
        return AnalysisResult(data={"columns": numeric, "matrix": matrix})


class ShowRows(AnalysisTool):
    name = "show_rows"
    description = "Return sample rows (head/tail/random) so the user can inspect raw data. Max 50."

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["head", "tail", "random"]},
                "limit": {"type": "integer"},
            },
        }

    def run(self, df: pl.DataFrame, args: dict[str, Any]) -> AnalysisResult:
        mode = args.get("mode") or "head"
        limit = max(1, min(int(args.get("limit") or 5), 50))
        if mode == "tail":
            sample = df.tail(limit)
        elif mode == "random":
            sample = df.sample(min(limit, df.height), seed=42) if df.height else df
        else:
            sample = df.head(limit)
        rows = [{k: _jsonable(v) for k, v in row.items()} for row in sample.to_dicts()]
        return AnalysisResult(data={"rows": rows, "columns": df.columns})


ALL_ANALYSIS: list[AnalysisTool] = [
    DescribeColumn(),
    ValueCounts(),
    GroupAggregate(),
    Correlation(),
    ShowRows(),
]
