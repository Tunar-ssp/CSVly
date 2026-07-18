import polars as pl
import pytest

from app.errors import EmptyFileError, UnsupportedFormatError
from app.ingestion.loader import LoadResult, NeedsSheetChoice, load_file
from app.ingestion.models import SemanticType
from app.ingestion.profiler import build_profile


def load(fixtures_dir, name, **kw):
    return load_file(fixtures_dir / name, name, **kw)


def profile_of(result: LoadResult):
    return build_profile(result.df, result.meta, result.warnings)


class TestLoader:
    def test_semicolon_detection(self, fixtures_dir):
        r = load(fixtures_dir, "clean_semicolon.csv")
        assert r.meta.separator == ";"
        assert r.df.shape == (2, 3)

    def test_empty_file(self, fixtures_dir):
        with pytest.raises(EmptyFileError):
            load(fixtures_dir, "empty.csv")

    def test_header_only(self, fixtures_dir):
        r = load(fixtures_dir, "header_only.csv")
        assert r.df.height == 0
        assert any(w.key == "warning.header_only" for w in r.warnings)

    def test_single_column(self, fixtures_dir):
        r = load(fixtures_dir, "single_column.csv")
        assert r.df.shape == (3, 1)

    def test_cp1251(self, fixtures_dir):
        r = load(fixtures_dir, "cp1251.csv")
        assert "имя" in r.df.columns
        assert r.df.height == 2

    def test_bom(self, fixtures_dir):
        r = load(fixtures_dir, "utf8_bom.csv")
        assert r.df.columns[0] in ("a", "﻿a")  # BOM must not corrupt data
        assert r.df.height == 1

    def test_ragged_rows_permissive(self, fixtures_dir):
        r = load(fixtures_dir, "ragged.csv")
        assert r.df.width == 3

    def test_duplicate_columns_renamed(self, fixtures_dir):
        r = load(fixtures_dir, "dup_columns.csv")
        assert len(set(r.df.columns)) == 3
        assert any(w.key == "warning.duplicate_column" for w in r.warnings)

    def test_tabs_and_pipes(self, fixtures_dir):
        assert load(fixtures_dir, "tabs.csv").meta.separator == "\t"
        assert load(fixtures_dir, "pipes.csv").meta.separator == "|"

    def test_unnamed_columns(self, fixtures_dir):
        r = load(fixtures_dir, "unnamed.csv")
        assert all(c.strip() for c in r.df.columns)

    def test_excel_renamed_to_csv(self, fixtures_dir):
        r = load(fixtures_dir, "fake_extension.csv")
        assert isinstance(r, LoadResult)
        assert r.meta.format == "excel"

    def test_multi_sheet_asks(self, fixtures_dir):
        r = load(fixtures_dir, "multi_sheet.xlsx")
        assert isinstance(r, NeedsSheetChoice)
        assert r.sheets == ["Sales", "Costs"]

    def test_multi_sheet_choice(self, fixtures_dir):
        r = load(fixtures_dir, "multi_sheet.xlsx", sheet="Costs")
        assert isinstance(r, LoadResult)
        assert r.df.columns == ["y"]

    def test_unsupported_extension(self, tmp_path):
        bad = tmp_path / "data.pdf"
        bad.write_bytes(b"%PDF-1.4 whatever")
        with pytest.raises(UnsupportedFormatError):
            load_file(bad, "data.pdf")


class TestProfiler:
    def test_numeric_text_detected(self, fixtures_dir):
        p = profile_of(load(fixtures_dir, "numeric_text.csv"))
        cost = next(c for c in p.columns if c.name == "cost")
        assert cost.semantic_type == SemanticType.NUMERIC_TEXT
        assert any(w.key == "warning.numeric_stored_as_text" for w in p.warnings)

    def test_all_null_and_constant(self, fixtures_dir):
        p = profile_of(load(fixtures_dir, "null_constant.csv"))
        keys = {w.key for w in p.warnings}
        assert "warning.all_null_column" in keys
        assert "warning.constant_column" in keys

    def test_mixed_dates_warning(self, fixtures_dir):
        p = profile_of(load(fixtures_dir, "mixed_dates.csv"))
        assert any(w.key in ("warning.mixed_date_formats", "warning.ambiguous_date_order") for w in p.warnings)

    def test_duplicate_rows_counted(self):
        df = pl.DataFrame({"a": [1, 1, 2], "b": ["x", "x", "y"]})
        from app.ingestion.models import FileMeta

        p = build_profile(df, FileMeta(filename="t.csv", size_bytes=1, format="csv"))
        assert p.duplicate_row_count == 1

    def test_llm_json_is_compact(self, fixtures_dir):
        import json

        p = profile_of(load(fixtures_dir, "clean_semicolon.csv"))
        payload = p.to_llm_json()
        assert len(json.dumps(payload)) < 4000
        assert payload["rows"] == 2

    def test_date_range_extracted(self, fixtures_dir):
        r = load(fixtures_dir, "clean_semicolon.csv")
        p = profile_of(r)
        assert p.date_range is not None
        assert p.date_range["column"] == "tarix"
