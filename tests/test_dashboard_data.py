"""Tests für die Dashboard-Datenfunktionen."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from dashboard_constants import BERLIN
from dashboard_data import (
    _calculate_average_series,
    _calculate_stats,
    _contact_timeline,
    _current_values,
    _device_chips,
    _device_status,
    _heartbeat_events,
    _interval_for_hours,
    _system_metrics,
)
from otterpi_store import BatchStore


def _make_measurement(
    value, unit="celsius", validity="valid", measured_at=None, validity_reason=None
):
    result = {
        "value": value,
        "unit": unit,
        "measured_at": measured_at or "2026-10-27T12:00:00+00:00",
        "validity": validity,
        "source": "weatherhub",
    }
    if validity_reason is not None:
        result["validity_reason"] = validity_reason
    return result


def _make_batch(measurements=None, created_at=None, batch_id="test-batch", sequence=0, states=None):
    result = {
        "batch_id": batch_id,
        "logger_id": "loggerpi-001",
        "sequence": sequence,
        "created_at": created_at or datetime.now(UTC).isoformat(),
        "measurements": measurements or {},
    }
    if states is not None:
        result["states"] = states
    return result


def _store_batches(tmp_path, batches):
    store = BatchStore(tmp_path / "otter.db")
    with sqlite3.connect(store.path) as conn:
        for i, batch in enumerate(batches):
            measurements = batch.get("measurements", {})
            states = batch.get("states", {})
            device_key = ""
            if measurements:
                first_key = next(iter(measurements))
                device_key = first_key.split(".")[0]
            elif states:
                device_key = next(iter(states))
            conn.execute(
                "INSERT INTO batches "
                "(batch_id, logger_id, sequence, payload, created_at, device_key) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    batch.get("batch_id", f"b-{i}"),
                    batch.get("logger_id", "smarthome"),
                    batch.get("sequence", i),
                    json.dumps(batch),
                    batch.get("created_at", ""),
                    device_key,
                ),
            )
    return store


class TestCalculateStats:
    def test_empty(self):
        stats = _calculate_stats([], [])
        assert stats == {
            "temp_min": 0.0,
            "temp_max": 0.0,
            "temp_avg": 0.0,
            "hum_min": 0.0,
            "hum_max": 0.0,
            "hum_avg": 0.0,
        }

    def test_temp_only(self):
        stats = _calculate_stats([{"value": 10.0}, {"value": 20.0}], [])
        assert stats["temp_min"] == 10.0
        assert stats["temp_max"] == 20.0
        assert stats["temp_avg"] == 15.0
        assert stats["hum_avg"] == 0.0

    def test_hum_only(self):
        stats = _calculate_stats([], [{"value": 40.0}, {"value": 60.0}])
        assert stats["hum_min"] == 40.0
        assert stats["hum_max"] == 60.0
        assert stats["hum_avg"] == 50.0
        assert stats["temp_avg"] == 0.0

    def test_ignores_none(self):
        stats = _calculate_stats([{"value": 10.0}, {"value": None}], [])
        assert stats["temp_avg"] == 10.0


class TestCalculateAverageSeries:
    def test_average_of_multiple_sensors(self, tmp_path):
        now = datetime.now(UTC).isoformat()
        batches = [
            _make_batch(
                {"a.temperature": {"value": 10.0, "measured_at": now}},
                created_at=now,
                batch_id="b1",
                sequence=1,
            ),
            _make_batch(
                {"b.temperature": {"value": 20.0, "measured_at": now}},
                created_at=now,
                batch_id="b2",
                sequence=2,
            ),
        ]
        store = _store_batches(tmp_path, batches)
        sensor_keys = [("a", "A", "a.temperature"), ("b", "B", "b.temperature")]
        series = _calculate_average_series(store, sensor_keys, hours=48)
        assert len(series) == 1
        assert series[0]["value"] == 15.0

    def test_skips_batches_without_values(self, tmp_path):
        now = datetime.now(UTC).isoformat()
        batches = [_make_batch({}, created_at=now)]
        store = _store_batches(tmp_path, batches)
        series = _calculate_average_series(store, [("a", "A", "a.temperature")], hours=48)
        assert series == []

    def test_time_conversion(self, tmp_path):
        now = datetime.now(UTC).isoformat()
        batches = [
            _make_batch(
                {"a.temperature": {"value": 10.0, "measured_at": now}},
                created_at=now,
            )
        ]
        store = _store_batches(tmp_path, batches)
        series = _calculate_average_series(store, [("a", "A", "a.temperature")], hours=48)
        expected = datetime.fromisoformat(now).astimezone(BERLIN)
        expected_minute = (expected.minute // 7) * 7
        expected = expected.replace(minute=expected_minute, second=0, microsecond=0)
        assert series[0]["label"] == expected.strftime("%H:%M")
        assert series[0]["date"] == expected.strftime("%Y-%m-%d")


class TestCurrentValues:
    def test_empty(self, tmp_path):
        store = _store_batches(tmp_path, [])
        current = _current_values(store)
        assert current["last_batch"] == "–"

    def test_extracts_last_batch(self, tmp_path):
        batch = _make_batch(
            {},
            created_at="2026-10-27T10:00:00+00:00",
        )
        store = _store_batches(tmp_path, [batch])
        current = _current_values(store)
        assert current["last_batch"] == "27.10.2026 11:00 Uhr"


class TestDeviceStatusWithStates:
    def test_battery_low_sets_warn(self, tmp_path):
        batches = [
            _make_batch(
                {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5)},
                states={"weatherhub_0101f89974e0": {"battery_low": True}},
            )
        ]
        store = _store_batches(tmp_path, batches)
        assert _device_status(store, "weatherhub_0101f89974e0", "weatherhub_id01") == "status-warn"

    def test_alarm_sets_critical(self, tmp_path):
        batches = [
            _make_batch(
                {"freezer.temperature": _make_measurement(-80.0)},
                states={"freezer": {"alarms": ["ac_power_failure"]}},
            )
        ]
        store = _store_batches(tmp_path, batches)
        assert _device_status(store, "freezer", "freezer") == "status-critical"


class TestDeviceChips:
    def test_ok_chip(self, tmp_path):
        now = datetime.now(UTC).isoformat()
        batches = [
            _make_batch(
                {
                    "atmoweb_101.temperature_1": _make_measurement(23.5, measured_at=now),
                    "atmoweb_101.humidity": _make_measurement(
                        60.0, unit="percent", measured_at=now
                    ),
                }
            )
        ]
        store = _store_batches(tmp_path, batches)
        chips = _device_chips(store, "atmoweb_101", "atmoweb")
        assert ("OK", "chip-ok") in chips

    def test_battery_low_chip(self, tmp_path):
        batches = [
            _make_batch(
                {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5)},
                states={"weatherhub_0101f89974e0": {"battery_low": True}},
            )
        ]
        store = _store_batches(tmp_path, batches)
        chips = _device_chips(store, "weatherhub_0101f89974e0", "weatherhub_id01")
        assert ("⚠ Battery low", "chip-warn") in chips

    def test_invalid_overflow_chip(self, tmp_path):
        batches = [
            _make_batch(
                {
                    "weatherhub_0101f89974e0.temperature_2": _make_measurement(
                        None, validity="invalid", validity_reason="overflow"
                    )
                },
            )
        ]
        store = _store_batches(tmp_path, batches)
        chips = _device_chips(store, "weatherhub_0101f89974e0", "weatherhub_id01")
        assert ("⛔ Sensor overflow", "chip-critical") in chips

    def test_door_open_chip(self, tmp_path):
        batches = [
            _make_batch(
                {"atmoweb_101.temperature_1": _make_measurement(23.5)},
                states={"atmoweb_101": {"door_open": True}},
            )
        ]
        store = _store_batches(tmp_path, batches)
        chips = _device_chips(store, "atmoweb_101", "atmoweb")
        assert ("Door open", "chip-info") in chips


def test_average_series_downsampled_to_500(tmp_path):
    # 672 Batches mit eindeutigen Zeitstempeln (7 Tage à 96 Batches)
    now = datetime.now(UTC)
    batches = []
    for day in range(7):
        for h in range(24):
            for m in range(0, 60, 15):
                ts = (now - timedelta(days=day, hours=h, minutes=m)).isoformat()
                batches.append(
                    {
                        "batch_id": f"b-{day}-{h}-{m}",
                        "logger_id": "smarthome",
                        "sequence": len(batches),
                        "created_at": ts,
                        "measurements": {
                            "sensor_a.temperature": {"value": 20.0, "measured_at": ts},
                            "sensor_b.temperature": {"value": 22.0, "measured_at": ts},
                        },
                    }
                )
    assert len(batches) == 672

    store = _store_batches(tmp_path, batches)
    result = _calculate_average_series(
        store,
        [("a", "A", "sensor_a.temperature"), ("b", "B", "sensor_b.temperature")],
        hours=7 * 24,
        interval_minutes=30,
    )
    assert len(result) <= 500


def test_no_invalid_chip_when_limit_violation(tmp_path, monkeypatch):
    monkeypatch.setenv("SMARTHOME_CONFIG_DIR", str(tmp_path))
    (tmp_path / "alarm_limits.json").write_text(
        json.dumps(
            {
                "sensors": {
                    "atmoweb_101.temperature_1": {
                        "critical_max": 28.0,
                        "enabled": True,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    # Cache invalidieren
    from dashboard_data import _alarm_limits_cache

    _alarm_limits_cache["mtime"] = None
    _alarm_limits_cache["data"] = None

    batches = [
        _make_batch(
            {
                "atmoweb_101.temperature_1": _make_measurement(30.0),
            },
        )
    ]
    store = _store_batches(tmp_path, batches)
    chips = _device_chips(store, "atmoweb_101", "atmoweb")

    assert ("⛔ Temperature above limit", "chip-critical") in chips
    assert ("⛔ Invalid", "chip-critical") not in chips


def test_only_critical_chip_when_both_violated(tmp_path, monkeypatch):
    monkeypatch.setenv("SMARTHOME_CONFIG_DIR", str(tmp_path))
    (tmp_path / "alarm_limits.json").write_text(
        json.dumps(
            {
                "sensors": {
                    "atmoweb_101.humidity": {
                        "critical_max": 28.0,
                        "warning_max": 26.0,
                        "enabled": True,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    from dashboard_data import _alarm_limits_cache

    _alarm_limits_cache["mtime"] = None
    _alarm_limits_cache["data"] = None

    batches = [
        _make_batch(
            {"atmoweb_101.humidity": _make_measurement(30.0, unit="percent")},
        )
    ]
    store = _store_batches(tmp_path, batches)
    chips = _device_chips(store, "atmoweb_101", "atmoweb")

    assert ("⛔ Humidity above limit", "chip-critical") in chips
    assert ("⚠ Humidity above limit", "chip-warn") not in chips


def test_stale_chip_always_shown_with_crit_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("SMARTHOME_CONFIG_DIR", str(tmp_path))
    (tmp_path / "alarm_limits.json").write_text(
        json.dumps(
            {
                "sensors": {
                    "atmoweb_101.humidity": {
                        "critical_max": 28.0,
                        "enabled": True,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    from dashboard_data import _alarm_limits_cache

    _alarm_limits_cache["mtime"] = None
    _alarm_limits_cache["data"] = None

    old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    batches = [
        _make_batch(
            {"atmoweb_101.humidity": _make_measurement(30.0, unit="percent", measured_at=old_time)},
            created_at=old_time,
        )
    ]
    store = _store_batches(tmp_path, batches)
    chips = _device_chips(store, "atmoweb_101", "atmoweb")

    assert ("⛔ Humidity above limit", "chip-critical") in chips
    assert any("No data for" in text for text, _ in chips)


def test_stale_and_battery_low_both_shown(tmp_path, monkeypatch):
    monkeypatch.setenv("SMARTHOME_CONFIG_DIR", str(tmp_path))
    (tmp_path / "alarm_limits.json").write_text(
        json.dumps({"sensors": {}}),
        encoding="utf-8",
    )
    from dashboard_data import _alarm_limits_cache

    _alarm_limits_cache["mtime"] = None
    _alarm_limits_cache["data"] = None

    old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    batches = [
        _make_batch(
            {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5, measured_at=old_time)},
            created_at=old_time,
            states={"weatherhub_0101f89974e0": {"battery_low": True}},
        )
    ]
    store = _store_batches(tmp_path, batches)
    chips = _device_chips(store, "weatherhub_0101f89974e0", "weatherhub_id01")

    assert ("⚠ Battery low", "chip-warn") in chips
    assert any("No data for" in text for text, _ in chips)


def test_system_metrics_returns_dict():
    result = _system_metrics()
    assert set(result) == {"cpu_temp", "memory_used"}
    assert result["cpu_temp"] is None or isinstance(result["cpu_temp"], float)
    assert result["memory_used"] is None or isinstance(result["memory_used"], float)


def test_contact_events():
    from dashboard_data import _contact_events

    states = {
        "contact_open": True,
        "contact_since": 1000,
        "contact_previous_open": False,
        "contact_previous_since": 900,
    }
    events = _contact_events(states)

    assert len(events) == 2
    assert events[0]["label"] == "Current"
    assert events[0]["open"] is True
    assert events[0]["since"] == 1000
    assert events[1]["label"] == "Previous"
    assert events[1]["open"] is False
    assert events[1]["since"] == 900


class TestContactTimeline:
    def _batch(self, since, open_):
        return {
            "created_at": "2026-11-20T12:00:00+00:00",
            "states": {"weatherhub_abc": {"contact_open": open_, "contact_since": since}},
        }

    def test_empty(self, tmp_path):
        store = _store_batches(tmp_path, [])
        assert _contact_timeline(store, "weatherhub_abc") == []

    def test_single_event(self, tmp_path):
        batches = [self._batch(1000, True)]
        store = _store_batches(tmp_path, batches)
        timeline = _contact_timeline(store, "weatherhub_abc")
        assert len(timeline) == 1
        assert timeline[0]["open"] is True

    def test_retries_deduplicated(self, tmp_path):
        batches = [
            self._batch(1000, True),
            self._batch(1000, True),
            self._batch(1000, True),
        ]
        store = _store_batches(tmp_path, batches)
        timeline = _contact_timeline(store, "weatherhub_abc")
        assert len(timeline) == 1

    def test_multiple_events_sorted(self, tmp_path):
        batches = [self._batch(2000, False), self._batch(1000, True)]
        store = _store_batches(tmp_path, batches)
        timeline = _contact_timeline(store, "weatherhub_abc")
        assert len(timeline) == 2
        assert timeline[0]["open"] is True
        assert timeline[1]["open"] is False


class TestHeartbeatEvents:
    def _batch(self, created_at, event_transmission):
        return {
            "created_at": created_at,
            "states": {"weatherhub_abc": {"event_transmission": event_transmission}},
        }

    def test_empty(self, tmp_path):
        store = _store_batches(tmp_path, [])
        assert _heartbeat_events(store, "weatherhub_abc") == []

    def test_only_events(self, tmp_path):
        batches = [self._batch("2026-11-20T12:00:00+00:00", True)]
        store = _store_batches(tmp_path, batches)
        assert _heartbeat_events(store, "weatherhub_abc") == []

    def test_heartbeats(self, tmp_path):
        batches = [
            self._batch("2026-11-20T12:00:00+00:00", False),
            self._batch("2026-11-20T18:00:00+00:00", False),
        ]
        store = _store_batches(tmp_path, batches)
        heartbeats = _heartbeat_events(store, "weatherhub_abc")
        assert len(heartbeats) == 2
        assert heartbeats[0]["time"] == "2026-11-20T18:00:00+00:00"
        assert heartbeats[1]["time"] == "2026-11-20T12:00:00+00:00"

    def test_limit(self, tmp_path):
        batches = [self._batch(f"2026-11-20T{h:02d}:00:00+00:00", False) for h in range(10)]
        store = _store_batches(tmp_path, batches)
        heartbeats = _heartbeat_events(store, "weatherhub_abc", limit=4)
        assert len(heartbeats) == 4


class TestIntervalForHours:
    def test_24h(self):
        assert _interval_for_hours(24) == 7

    def test_48h(self):
        assert _interval_for_hours(48) == 7

    def test_7d(self):
        assert _interval_for_hours(7 * 24) == 30

    def test_14d(self):
        assert _interval_for_hours(14 * 24) == 60

    def test_30d(self):
        assert _interval_for_hours(30 * 24) == 120

    def test_90d(self):
        assert _interval_for_hours(90 * 24) == 360

    def test_365d(self):
        assert _interval_for_hours(365 * 24) == 1440


def test_average_series_aggregates_per_hour(tmp_path):
    """Mehrere Werte in derselben Stunde werden gemittelt (interval_minutes=60)."""
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    batches = [
        _make_batch(
            {
                "a.temperature": {
                    "value": 10.0,
                    "measured_at": (now + timedelta(minutes=10)).isoformat(),
                }
            },
            created_at=(now + timedelta(minutes=10)).isoformat(),
            batch_id="b1",
            sequence=1,
        ),
        _make_batch(
            {
                "a.temperature": {
                    "value": 20.0,
                    "measured_at": (now + timedelta(minutes=50)).isoformat(),
                }
            },
            created_at=(now + timedelta(minutes=50)).isoformat(),
            batch_id="b2",
            sequence=2,
        ),
    ]
    store = _store_batches(tmp_path, batches)

    series = _calculate_average_series(
        store, [("a", "A", "a.temperature")], hours=48, interval_minutes=60
    )

    assert len(series) == 1
    assert series[0]["value"] == 15.0
