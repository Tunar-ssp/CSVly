import polars as pl
import pytest

from app.agent.tools.base import ToolArgError
from app.agent.tools.mutations_extra import (
    NormalizeText,
    RemoveOutliers,
    ReplaceValues,
    SelectColumns,
    SortRows,
)


@pytest.fixture
def df():
    return pl.DataFrame(
        {
            "ad": ["  Ali ", "leyla", "NIHAD", None],
            "seher": ["Baku", "Ganja", "Baku", "Sumqayit"],
            "yas": [25, 30, 28, 27],
            "gelir": [1000.0, 1100.0, 950.0, 99999.0],
        }
    )


class TestSelectColumns:
    def test_keeps_only_listed_in_order(self, df):
        tool = SelectColumns()
        args = tool.validate(df, {"columns": ["yas", "ad"]})
        out = tool.execute(df, args)
        assert out.columns == ["yas", "ad"]
        assert out.height == df.height

    def test_dedupes_and_rejects_unknown(self, df):
        tool = SelectColumns()
        assert tool.validate(df, {"columns": ["ad", "ad"]})["columns"] == ["ad"]
        with pytest.raises(ToolArgError):
            tool.validate(df, {"columns": ["yox"]})
        with pytest.raises(ToolArgError):
            tool.validate(df, {"columns": []})

    def test_accepts_bare_string(self, df):
        tool = SelectColumns()
        assert tool.validate(df, {"columns": "seher"})["columns"] == ["seher"]


class TestSortRows:
    def test_sorts_desc_nulls_last(self, df):
        tool = SortRows()
        args = tool.validate(df, {"columns": ["ad"], "descending": True})
        out = tool.execute(df, args)
        assert out.get_column("ad").to_list()[-1] is None
        assert out.get_column("ad").to_list()[0] == "leyla"

    def test_multi_column(self, df):
        tool = SortRows()
        args = tool.validate(df, {"columns": ["seher", "yas"]})
        out = tool.execute(df, args)
        assert out.get_column("seher").to_list()[:2] == ["Baku", "Baku"]
        assert out.get_column("yas").to_list()[0] == 25


class TestReplaceValues:
    def test_exact_on_string(self, df):
        tool = ReplaceValues()
        args = tool.validate(df, {"column": "seher", "find": "Baku", "replace": "Bakı"})
        out = tool.execute(df, args)
        assert out.get_column("seher").to_list().count("Bakı") == 2

    def test_exact_on_numeric_casts(self, df):
        tool = ReplaceValues()
        args = tool.validate(df, {"column": "yas", "find": "25", "replace": "26"})
        out = tool.execute(df, args)
        assert 26 in out.get_column("yas").to_list()
        assert 25 not in out.get_column("yas").to_list()

    def test_substring_needs_text_column(self, df):
        tool = ReplaceValues()
        with pytest.raises(ToolArgError):
            tool.validate(df, {"column": "yas", "find": "2", "replace": "3", "mode": "substring"})

    def test_invalid_regex_rejected(self, df):
        tool = ReplaceValues()
        with pytest.raises(ToolArgError):
            tool.validate(df, {"column": "seher", "find": "[", "replace": "x", "mode": "regex"})

    def test_changed_count_in_summary(self, df):
        tool = ReplaceValues()
        args = tool.validate(df, {"column": "seher", "find": "Baku", "replace": "Bakı"})
        out = tool.execute(df, args)
        assert tool.summary_params_for(df, out, args)["changed"] == 2


class TestNormalizeText:
    def test_trim_and_lowercase(self, df):
        tool = NormalizeText()
        args = tool.validate(df, {"column": "ad", "operations": ["trim", "lowercase"]})
        out = tool.execute(df, args)
        assert out.get_column("ad").to_list()[:3] == ["ali", "leyla", "nihad"]

    def test_null_preserved(self, df):
        tool = NormalizeText()
        args = tool.validate(df, {"column": "ad", "operations": ["trim"]})
        assert tool.execute(df, args).get_column("ad").to_list()[3] is None

    def test_rejects_numeric_column_and_bad_op(self, df):
        tool = NormalizeText()
        with pytest.raises(ToolArgError):
            tool.validate(df, {"column": "yas", "operations": ["trim"]})
        with pytest.raises(ToolArgError):
            tool.validate(df, {"column": "ad", "operations": ["explode"]})


class TestRemoveOutliers:
    def test_iqr_removes_extreme(self, df):
        tool = RemoveOutliers()
        args = tool.validate(df, {"column": "gelir"})
        out = tool.execute(df, args)
        assert 99999.0 not in out.get_column("gelir").to_list()
        assert out.height == 3

    def test_zscore_threshold(self, df):
        tool = RemoveOutliers()
        args = tool.validate(df, {"column": "gelir", "method": "zscore", "threshold": 1.0})
        out = tool.execute(df, args)
        assert out.height < df.height

    def test_nulls_kept(self):
        tool = RemoveOutliers()
        frame = pl.DataFrame({"x": [1.0, 2.0, 3.0, None, 1000.0]})
        args = tool.validate(frame, {"column": "x"})
        out = tool.execute(frame, args)
        assert None in out.get_column("x").to_list()
        assert 1000.0 not in out.get_column("x").to_list()

    def test_rejects_non_numeric_and_bad_threshold(self, df):
        tool = RemoveOutliers()
        with pytest.raises(ToolArgError):
            tool.validate(df, {"column": "ad"})
        with pytest.raises(ToolArgError):
            tool.validate(df, {"column": "gelir", "threshold": -1})


@pytest.mark.parametrize(
    "tool_cls,args",
    [
        (SelectColumns, {"columns": ["ad", "yas"]}),
        (SortRows, {"columns": ["yas"], "descending": True}),
        (ReplaceValues, {"column": "seher", "find": "Baku", "replace": "Bakı"}),
        (ReplaceValues, {"column": "seher", "find": "a", "replace": "ə", "mode": "substring"}),
        (NormalizeText, {"column": "ad", "operations": ["trim", "collapse_spaces", "titlecase"]}),
        (RemoveOutliers, {"column": "gelir"}),
        (RemoveOutliers, {"column": "gelir", "method": "zscore", "threshold": 2.0}),
    ],
)
def test_exported_code_matches_execute(df, tool_cls, args):
    tool = tool_cls()
    validated = tool.validate(df, args)
    expected = tool.execute(df, validated)
    scope = {"pl": pl, "df": df}
    exec(tool.to_polars_code(validated), scope)
    assert scope["df"].equals(expected), f"code drifted for {tool.name}"
