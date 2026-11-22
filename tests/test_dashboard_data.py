"""Tests für die Dashboard-Datenfunktionen."""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from dashboard_data import (
    _calculate_average_series,
    _calculate_stats,
    _contact_timeline,
    _current_values,
    _device_chips,
    _device_status,
    _heartbeat_events,
    _led_value,
    _recent_batches,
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
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        "measurements": measurements or {},
    }
    if states is not None:
        result["states"] = states
    return result


def _store_batches(tmp_path, batches):
    store = BatchStore(tmp_path / "otter.db")
    with sqlite3.connect(store.path) as conn:
        for batch in batches:
            conn.execute(
                "INSERT INTO batches "
                "(batch_id, logger_id, sequence, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    batch["batch_id"],
                    batch["logger_id"],
                    batch["sequence"],
                    json.dumps(batch),
                    batch.get("created_at", ""),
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
    def test_average_of_multiple_sensors(self):
        batches = [
            _make_batch(
                {
                    "a.temperature": {"value": 10.0},
                    "b.temperature": {"value": 20.0},
                },
                created_at="2026-10-27T10:00:00+00:00",
            )
        ]
        sensor_keys = [("a", "A", "a.temperature"), ("b", "B", "b.temperature")]
        series = _calculate_average_series(batches, sensor_keys)
        assert len(series) == 1
        assert series[0]["value"] == 15.0

    def test_skips_batches_without_values(self):
        batches = [_make_batch({}, created_at="2026-10-27T10:00:00+00:00")]
        series = _calculate_average_series(batches, [("a", "A", "a.temperature")])
        assert series == []

    def test_time_conversion(self):
        batches = [
            _make_batch(
                {"a.temperature": {"value": 10.0}},
                created_at="2026-10-27T10:00:00+00:00",
            )
        ]
        series = _calculate_average_series(batches, [("a", "A", "a.temperature")])
        assert series[0]["label"] == "11:00"
        assert series[0]["date"] == "2026-10-27"


class TestCurrentValues:
    def test_empty(self):
        current = _current_values([])
        assert current["last_batch"] == "–"
        assert current["temp_101"] == 0.0

    def test_extracts_values(self):
        batch = _make_batch(
            {
                "atmoweb_101.temperature_1": {"value": 23.5},
                "atmoweb_101.humidity": {"value": 60.0},
                "freezer.temperature": {"value": -80.0},
            },
            created_at="2026-10-27T10:00:00+00:00",
        )
        current = _current_values([batch])
        assert current["temp_101"] == 23.5
        assert current["hum_101"] == 60.0
        assert current["temp_freezer"] == -80.0


class TestRecentBatches:
    def test_returns_recent(self, tmp_path):
        now = datetime.now(timezone.utc)
        batches = [
            _make_batch(
                created_at=(now - timedelta(hours=1)).isoformat(), batch_id="b1", sequence=1
            ),
            _make_batch(
                created_at=(now - timedelta(hours=2)).isoformat(), batch_id="b2", sequence=2
            ),
        ]
        store = _store_batches(tmp_path, batches)
        result = _recent_batches(store, hours=48)
        assert len(result) == 2

    def test_filters_old(self, tmp_path):
        now = datetime.now(timezone.utc)
        batches = [
            _make_batch(
                created_at=(now - timedelta(hours=1)).isoformat(), batch_id="b1", sequence=1
            ),
            _make_batch(
                created_at=(now - timedelta(hours=100)).isoformat(), batch_id="b2", sequence=2
            ),
        ]
        store = _store_batches(tmp_path, batches)
        result = _recent_batches(store, hours=48)
        assert len(result) == 1

    def test_respects_limit(self, tmp_path):
        now = datetime.now(timezone.utc)
        batches = [
            _make_batch(
                created_at=(now - timedelta(minutes=i)).isoformat(),
                batch_id=f"b{i}",
                sequence=i,
            )
            for i in range(5)
        ]
        store = _store_batches(tmp_path, batches)
        result = _recent_batches(store, hours=48, limit=3)
        assert len(result) == 3

    def test_chronological_order(self, tmp_path):
        now = datetime.now(timezone.utc)
        batches = [
            _make_batch(
                created_at=(now - timedelta(hours=2)).isoformat(), batch_id="b1", sequence=1
            ),
            _make_batch(
                created_at=(now - timedelta(hours=1)).isoformat(), batch_id="b2", sequence=2
            ),
        ]
        store = _store_batches(tmp_path, batches)
        result = _recent_batches(store, hours=48)
        assert result[0]["created_at"] < result[1]["created_at"]


class TestDeviceStatusWithStates:
    def test_battery_low_sets_warn(self):
        batches = [
            _make_batch(
                {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5)},
                states={"weatherhub_0101f89974e0": {"battery_low": True}},
            )
        ]
        assert (
            _device_status(batches, "weatherhub_0101f89974e0", "weatherhub_id01") == "status-warn"
        )

    def test_alarm_sets_critical(self):
        batches = [
            _make_batch(
                {"freezer.temperature": _make_measurement(-80.0)},
                states={"freezer": {"alarms": ["ac_power_failure"]}},
            )
        ]
        assert _device_status(batches, "freezer", "freezer") == "status-critical"


