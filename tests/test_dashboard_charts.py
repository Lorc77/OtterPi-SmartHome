"""Tests für die Chart-/JS-Helfer."""

from dashboard_charts import (
    TEMPERATURE_COLOR_STOPS,
    _render_chart_script,
    _temperature_color_js,
)


class TestTemperatureColorStops:
    def test_has_ten_stops(self):
        assert len(TEMPERATURE_COLOR_STOPS) == 10

    def test_first_stop(self):
        assert TEMPERATURE_COLOR_STOPS[0] == (-30, "#1e3a8a")

    def test_last_stop(self):
        assert TEMPERATURE_COLOR_STOPS[-1] == (50, "#b91c1c")

    def test_stops_are_sorted(self):
        temps = [t for t, _ in TEMPERATURE_COLOR_STOPS]
        assert temps == sorted(temps)

    def test_all_hex_colors(self):
        for _, color in TEMPERATURE_COLOR_STOPS:
            assert color.startswith("#")
            assert len(color) == 7


class TestTemperatureColorJs:
    def test_contains_function(self):
        js = _temperature_color_js()
        assert "function temperatureColor(temp)" in js

    def test_contains_interpolate(self):
        js = _temperature_color_js()
        assert "function interpolateHex(c0, c1, ratio)" in js

    def test_contains_stops(self):
        js = _temperature_color_js()
        assert "#1e3a8a" in js
        assert "#b91c1c" in js


class TestRenderChartScript:
    def _render(self):
        return _render_chart_script(
            chart_id="test-chart",
            chart_var="",
            labels_json="[]",
            dates_json="[]",
            temp_values_json="[]",
            hum_values_json="[]",
            limit_datasets="",
        )

    def test_contains_temperature_color(self):
        assert "temperatureColor" in self._render()

    def test_contains_segment(self):
        assert "segment:" in self._render()

    def test_contains_point_background_color(self):
        assert "pointBackgroundColor" in self._render()

    def test_contains_point_border_color(self):
        assert "pointBorderColor" in self._render()

    def test_contains_tooltip_temperature_color(self):
        js = self._render()
        assert "context.dataset.yAxisID === 'temperature'" in js
