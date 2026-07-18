import polars as pl
import pytest

from app.agent.tools.base import ToolArgError
from app.agent.tools.mutations import (
    CastColumn,
    DropColumns,
    DropDuplicates,
    DropNullRows,
    FillNulls,
    FilterRows,
    ParseDates,
    RenameColumn,
    normalize_number_string,
)


@pytest.fixture
def df():
    return pl.DataFrame(
        {
            "ad": ["a", "b", None, "b"],
            "qiymet": ["1 200,50", "$300", None, "2,500"],
            "say": [1, 2, 3, 2],
            "tarix": ["05.01.2025", "06.01.2025", "07.01.2025", "06.01.2025"],
        }
    )


class TestNormalizeNumber:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("1 200,50", "1200.50"),
            ("$1,200.50", "1200.50"),
            ("2,500", "2500"),
            ("40 AZN", "40"),
            ("-3.5%", "-3.5"),
            ("1.234,56", "1234.56"),
            ("abc", None),
            (None, None),
            ("", None),
        ],
    )
    def test_cases(self, raw, expected):
        assert normalize_number_string(raw) == expected


class TestValidation:
    def test_unknown_column_suggests(self, df):
        with pytest.raises(ToolArgError, match="Qiymet"):
            DropNullRows().validate(df, {"column": "Qiymet"})

    def test_drop_all_columns_refused(self, df):
        with pytest.raises(ToolArgError, match="every column"):
            DropColumns().validate(df, {"columns": ["ad", "qiymet", "say", "tarix"]})

    def test_fill_mean_on_text_refused(self, df):
        with pytest.raises(ToolArgError, match="numeric"):
            FillNulls().validate(df, {"column": "ad", "strategy": "mean"})

    def test_fill_value_requires_value(self, df):
        with pytest.raises(ToolArgError, match="value"):
            FillNulls().validate(df, {"column": "ad", "strategy": "value"})

    def test_rename_collision(self, df):
        with pytest.raises(ToolArgError, match="already exists"):
            RenameColumn().validate(df, {"column": "ad", "new_name": "say"})

    def test_filter_bad_op(self, df):
        with pytest.raises(ToolArgError, match="operator"):
            FilterRows().validate(df, {"column": "say", "op": "~="})

    def test_filter_numeric_value_check(self, df):
        with pytest.raises(ToolArgError, match="not numeric"):
            FilterRows().validate(df, {"column": "say", "op": ">", "value": "abc"})

    def test_parse_dates_non_string(self, df):
        with pytest.raises(ToolArgError, match="not a text column"):
            ParseDates().validate(df, {"column": "say"})


class TestExecution:
    def test_drop_null_rows_column(self, df):
        tool = DropNullRows()
        out = tool.execute(df, tool.validate(df, {"column": "ad"}))
        assert out.height == 3

    def test_cast_messy_numbers(self, df):
        tool = CastColumn()
        out = tool.execute(df, {"column": "qiymet", "to": "float"})
        assert out.get_column("qiymet").to_list() == [1200.5, 300.0, None, 2500.0]

    def test_cast_int_via_float(self):
        df = pl.DataFrame({"x": ["12.0", "7", None]})
        out = CastColumn().execute(df, {"column": "x", "to": "int"})
        assert out.get_column("x").to_list() == [12, 7, None]

    def test_dedupe_subset(self, df):
        tool = DropDuplicates()
        out = tool.execute(df, tool.validate(df, {"subset": ["ad"]}))
        assert out.height == 3  # a, b, None

    def test_filter_contains(self, df):
        tool = FilterRows()
        args = tool.validate(df, {"column": "qiymet", "op": "contains", "value": "$"})
        assert tool.execute(df, args).height == 1

    def test_parse_dates_with_format(self, df):
        tool = ParseDates()
        out = tool.execute(df, {"column": "tarix", "format": "%d.%m.%Y"})
        assert out.get_column("tarix").dtype == pl.Datetime("us")
        assert out.get_column("tarix").null_count() == 0

    def test_fill_mode(self, df):
        tool = FillNulls()
        out = tool.execute(df, {"column": "ad", "strategy": "mode"})
        assert out.get_column("ad").null_count() == 0


class TestPreview:
    def test_preview_exact_counts(self, df):
        tool = DropNullRows()
        preview = tool.preview(df, tool.validate(df, {}))
        payload = preview.to_payload()
        assert payload["rows_before"] == 4
        assert payload["rows_after"] == 3  # only one row has nulls (ad+qiymet share it)
        assert payload["summary_params"]["pct"] == 25.0

    def test_preview_does_not_mutate(self, df):
        tool = DropNullRows()
        tool.preview(df, {})
        assert df.height == 4


class TestPolarsCodeRoundTrip:
    """to_polars_code output must reproduce execute() results."""

    @pytest.mark.parametrize(
        "tool_cls,args",
        [
            (DropNullRows, {"column": "ad"}),
            (DropNullRows, {}),
            (DropColumns, {"columns": ["tarix"]}),
            (RenameColumn, {"column": "ad", "new_name": "name"}),
            (FilterRows, {"column": "say", "op": ">", "value": "1"}),
            (FilterRows, {"column": "ad", "op": "not_null"}),
            (DropDuplicates, {"subset": ["ad"]}),
            (CastColumn, {"column": "qiymet", "to": "float"}),
            (ParseDates, {"column": "tarix", "format": "%d.%m.%Y"}),
            (FillNulls, {"column": "say", "strategy": "median"}),
        ],
    )
    def test_roundtrip(self, df, tool_cls, args):
        from app.agent.tools.mutations import normalize_number_string  # noqa: F401

        tool = tool_cls()
        validated = tool.validate(df, args)
        expected = tool.execute(df, validated)
        code = tool.to_polars_code(validated)
        scope = {"pl": pl, "df": df, "normalize_number_string": normalize_number_string}
        exec(code, scope)
        assert scope["df"].equals(expected), f"code drifted for {tool.name}:\n{code}"
