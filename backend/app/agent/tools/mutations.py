"""Deterministic mutation tools. Each one:
- validates args against the live frame (errors go back to the LLM),
- executes as a pure df -> df transform,
- emits equivalent Polars code for the exported pipeline script.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from app.agent.tools.base import MutationTool, ToolArgError, require_column, require_columns

_FILTER_OPS = {"==", "!=", ">", ">=", "<", "<=", "contains", "not_contains", "is_null", "not_null"}


def normalize_number_string(v: str | None) -> str | None:
    """Normalize messy numeric text: '1 200,50' → '1200.50', '$1,200.5' → '1200.5'."""
    if v is None:
        return None
    s = "".join(ch for ch in v if ch.isdigit() or ch in ",.-+eE")
    if not s:
        return None
    if "," in s and "." in s:
        # the later symbol is the decimal separator
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        # a single trailing 3-digit group is a thousands separator ("1,200")
        if head and tail.isdigit() and len(tail) == 3 and "," not in head:
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".", 1).replace(",", "")
    return s


# emitted into exported pipeline scripts so casts replay identically
NORMALIZE_HELPER_CODE = '''\
def normalize_number_string(v):
    if v is None:
        return None
    s = "".join(ch for ch in v if ch.isdigit() or ch in ",.-+eE")
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        if head and tail.isdigit() and len(tail) == 3 and "," not in head:
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".", 1).replace(",", "")
    return s
'''
_FILL_STRATEGIES = {"mean", "median", "mode", "value", "forward", "zero"}
_CAST_TARGETS = {"int": pl.Int64, "float": pl.Float64, "string": pl.String, "bool": pl.Boolean}


def _col_param(desc: str = "Exact column name") -> dict[str, Any]:
    return {"type": "string", "description": desc}


class DropNullRows(MutationTool):
    name = "drop_null_rows"
    description = (
        "Delete rows containing null/missing values. If 'column' is given, only rows "
        "where that column is null are deleted; otherwise rows with a null in any column."
    )
    destructive = True
    summary_key = "event.drop_null_rows"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"column": _col_param("Optional: restrict to this column")},
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column = args.get("column")
        if column:
            require_column(df, column)
            return {"column": column}
        return {}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        column = args.get("column")
        return df.drop_nulls(subset=[column] if column else None)

    def to_polars_code(self, args: dict[str, Any]) -> str:
        column = args.get("column")
        return f"df = df.drop_nulls(subset=[{column!r}])" if column else "df = df.drop_nulls()"


class FillNulls(MutationTool):
    name = "fill_nulls"
    description = (
        "Fill null/missing values in a column using a strategy: 'mean', 'median', 'mode', "
        "'zero', 'forward' (previous value), or 'value' (requires 'value' argument)."
    )
    destructive = False  # adds information, removes nothing
    summary_key = "event.fill_nulls"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": _col_param(),
                "strategy": {"type": "string", "enum": sorted(_FILL_STRATEGIES)},
                "value": {"type": "string", "description": "Fill value when strategy='value'"},
            },
            "required": ["column", "strategy"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column, strategy = args.get("column"), args.get("strategy")
        if not column or not strategy:
            raise ToolArgError("Both 'column' and 'strategy' are required.")
        require_column(df, column)
        if strategy not in _FILL_STRATEGIES:
            raise ToolArgError(f"Unknown strategy {strategy!r}. Use one of {sorted(_FILL_STRATEGIES)}.")
        dtype = df.get_column(column).dtype
        if strategy in ("mean", "median", "zero") and not dtype.is_numeric():
            raise ToolArgError(f"Strategy {strategy!r} needs a numeric column; {column!r} is {dtype}.")
        out = {"column": column, "strategy": strategy}
        if strategy == "value":
            if "value" not in args or args["value"] is None:
                raise ToolArgError("strategy='value' requires the 'value' argument.")
            out["value"] = str(args["value"])
        return out

    def _fill_expr(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.Expr:
        column, strategy = args["column"], args["strategy"]
        col = pl.col(column)
        if strategy == "mean":
            return col.fill_null(col.mean())
        if strategy == "median":
            return col.fill_null(col.median())
        if strategy == "mode":
            return col.fill_null(col.drop_nulls().mode().first())
        if strategy == "zero":
            return col.fill_null(0)
        if strategy == "forward":
            return col.fill_null(strategy="forward")
        # value: cast the string to the column dtype when possible
        dtype = df.get_column(column).dtype
        raw = args["value"]
        try:
            value = pl.lit(raw).cast(dtype) if dtype != pl.String else pl.lit(raw)
        except Exception:
            value = pl.lit(raw)
        return col.fill_null(value)

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.with_columns(self._fill_expr(df, args))

    def summary_params_for(self, before: pl.DataFrame, after: pl.DataFrame, args: dict) -> dict:
        filled = before.get_column(args["column"]).null_count()
        return {"column": args["column"], "strategy": args["strategy"], "filled": filled}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c, s = args["column"], args["strategy"]
        exprs = {
            "mean": f"pl.col({c!r}).fill_null(pl.col({c!r}).mean())",
            "median": f"pl.col({c!r}).fill_null(pl.col({c!r}).median())",
            "mode": f"pl.col({c!r}).fill_null(pl.col({c!r}).drop_nulls().mode().first())",
            "zero": f"pl.col({c!r}).fill_null(0)",
            "forward": f'pl.col({c!r}).fill_null(strategy="forward")',
            "value": f"pl.col({c!r}).fill_null({args.get('value')!r})",
        }
        return f"df = df.with_columns({exprs[s]})"


class DropColumns(MutationTool):
    name = "drop_columns"
    description = "Delete one or more columns from the dataset."
    destructive = True
    summary_key = "event.drop_columns"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "columns": {"type": "array", "items": {"type": "string"}, "description": "Column names to delete"}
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
        if len(columns) >= df.width:
            raise ToolArgError("Refusing to delete every column in the dataset.")
        return {"columns": columns}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.drop(args["columns"])

    def summary_params_for(self, before, after, args) -> dict:
        return {"columns": ", ".join(args["columns"]), "count": len(args["columns"])}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        return f"df = df.drop({args['columns']!r})"


class RenameColumn(MutationTool):
    name = "rename_column"
    description = "Rename a column."
    destructive = False
    summary_key = "event.rename_column"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"column": _col_param("Current name"), "new_name": {"type": "string"}},
            "required": ["column", "new_name"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column, new_name = args.get("column"), (args.get("new_name") or "").strip()
        if not column or not new_name:
            raise ToolArgError("Both 'column' and 'new_name' are required.")
        require_column(df, column)
        if new_name in df.columns and new_name != column:
            raise ToolArgError(f"Column {new_name!r} already exists.")
        return {"column": column, "new_name": new_name}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.rename({args["column"]: args["new_name"]})

    def summary_params_for(self, before, after, args) -> dict:
        return {"column": args["column"], "new_name": args["new_name"]}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        return f"df = df.rename({{{args['column']!r}: {args['new_name']!r}}})"


class FilterRows(MutationTool):
    name = "filter_rows"
    description = (
        "Keep only rows matching a condition. Operators: ==, !=, >, >=, <, <=, "
        "contains, not_contains (substring, strings only), is_null, not_null."
    )
    destructive = True
    summary_key = "event.filter_rows"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": _col_param(),
                "op": {"type": "string", "enum": sorted(_FILTER_OPS)},
                "value": {"type": "string", "description": "Comparison value (omit for is_null/not_null)"},
            },
            "required": ["column", "op"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column, op = args.get("column"), args.get("op")
        if not column or not op:
            raise ToolArgError("Both 'column' and 'op' are required.")
        require_column(df, column)
        if op not in _FILTER_OPS:
            raise ToolArgError(f"Unknown operator {op!r}. Use one of {sorted(_FILTER_OPS)}.")
        out: dict[str, Any] = {"column": column, "op": op}
        if op not in ("is_null", "not_null"):
            if "value" not in args or args["value"] is None:
                raise ToolArgError(f"Operator {op!r} requires 'value'.")
            out["value"] = str(args["value"])
            dtype = df.get_column(column).dtype
            if op in ("contains", "not_contains") and dtype != pl.String:
                raise ToolArgError(f"'{op}' works on text columns; {column!r} is {dtype}.")
            if op in (">", ">=", "<", "<=") and dtype.is_numeric():
                try:
                    float(out["value"])
                except ValueError:
                    raise ToolArgError(
                        f"Value {out['value']!r} is not numeric but {column!r} is {dtype}."
                    ) from None
        return out

    def _expr(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.Expr:
        column, op = args["column"], args["op"]
        col = pl.col(column)
        if op == "is_null":
            return col.is_null()
        if op == "not_null":
            return col.is_not_null()
        dtype = df.get_column(column).dtype
        raw = args["value"]
        value: Any = raw
        if dtype.is_numeric():
            value = float(raw) if "." in raw or "e" in raw.lower() else int(float(raw))
        elif dtype.is_temporal():
            value = pl.lit(raw).str.to_datetime(strict=False)
        if op == "contains":
            return col.str.contains(raw, literal=True)
        if op == "not_contains":
            return ~col.str.contains(raw, literal=True)
        ops = {
            "==": col.__eq__, "!=": col.__ne__,
            ">": col.__gt__, ">=": col.__ge__,
            "<": col.__lt__, "<=": col.__le__,
        }
        return ops[op](value)

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.filter(self._expr(df, args))

    def summary_params_for(self, before, after, args) -> dict:
        return {
            "column": args["column"],
            "op": args["op"],
            "value": args.get("value", ""),
            "rows_removed": before.height - after.height,
        }

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c, op = args["column"], args["op"]
        v = args.get("value")
        if op == "is_null":
            return f"df = df.filter(pl.col({c!r}).is_null())"
        if op == "not_null":
            return f"df = df.filter(pl.col({c!r}).is_not_null())"
        if op == "contains":
            return f"df = df.filter(pl.col({c!r}).str.contains({v!r}, literal=True))"
        if op == "not_contains":
            return f"df = df.filter(~pl.col({c!r}).str.contains({v!r}, literal=True))"
        try:
            lit: Any = float(v) if v is not None and "." in v else int(v)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            lit = v
        return f"df = df.filter(pl.col({c!r}) {op} {lit!r})"


class DropDuplicates(MutationTool):
    name = "drop_duplicates"
    description = (
        "Remove duplicate rows, keeping the first occurrence. Optional 'subset' limits "
        "which columns define a duplicate."
    )
    destructive = True
    summary_key = "event.drop_duplicates"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"subset": {"type": "array", "items": {"type": "string"}}},
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        subset = args.get("subset") or None
        if isinstance(subset, str):
            subset = [subset]
        if subset:
            require_columns(df, subset)
            return {"subset": subset}
        return {}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        return df.unique(subset=args.get("subset"), keep="first", maintain_order=True)

    def to_polars_code(self, args: dict[str, Any]) -> str:
        subset = args.get("subset")
        sub = f"subset={subset!r}, " if subset else ""
        return f'df = df.unique({sub}keep="first", maintain_order=True)'


class CastColumn(MutationTool):
    name = "cast_column"
    description = (
        "Convert a column to another type: 'int', 'float', 'string', or 'bool'. "
        "Cleans common number formats (spaces, currency symbols, comma decimals) first. "
        "Values that cannot be converted become null."
    )
    destructive = False
    summary_key = "event.cast_column"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "column": _col_param(),
                "to": {"type": "string", "enum": sorted(_CAST_TARGETS)},
            },
            "required": ["column", "to"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column, to = args.get("column"), args.get("to")
        if not column or not to:
            raise ToolArgError("Both 'column' and 'to' are required.")
        require_column(df, column)
        if to not in _CAST_TARGETS:
            raise ToolArgError(f"Unknown target type {to!r}. Use one of {sorted(_CAST_TARGETS)}.")
        return {"column": column, "to": to}

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        column, to = args["column"], args["to"]
        target = _CAST_TARGETS[to]
        col = pl.col(column)
        if to in ("int", "float") and df.get_column(column).dtype == pl.String:
            # normalize "1 200,50" / "$1,200.50" / "40 AZN" before casting
            col = col.map_elements(normalize_number_string, return_dtype=pl.String)
        if to == "int" and df.get_column(column).dtype == pl.String:
            # go through float so "12.0" still lands as 12
            return df.with_columns(
                col.cast(pl.Float64, strict=False).cast(pl.Int64, strict=False).alias(column)
            )
        return df.with_columns(col.cast(target, strict=False).alias(column))

    def summary_params_for(self, before, after, args) -> dict:
        became_null = (
            after.get_column(args["column"]).null_count()
            - before.get_column(args["column"]).null_count()
        )
        return {"column": args["column"], "to": args["to"], "failed": max(0, became_null)}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c, to = args["column"], args["to"]
        target = {"int": "pl.Int64", "float": "pl.Float64", "string": "pl.String", "bool": "pl.Boolean"}[to]
        if to in ("int", "float"):
            cast_chain = (
                "cast(pl.Float64, strict=False).cast(pl.Int64, strict=False)"
                if to == "int"
                else f"cast({target}, strict=False)"
            )
            return (
                f"if df.get_column({c!r}).dtype == pl.String:\n"
                f"    df = df.with_columns(\n"
                f"        pl.col({c!r})\n"
                f"        .map_elements(normalize_number_string, return_dtype=pl.String)\n"
                f"        .{cast_chain}\n"
                f"        .alias({c!r})\n"
                f"    )\n"
                f"else:\n"
                f"    df = df.with_columns(pl.col({c!r}).cast({target}, strict=False))"
            )
        return f"df = df.with_columns(pl.col({c!r}).cast({target}, strict=False))"


class ParseDates(MutationTool):
    name = "parse_dates"
    description = (
        "Convert a text column to datetime. Optional 'format' uses strftime codes "
        "(e.g. '%d.%m.%Y'); without it, common formats are tried automatically."
    )
    destructive = False
    summary_key = "event.parse_dates"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"column": _col_param(), "format": {"type": "string"}},
            "required": ["column"],
        }

    def validate(self, df: pl.DataFrame, args: dict[str, Any]) -> dict[str, Any]:
        column = args.get("column")
        if not column:
            raise ToolArgError("'column' is required.")
        require_column(df, column)
        if df.get_column(column).dtype != pl.String:
            raise ToolArgError(f"{column!r} is not a text column ({df.get_column(column).dtype}).")
        out: dict[str, Any] = {"column": column}
        if args.get("format"):
            out["format"] = args["format"]
        return out

    def execute(self, df: pl.DataFrame, args: dict[str, Any]) -> pl.DataFrame:
        column = args["column"]
        fmt = args.get("format")
        expr = pl.col(column).str.to_datetime(format=fmt, strict=False, time_unit="us")
        return df.with_columns(expr.alias(column))

    def summary_params_for(self, before, after, args) -> dict:
        failed = (
            after.get_column(args["column"]).null_count()
            - before.get_column(args["column"]).null_count()
        )
        return {"column": args["column"], "failed": max(0, failed)}

    def to_polars_code(self, args: dict[str, Any]) -> str:
        c = args["column"]
        fmt = args.get("format")
        fmt_arg = f"format={fmt!r}, " if fmt else ""
        return (
            f"df = df.with_columns(pl.col({c!r}).str.to_datetime({fmt_arg}strict=False).alias({c!r}))"
        )


ALL_MUTATIONS: list[MutationTool] = [
    DropNullRows(),
    FillNulls(),
    DropColumns(),
    RenameColumn(),
    FilterRows(),
    DropDuplicates(),
    CastColumn(),
    ParseDates(),
]