class TestDeviceChips:
    def test_ok_chip(self):
        now = datetime.now(timezone.utc).isoformat()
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
        chips = _device_chips(batches, "atmoweb_101", "atmoweb")
        assert ("OK", "chip-ok") in chips

    def test_battery_low_chip(self):
        batches = [
            _make_batch(
                {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5)},
                states={"weatherhub_0101f89974e0": {"battery_low": True}},
            )
        ]
        chips = _device_chips(batches, "weatherhub_0101f89974e0", "weatherhub_id01")
        assert ("⚠ Battery low", "chip-warn") in chips

    def test_alarm_chip(self):
        batches = [
            _make_batch(
                {"freezer.temperature": _make_measurement(-80.0)},
                states={"freezer": {"alarms": ["temperature_above_high_alarm"]}},
            )
        ]
        chips = _device_chips(batches, "freezer", "freezer")
        assert ("🚨 Alarm: Overtemperature", "chip-critical") in chips

    def test_invalid_overflow_chip(self):
        batches = [
            _make_batch(
                {
                    "weatherhub_0101f89974e0.temperature_2": _make_measurement(
                        None, validity="invalid", validity_reason="overflow"
                    )
                },
            )
        ]
        chips = _device_chips(batches, "weatherhub_0101f89974e0", "weatherhub_id01")
        assert ("⛔ Sensor overflow", "chip-critical") in chips

    def test_door_open_chip(self):
        batches = [
            _make_batch(
                {"atmoweb_101.temperature_1": _make_measurement(23.5)},
                states={"atmoweb_101": {"door_open": True}},
            )
        ]
        chips = _device_chips(batches, "atmoweb_101", "atmoweb")
        assert ("Door open", "chip-info") in chips


class TestLedValue:
    def test_led_value(self):
        batches = [
            _make_batch(
                {"atmoweb_102.temperature_1": _make_measurement(24.0)},
                states={"atmoweb_102": {"lights": {"led": 2}}},
            )
        ]
        assert _led_value(batches, "atmoweb_102") == 2

    def test_no_led(self):
        batches = [_make_batch({"atmoweb_101.temperature_1": _make_measurement(23.5)})]
        assert _led_value(batches, "atmoweb_101") is None


class TestRecentBatchesReceivedAt:
    def test_received_at_is_set(self, tmp_path):
        now = datetime.now(timezone.utc)
        batches = [
            _make_batch(
                created_at=(now - timedelta(hours=1)).isoformat(),
                batch_id="b1",
                sequence=1,
            ),
        ]
        store = _store_batches(tmp_path, batches)
        result = _recent_batches(store, hours=48)
        assert len(result) == 1
        assert "_received_at" in result[0]
        assert result[0]["_received_at"] is not None

    def test_received_at_fallback_to_created_at(self, tmp_path):
        now = datetime.now(timezone.utc)
        created_at = (now - timedelta(hours=1)).isoformat()
        batches = [
            _make_batch(created_at=created_at, batch_id="b1", sequence=1),
        ]
        store = _store_batches(tmp_path, batches)
        result = _recent_batches(store, hours=48)
        assert result[0]["_received_at"] == created_at

    def test_received_at_is_read_from_db(self, tmp_path):
        now = datetime.now(timezone.utc)
        created_at = (now - timedelta(hours=2)).isoformat()
        received_at = (now - timedelta(minutes=5)).isoformat()
        batch = _make_batch(created_at=created_at, batch_id="b1", sequence=1)
        store = BatchStore(tmp_path / "otter.db")
        with sqlite3.connect(store.path) as conn:
            conn.execute(
                "INSERT INTO batches "
                "(batch_id, logger_id, sequence, payload, received_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    batch["batch_id"],
                    batch["logger_id"],
                    batch["sequence"],
                    json.dumps(batch),
                    received_at,
                    batch["created_at"],
                ),
            )
        result = _recent_batches(store, hours=48)
        assert result[0]["_received_at"] == received_at


