"""Tests für die Dashboard-Datenfunktionen."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from dashboard_data import (
    _average_series,
    _batch_limit,
    _calculate_stats,
    _contact_timeline,
    _current_values,
    _device_chips,
    _device_status,
    _heartbeat_events,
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
        "created_at": created_at or datetime.now(UTC).isoformat(),
        "measurements": measurements or {},
    }
    if states is not None:
        result["states"] = states
    return result


def _store_batches(tmp_path, batches):
    store = BatchStore(tmp_path / "otter.db")
    with sqlite3.connect(store.path) as conn:
        for batch in batches:
            measurements = batch.get("measurements") or {}
            states = batch.get("states") or {}
            device_key = ""
            if measurements:
                device_key = next(iter(measurements)).split(".")[0]
            elif states:
                device_key = next(iter(states))
            conn.execute(
                "INSERT INTO batches "
                "(batch_id, logger_id, sequence, payload, created_at, device_key) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    batch["batch_id"],
                    batch["logger_id"],
                    batch["sequence"],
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
        now = datetime.now(UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"a.temperature": _make_measurement(10.0, measured_at=now.isoformat())},
                    created_at=now.isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {"b.temperature": _make_measurement(20.0, measured_at=now.isoformat())},
                    created_at=now.isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )
        sensor_keys = [("a", "A", "a.temperature"), ("b", "B", "b.temperature")]
        series = _average_series(store, sensor_keys, hours=48)
        assert len(series) == 1
        assert series[0]["value"] == 15.0

    def test_skips_batches_without_values(self, tmp_path):
        now = datetime.now(UTC)
        store = _store_batches(tmp_path, [_make_batch({}, created_at=now.isoformat())])
        series = _average_series(store, [("a", "A", "a.temperature")], hours=48)
        assert series == []

    def test_time_conversion(self, tmp_path):
        created = datetime(2026, 10, 27, 10, 0, tzinfo=UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"a.temperature": _make_measurement(10.0, measured_at=created.isoformat())},
                    created_at=created.isoformat(),
                )
            ],
        )
        series = _average_series(
            store,
            [("a", "A", "a.temperature")],
            hours=48 * 365,
            interval_minutes=60,
        )
        assert series[0]["label"] == "11:00"
        assert series[0]["date"] == "2026-10-27"

    def test_weights_sensors_equally(self, tmp_path):
        """Sensoren mit mehr Datenpunkten dürfen den Mittelwert nicht dominieren."""
        base = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "a.temperature": _make_measurement(
                            10.0, measured_at=(base + timedelta(minutes=10)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(minutes=10)).isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {
                        "a.temperature": _make_measurement(
                            20.0, measured_at=(base + timedelta(minutes=20)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(minutes=20)).isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
                _make_batch(
                    {
                        "b.temperature": _make_measurement(
                            30.0, measured_at=(base + timedelta(minutes=30)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(minutes=30)).isoformat(),
                    batch_id="b3",
                    sequence=3,
                ),
            ],
        )
        sensor_keys = [("a", "A", "a.temperature"), ("b", "B", "b.temperature")]
        series = _average_series(store, sensor_keys, hours=48, interval_minutes=60)
        # Sensor A: (10 + 20) / 2 = 15, Sensor B: 30 → (15 + 30) / 2 = 22.5
        assert len(series) == 1
        assert series[0]["value"] == 22.5


class TestCurrentValues:
    def test_empty(self):
        current = _current_values([])
        assert current["last_batch"] == "–"

    def test_extracts_last_batch(self):
        batch = _make_batch(
            {},
            created_at="2026-10-27T10:00:00+00:00",
        )
        current = _current_values([batch])
        assert current["last_batch"] == "27.10.2026 11:00 Uhr"


class TestBatchLimit:
    def test_scales_with_hours(self):
        assert _batch_limit(48) == 48 * 30 + 100

    def test_caps_at_max(self):
        # Alles jenseits des 90d-Presets bekommt denselben Deckel.
        assert _batch_limit(365 * 24) == _batch_limit(90 * 24)


class TestRecentBatches:
    def test_returns_recent(self, tmp_path):
        now = datetime.now(UTC)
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
        now = datetime.now(UTC)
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
        now = datetime.now(UTC)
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
        now = datetime.now(UTC)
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

    def test_custom_range_respects_limit(self, tmp_path):
        now = datetime.now(UTC)
        # Ältestes zuerst anlegen: rowid-Reihenfolge = chronologische Reihenfolge,
        # wie in der Produktion (created_at wird beim Insert gesetzt).
        batches = [
            _make_batch(
                created_at=(now - timedelta(minutes=4 - i)).isoformat(),
                batch_id=f"b{i}",
                sequence=i,
            )
            for i in range(5)
        ]
        store = _store_batches(tmp_path, batches)
        start = (now - timedelta(days=1)).strftime("%Y-%m-%d")
        end = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        result = _recent_batches(store, start_date=start, end_date=end, limit=3)
        assert len(result) == 3
        # Die drei neuesten bleiben übrig, chronologisch sortiert.
        assert [batch["batch_id"] for batch in result] == ["b2", "b3", "b4"]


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


class TestRecentBatchesReceivedAt:
    def test_received_at_is_set(self, tmp_path):
        now = datetime.now(UTC)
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
        now = datetime.now(UTC)
        created_at = (now - timedelta(hours=1)).isoformat()
        batches = [
            _make_batch(created_at=created_at, batch_id="b1", sequence=1),
        ]
        store = _store_batches(tmp_path, batches)
        result = _recent_batches(store, hours=48)
        assert result[0]["_received_at"] == created_at

    def test_received_at_is_read_from_db(self, tmp_path):
        now = datetime.now(UTC)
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

    old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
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

    old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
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
    now = datetime.now(UTC)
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
