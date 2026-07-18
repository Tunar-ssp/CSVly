"""Additional mutation tools: column subsetting, sorting, value replacement,
text normalization and outlier removal. Same contract as mutations.py."""

from __future__ import annotations

import re
from typing import Any

import polars as pl

from app.agent.tools.base import MutationTool, ToolArgError, require_column, require_columns

_REPLACE_MODES = {"exact", "substring", "regex"}
_TEXT_OPS = {"trim", "lowercase", "uppercase", "titlecase", "collapse_spaces"}
_OUTLIER_METHODS = {"iqr", "zscore"}


class SelectColumns(MutationTool):
    name = "select_columns"
    description = (
        "Keep ONLY the listed columns (in the given order); every other column is removed. "
        "Use this when the user wants a subset of columns, e.g. to export one column as CSV."
    )
    destructive = True
    summary_key = "event.select_columns"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "columns": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Columns to keep, in output order",
                }
            },
            "required": ["columns"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        columns = args.get("columns") or []
        if isinstance(columns, str):
            columns = [columns]
        if not columns:
            raise ToolArgError("'columns' must be a non-empty list.")
        require_columns(df, columns)
        seen: set[str] = set()
        columns = [c for c in columns if not (c in seen or seen.add(c))]
        return {"columns": columns}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.select(args["columns"])

    def summary_params_for(self, before, after, args) -> dict:
        return {"columns": ", ".join(args["columns"]), "n": len(args["columns"])}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        return f"df = df.select({args['columns']!r})"


class SortRows(MutationTool):
    name = "sort_rows"
    description = (
        "Sort rows by one or more columns. 'descending' applies to all given columns."
    )
    destructive = False  # no information lost
    summary_key = "event.sort_rows"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "columns": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Column(s) to sort by, in priority order",
                },
                "descending": {"type": "boolean", "description": "Sort largest first (default false)"},
            },
            "required": ["columns"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        columns = args.get("columns") or []
        if isinstance(columns, str):
            columns = [columns]
        if not columns:
            raise ToolArgError("'columns' must be a non-empty list.")
        require_columns(df, columns)
        return {"columns": columns, "descending": bool(args.get("descending", False))}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.sort(args["columns"], descending=args["descending"], nulls_last=True)

    def summary_params_for(self, before, after, args) -> dict:
        return {
            "columns": ", ".join(args["columns"]),
            "direction": "desc" if args["descending"] else "asc",
        }

    def to_polars_code(self, args: dict[str, Any]) -> str:
        return (
            f"df = df.sort({args['columns']!r}, "
            f"descending={args['descending']!r}, nulls_last=True)"
        )


class ReplaceValues(MutationTool):
    name = "replace_values"
    description = (
        "Replace values in a column. Modes: 'exact' (whole cell equals 'find'), "
        "'substring' (replace every occurrence inside the cell, text columns only), "
        "'regex' (regex replacement, text columns only)."
    )
    destructive = True  # overwrites existing values
    summary_key = "event.replace_values"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": {"type": "string", "description": "Exact column name"},
                "find": {"type": "string", "description": "Value/substring/pattern to find"},
                "replace": {"type": "string", "description": "Replacement value"},
                "mode": {"type": "string", "enum": sorted(_REPLACE_MODES)},
            },
            "required": ["column", "find", "replace"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column = args.get("column")
        find, replace = args.get("find"), args.get("replace")
        if not column or find is None or replace is None:
            raise ToolArgError("'column', 'find' and 'replace' are all required.")
        require_column(df, column)
        mode = args.get("mode") or "exact"
        if mode not in _REPLACE_MODES:
            raise ToolArgError(f"Unknown mode {mode!r}. Use one of {sorted(_REPLACE_MODES)}.")
        dtype = df.get_column(column).dtype
        if mode in ("substring", "regex") and dtype != pl.String:
            raise ToolArgError(f"Mode {mode!r} needs a text column; {column!r} is {dtype}.")
        if mode == "regex":
            try:
                re.compile(str(find))
            except re.error as e:
                raise ToolArgError(f"Invalid regex {find!r}: {e}") from e
        return {"column": column, "find": str(find), "replace": str(replace), "mode": mode}

    def _expr(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.Expr:
        column, find, replace, mode = args["column"], args["find"], args["replace"], args["mode"]
        col = pl.col(column)
        if mode == "substring":
            return col.str.replace_all(find, replace, literal=True)
        if mode == "regex":
            return col.str.replace_all(find, replace)
        dtype = df.get_column(column).dtype
        if dtype == pl.String:
            return pl.when(col == find).then(pl.lit(replace)).otherwise(col)
        try:
            find_t = pl.lit(find).cast(dtype)
            replace_t = pl.lit(replace).cast(dtype)
        except Exception as e:
            raise ToolArgError(f"Cannot interpret 'find'/'replace' as {dtype}: {e}") from e
        return pl.when(col == find_t).then(replace_t).otherwise(col)

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.with_columns(self._expr(df, args).alias(args["column"]))

    def summary_params_for(self, before, after, args) -> dict:
        changed = int(
            (before.get_column(args["column"]) != after.get_column(args["column"]))
            .fill_null(False)
            .sum()
        )
        return {"column": args["column"], "find": args["find"], "replace": args["replace"], "changed": changed}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c, f, r, mode = args["column"], args["find"], args["replace"], args["mode"]
        if mode == "substring":
            expr = f"pl.col({c!r}).str.replace_all({f!r}, {r!r}, literal=True)"
        elif mode == "regex":
            expr = f"pl.col({c!r}).str.replace_all({f!r}, {r!r})"
        else:
            expr = (
                f"pl.when(pl.col({c!r}) == {f!r}).then(pl.lit({r!r}))"
                f".otherwise(pl.col({c!r}))"
            )
        return f"df = df.with_columns(({expr}).alias({c!r}))"


class NormalizeText(MutationTool):
    name = "normalize_text"
    description = (
        "Clean up a text column with one or more operations, applied in order: "
        "'trim' (strip surrounding whitespace), 'lowercase', 'uppercase', 'titlecase', "
        "'collapse_spaces' (multiple spaces -> one)."
    )
    destructive = False
    summary_key = "event.normalize_text"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": {"type": "string", "description": "Exact column name (text)"},
                "operations": {
                    "type": "array",
                    "items": {"type": "string", "enum": sorted(_TEXT_OPS)},
                    "description": "Operations to apply, in order",
                },
            },
            "required": ["column", "operations"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column = args.get("column")
        ops = args.get("operations") or []
        if isinstance(ops, str):
            ops = [ops]
        if not column or not ops:
            raise ToolArgError("'column' and a non-empty 'operations' list are required.")
        require_column(df, column)
        if df.get_column(column).dtype != pl.String:
            raise ToolArgError(f"{column!r} is not a text column ({df.get_column(column).dtype}).")
        bad = [o for o in ops if o not in _TEXT_OPS]
        if bad:
            raise ToolArgError(f"Unknown operations {bad!r}. Use {sorted(_TEXT_OPS)}.")
        return {"column": column, "operations": ops}

    @staticmethod
    def _apply_op(expr: pl.Expr, op: str) -> pl.Expr:
        if op == "trim":
            return expr.str.strip_chars()
        if op == "lowercase":
            return expr.str.to_lowercase()
        if op == "uppercase":
            return expr.str.to_uppercase()
        if op == "titlecase":
            return expr.str.to_titlecase()
        return expr.str.replace_all(r"\s+", " ")  # collapse_spaces

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        expr = pl.col(args["column"])
        for op in args["operations"]:
            expr = self._apply_op(expr, op)
        return df.with_columns(expr.alias(args["column"]))

    def summary_params_for(self, before, after, args) -> dict:
        changed = int(
            (before.get_column(args["column"]) != after.get_column(args["column"]))
            .fill_null(False)
            .sum()
        )
        return {"column": args["column"], "operations": ", ".join(args["operations"]), "changed": changed}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c = args["column"]
        expr = f"pl.col({c!r})"
        for op in args["operations"]:
            expr += {
                "trim": ".str.strip_chars()",
                "lowercase": ".str.to_lowercase()",
                "uppercase": ".str.to_uppercase()",
                "titlecase": ".str.to_titlecase()",
                "collapse_spaces": '.str.replace_all(r"\\s+", " ")',
            }[op]
        return f"df = df.with_columns(({expr}).alias({c!r}))"


class RemoveOutliers(MutationTool):
    name = "remove_outliers"
    description = (
        "Delete statistical-outlier rows based on a numeric column. Methods: 'iqr' "
        "(outside Q1-1.5*IQR .. Q3+1.5*IQR) or 'zscore' (|z| > threshold, default 3). "
        "Rows where the column is null are kept."
    )
    destructive = True
    summary_key = "event.remove_outliers"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": {"type": "string", "description": "Numeric column to test"},
                "method": {"type": "string", "enum": sorted(_OUTLIER_METHODS)},
                "threshold": {
                    "type": "number",
                    "description": "zscore: max |z| (default 3). iqr: IQR multiplier (default 1.5).",
                },
            },
            "required": ["column"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column = args.get("column")
        if not column:
            raise ToolArgError("'column' is required.")
        require_column(df, column)
        if not df.get_column(column).dtype.is_numeric():
            raise ToolArgError(f"{column!r} is not numeric ({df.get_column(column).dtype}).")
        method = args.get("method") or "iqr"
        if method not in _OUTLIER_METHODS:
            raise ToolArgError(f"Unknown method {method!r}. Use one of {sorted(_OUTLIER_METHODS)}.")
        threshold = args.get("threshold")
        if threshold is None:
            threshold = 1.5 if method == "iqr" else 3.0
        threshold = float(threshold)
        if threshold <= 0:
            raise ToolArgError("'threshold' must be positive.")
        return {"column": column, "method": method, "threshold": threshold}

    def _keep_mask(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.Expr:
        col = pl.col(args["column"])
        series = df.get_column(args["column"])
        if args["method"] == "iqr":
            q1, q3 = series.quantile(0.25), series.quantile(0.75)
            if q1 is None or q3 is None:
                raise ToolArgError(f"{args['column']!r} has no data to compute quartiles.")
            iqr = q3 - q1
            lo, hi = q1 - args["threshold"] * iqr, q3 + args["threshold"] * iqr
            return col.is_null() | col.is_between(lo, hi)
        mean, std = series.mean(), series.std()
        if mean is None or not std:
            raise ToolArgError(f"{args['column']!r} has no variance — nothing to remove.")
        return col.is_null() | (((col - mean) / std).abs() <= args["threshold"])

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.filter(self._keep_mask(df, args))

    def summary_params_for(self, before, after, args) -> dict:
        return {
            "column": args["column"],
            "method": args["method"],
            "rows_removed": before.height - after.height,
        }

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c, t = args["column"], args["threshold"]
        if args["method"] == "iqr":
            return (
                f"_q1 = df[{c!r}].quantile(0.25)\n"
                f"_q3 = df[{c!r}].quantile(0.75)\n"
                f"_iqr = _q3 - _q1\n"
                f"df = df.filter(pl.col({c!r}).is_null() | "
                f"pl.col({c!r}).is_between(_q1 - {t!r} * _iqr, _q3 + {t!r} * _iqr))"
            )
        return (
            f"_mean = df[{c!r}].mean()\n"
            f"_std = df[{c!r}].std()\n"
            f"df = df.filter(pl.col({c!r}).is_null() | "
            f"(((pl.col({c!r}) - _mean) / _std).abs() <= {t!r}))"
        )


EXTRA_MUTATIONS: list[MutationTool] = [
    SelectColumns(),
    SortRows(),
    ReplaceValues(),
    NormalizeText(),
    RemoveOutliers(),
]