def test_average_series_downsampled_to_500():
    # 672 Batches mit eindeutigen Zeitstempeln (7 Tage à 96 Batches)
    batches = []
    for day in range(7):
        for h in range(24):
            for m in range(0, 60, 15):
                batches.append(
                    {
                        "created_at": f"2026-11-{13 - day:02d}T{h:02d}:{m:02d}:00+00:00",
                        "measurements": {
                            "sensor_a.temperature": {"value": 20.0},
                            "sensor_b.temperature": {"value": 22.0},
                        },
                    }
                )
    assert len(batches) == 672

    result = _calculate_average_series(
        batches,
        [("a", "A", "sensor_a.temperature"), ("b", "B", "sensor_b.temperature")],
    )
    assert len(result) == 500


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
    chips = _device_chips(batches, "atmoweb_101", "atmoweb")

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
    chips = _device_chips(batches, "atmoweb_101", "atmoweb")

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

    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    batches = [
        _make_batch(
            {"atmoweb_101.humidity": _make_measurement(30.0, unit="percent", measured_at=old_time)},
            created_at=old_time,
        )
    ]
    chips = _device_chips(batches, "atmoweb_101", "atmoweb")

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

    old_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    batches = [
        _make_batch(
            {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5, measured_at=old_time)},
            created_at=old_time,
            states={"weatherhub_0101f89974e0": {"battery_low": True}},
        )
    ]
    chips = _device_chips(batches, "weatherhub_0101f89974e0", "weatherhub_id01")

    assert ("⚠ Battery low", "chip-warn") in chips
    assert any("No data for" in text for text, _ in chips)


def test_recent_batches_filters_by_created_at(tmp_path):
    """_recent_batches filtert nach created_at, nicht nach received_at."""
    now = datetime.now(timezone.utc)
    # Batch mit alter created_at, aber frischer received_at
    old_created = (now - timedelta(hours=100)).isoformat()
    fresh_received = (now - timedelta(minutes=5)).isoformat()
    batch = _make_batch(created_at=old_created, batch_id="b1", sequence=1)
    store = BatchStore(tmp_path / "otter.db")
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "INSERT INTO batches "
            "(batch_id, logger_id, sequence, payload, received_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                batch["batch_id"],
                batch["logger_id"],
                batch["sequence"],
                json.dumps(batch),
                fresh_received,
                old_created,
            ),
        )

    result = _recent_batches(store, hours=48)

    # Alter Batch (created_at 100h) muss gefiltert werden,
    # obwohl received_at frisch ist.
    assert result == []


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

    def test_empty(self):
        assert _contact_timeline([], "weatherhub_abc") == []

    def test_single_event(self):
        batches = [self._batch(1000, True)]
        timeline = _contact_timeline(batches, "weatherhub_abc")
        assert len(timeline) == 1
        assert timeline[0]["open"] is True

    def test_retries_deduplicated(self):
        batches = [
            self._batch(1000, True),
            self._batch(1000, True),
            self._batch(1000, True),
        ]
        timeline = _contact_timeline(batches, "weatherhub_abc")
        assert len(timeline) == 1

    def test_multiple_events_sorted(self):
        batches = [self._batch(2000, False), self._batch(1000, True)]
        timeline = _contact_timeline(batches, "weatherhub_abc")
        assert len(timeline) == 2
        assert timeline[0]["open"] is True
        assert timeline[1]["open"] is False


class TestHeartbeatEvents:
    def _batch(self, created_at, event_transmission):
        return {
            "created_at": created_at,
            "states": {"weatherhub_abc": {"event_transmission": event_transmission}},
        }

    def test_empty(self):
        assert _heartbeat_events([], "weatherhub_abc") == []

    def test_only_events(self):
        batches = [self._batch("2026-11-20T12:00:00+00:00", True)]
        assert _heartbeat_events(batches, "weatherhub_abc") == []

    def test_heartbeats(self):
        batches = [
            self._batch("2026-11-20T12:00:00+00:00", False),
            self._batch("2026-11-20T18:00:00+00:00", False),
        ]
        heartbeats = _heartbeat_events(batches, "weatherhub_abc")
        assert len(heartbeats) == 2
        assert heartbeats[0]["time"] == "2026-11-20T18:00:00+00:00"
        assert heartbeats[1]["time"] == "2026-11-20T12:00:00+00:00"

    def test_limit(self):
        batches = [self._batch(f"2026-11-20T{h:02d}:00:00+00:00", False) for h in range(10)]
        heartbeats = _heartbeat_events(batches, "weatherhub_abc", limit=4)
        assert len(heartbeats) == 4
