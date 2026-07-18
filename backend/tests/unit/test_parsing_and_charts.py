from app.agent.chart_spec import MAX_POINTS, validate_chart
from app.llm.parsing import extract_code, extract_json


class TestExtractJson:
    def test_plain(self):
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_fenced(self):
        assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}

    def test_prose_around(self):
        assert extract_json('Here you go:\n{"a": [1, 2]}\nHope it helps!') == {"a": [1, 2]}

    def test_trailing_comma(self):
        assert extract_json('{"a": 1, "b": [1, 2,],}') == {"a": 1, "b": [1, 2]}

    def test_python_literals(self):
        assert extract_json('{"ok": True, "x": None}') == {"ok": True, "x": None}

    def test_hopeless(self):
        assert extract_json("no json here at all") is None

    def test_array(self):
        assert extract_json("[1, 2, 3]") == [1, 2, 3]


class TestExtractCode:
    def test_fenced_python(self):
        assert extract_code("```python\nx = 1\n```") == "x = 1"

    def test_bare(self):
        assert extract_code("x = 1") == "x = 1"


class TestChartSpec:
    def test_valid_bar(self):
        spec = validate_chart(
            {"type": "bar", "title": "t", "x": ["a", "b"], "series": [{"name": "s", "data": [1, 2]}]}
        )
        assert spec is not None
        assert spec.type == "bar"

    def test_y_shorthand(self):
        spec = validate_chart({"type": "line", "x": [1, 2], "y": [3, 4]})
        assert spec is not None
        assert spec.series[0].data == [3, 4]

    def test_bare_series_arrays(self):
        spec = validate_chart({"type": "bar", "x": ["a"], "series": [[5]]})
        assert spec is not None
        assert spec.series[0].data == [5]

    def test_nan_and_strings_coerced(self):
        spec = validate_chart(
            {"type": "bar", "x": ["a", "b", "c"], "series": [{"name": "", "data": ["1.5", float("nan"), None]}]}
        )
        assert spec.series[0].data == [1.5, None, None]

    def test_unknown_type_defaults_to_bar(self):
        spec = validate_chart({"type": "sunburst", "x": ["a"], "series": [{"name": "", "data": [1]}]})
        assert spec.type == "bar"

    def test_downsampling(self):
        n = 5000
        spec = validate_chart(
            {"type": "line", "x": list(range(n)), "series": [{"name": "", "data": list(range(n))}]}
        )
        assert spec.downsampled
        assert len(spec.series[0].data) <= MAX_POINTS + 1

    def test_empty_rejected(self):
        assert validate_chart({"type": "bar", "x": [], "series": []}) is None
        assert validate_chart("not a dict") is None
        assert validate_chart(None) is None
