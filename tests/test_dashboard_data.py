"""Tests für die Dashboard-Datenfunktionen."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from dashboard_data import (
    _average_series,
    _calculate_stats,
    _contact_openings_per_day,
    _contact_timeline,
    _current_values,
    _device_chips,
    _device_status,
    _heartbeat_events,
    _limit_status,
    _recent_batches_for_device,
    _series,
    _system_metrics,
    _time_window,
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
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5)},
                    states={"weatherhub_0101f89974e0": {"battery_low": True}},
                )
            ],
        )
        assert _device_status(store, "weatherhub_0101f89974e0", "weatherhub_id01") == "status-warn"

    def test_alarm_sets_critical(self, tmp_path):
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"freezer.temperature": _make_measurement(-80.0)},
                    states={"freezer": {"alarms": ["ac_power_failure"]}},
                )
            ],
        )
        assert _device_status(store, "freezer", "freezer") == "status-critical"


class TestDeviceChips:
    def test_ok_chip(self, tmp_path):
        now = datetime.now(UTC).isoformat()
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "atmoweb_101.temperature_1": _make_measurement(23.5, measured_at=now),
                        "atmoweb_101.humidity": _make_measurement(
                            60.0, unit="percent", measured_at=now
                        ),
                    }
                )
            ],
        )
        chips = _device_chips(store, "atmoweb_101", "atmoweb")
        assert ("OK", "chip-ok") in chips

    def test_battery_low_chip(self, tmp_path):
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"weatherhub_0101f89974e0.temperature_2": _make_measurement(4.5)},
                    states={"weatherhub_0101f89974e0": {"battery_low": True}},
                )
            ],
        )
        chips = _device_chips(store, "weatherhub_0101f89974e0", "weatherhub_id01")
        assert ("⚠ Battery low", "chip-warn") in chips

    def test_invalid_overflow_chip(self, tmp_path):
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_0101f89974e0.temperature_2": _make_measurement(
                            None, validity="invalid", validity_reason="overflow"
                        )
                    },
                )
            ],
        )
        chips = _device_chips(store, "weatherhub_0101f89974e0", "weatherhub_id01")
        assert ("⛔ Sensor overflow", "chip-critical") in chips

    def test_door_open_chip(self, tmp_path):
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"atmoweb_101.temperature_1": _make_measurement(23.5)},
                    states={"atmoweb_101": {"door_open": True}},
                )
            ],
        )
        chips = _device_chips(store, "atmoweb_101", "atmoweb")
        assert ("Door open", "chip-info") in chips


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

    store = _store_batches(
        tmp_path,
        [
            _make_batch(
                {
                    "atmoweb_101.temperature_1": _make_measurement(30.0),
                },
            )
        ],
    )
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

    store = _store_batches(
        tmp_path,
        [
            _make_batch(
                {"atmoweb_101.humidity": _make_measurement(30.0, unit="percent")},
            )
        ],
    )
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
    store = _store_batches(
        tmp_path,
        [
            _make_batch(
                {
                    "atmoweb_101.humidity": _make_measurement(
                        30.0, unit="percent", measured_at=old_time
                    )
                },
                created_at=old_time,
            )
        ],
    )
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
    store = _store_batches(
        tmp_path,
        [
            _make_batch(
                {
                    "weatherhub_0101f89974e0.temperature_2": _make_measurement(
                        4.5, measured_at=old_time
                    )
                },
                created_at=old_time,
                states={"weatherhub_0101f89974e0": {"battery_low": True}},
            )
        ],
    )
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
    def _batch(self, since, open_, batch_id="b1", sequence=1):
        return _make_batch(
            {},
            created_at=datetime.now(UTC).isoformat(),
            batch_id=batch_id,
            sequence=sequence,
            states={"weatherhub_abc": {"contact_open": open_, "contact_since": since}},
        )

    def test_empty(self, tmp_path):
        store = _store_batches(tmp_path, [])
        assert _contact_timeline(store, "weatherhub_abc") == []

    def test_single_event(self, tmp_path):
        now = int(datetime.now(UTC).timestamp())
        store = _store_batches(tmp_path, [self._batch(now - 3600, True)])
        timeline = _contact_timeline(store, "weatherhub_abc", hours=48)
        assert len(timeline) == 1
        assert timeline[0]["open"] is True

    def test_retries_deduplicated(self, tmp_path):
        now = int(datetime.now(UTC).timestamp())
        store = _store_batches(
            tmp_path,
            [
                self._batch(now - 3600, True, batch_id="b1", sequence=1),
                self._batch(now - 3600, True, batch_id="b2", sequence=2),
                self._batch(now - 3600, True, batch_id="b3", sequence=3),
            ],
        )
        timeline = _contact_timeline(store, "weatherhub_abc", hours=48)
        assert len(timeline) == 1

    def test_multiple_events_sorted(self, tmp_path):
        now = int(datetime.now(UTC).timestamp())
        store = _store_batches(
            tmp_path,
            [
                self._batch(now - 1800, False, batch_id="b1", sequence=1),
                self._batch(now - 3600, True, batch_id="b2", sequence=2),
            ],
        )
        timeline = _contact_timeline(store, "weatherhub_abc", hours=48)
        assert len(timeline) == 2
        assert timeline[0]["open"] is True
        assert timeline[1]["open"] is False

    def test_includes_state_before_cutoff(self, tmp_path):
        """Eine seit Tagen offene Tür zeigt im 24-h-Fenster eine Linie."""
        now = int(datetime.now(UTC).timestamp())
        store = _store_batches(
            tmp_path,
            [self._batch(now - 3 * 86400, True)],
        )
        timeline = _contact_timeline(store, "weatherhub_abc", hours=24)
        assert len(timeline) == 1
        assert timeline[0]["open"] is True


class TestHeartbeatEvents:
    def _batch(self, created_at, event_transmission, batch_id="b1", sequence=1):
        return _make_batch(
            {},
            created_at=created_at,
            batch_id=batch_id,
            sequence=sequence,
            states={"weatherhub_abc": {"event_transmission": event_transmission}},
        )

    def test_empty(self, tmp_path):
        store = _store_batches(tmp_path, [])
        assert _heartbeat_events(store, "weatherhub_abc") == []

    def test_only_events(self, tmp_path):
        store = _store_batches(tmp_path, [self._batch("2026-11-20T12:00:00+00:00", True)])
        assert _heartbeat_events(store, "weatherhub_abc") == []

    def test_heartbeats(self, tmp_path):
        store = _store_batches(
            tmp_path,
            [
                self._batch("2026-11-20T12:00:00+00:00", False, batch_id="b1", sequence=1),
                self._batch("2026-11-20T18:00:00+00:00", False, batch_id="b2", sequence=2),
            ],
        )
        heartbeats = _heartbeat_events(store, "weatherhub_abc")
        assert len(heartbeats) == 2
        assert heartbeats[0]["time"] == "2026-11-20T18:00:00+00:00"
        assert heartbeats[1]["time"] == "2026-11-20T12:00:00+00:00"

    def test_limit(self, tmp_path):
        store = _store_batches(
            tmp_path,
            [
                self._batch(
                    f"2026-11-20T{h:02d}:00:00+00:00",
                    False,
                    batch_id=f"b{h}",
                    sequence=h,
                )
                for h in range(10)
            ],
        )
        heartbeats = _heartbeat_events(store, "weatherhub_abc", limit=4)
        assert len(heartbeats) == 4


class TestTimeWindow:
    def test_preset_uses_hours(self):
        cutoff, until = _time_window(48)
        assert until is None
        assert cutoff.endswith("+00:00")

    def test_custom_range(self):
        cutoff, until = _time_window(48, start_date="2026-10-27", end_date="2026-10-28")
        assert cutoff == "2026-10-27T00:00:00"
        assert until == "2026-10-29T00:00:00"


class TestLimitStatus:
    def test_critical(self, tmp_path):
        measurements = {"a.temperature": _make_measurement(30.0)}
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        limits = {"a.temperature": {"critical_max": 28.0, "enabled": True}}
        assert _limit_status(store, "a", measurements, limits) == "status-critical"

    def test_warning(self, tmp_path):
        measurements = {"a.temperature": _make_measurement(27.0)}
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        limits = {"a.temperature": {"warning_max": 26.0, "critical_max": 28.0, "enabled": True}}
        assert _limit_status(store, "a", measurements, limits) == "status-warn"

    def test_none(self, tmp_path):
        measurements = {"a.temperature": _make_measurement(20.0)}
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        limits = {"a.temperature": {"critical_max": 28.0, "enabled": True}}
        assert _limit_status(store, "a", measurements, limits) == ""

    def test_rate_of_change(self, tmp_path):
        """Der Chip muss auch bei neueste-zuerst-Reihenfolge warnen."""
        now = datetime.now(UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"a.temperature": _make_measurement(20.0)},
                    created_at=(now - timedelta(minutes=30)).isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {"a.temperature": _make_measurement(25.0)},
                    created_at=now.isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )
        measurements = {"a.temperature": _make_measurement(25.0)}
        limits = {"a.temperature": {"rate_of_change_max_per_hour": 2.0, "enabled": True}}
        assert _limit_status(store, "a", measurements, limits) == "status-warn"


class TestRecentBatchesForDevice:
    def test_only_device(self, tmp_path):
        now = datetime.now(UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"a.temperature": _make_measurement(20.0)},
                    created_at=now.isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {"b.temperature": _make_measurement(21.0)},
                    created_at=now.isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )
        batches = _recent_batches_for_device(store, "a")
        assert len(batches) == 1
        assert "a.temperature" in batches[0]["measurements"]

    def test_bounded(self, tmp_path):
        now = datetime.now(UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {"a.temperature": _make_measurement(20.0)},
                    created_at=now.isoformat(),
                    batch_id=f"b{i}",
                    sequence=i,
                )
                for i in range(5)
            ],
        )
        assert len(_recent_batches_for_device(store, "a", limit=3)) == 3


def test_series_ignores_rows_without_device_key(tmp_path):
    """Ohne device_key findet _series nichts — der Backfill ist Pflicht."""
    now = datetime.now(UTC)
    store = BatchStore(tmp_path / "otter.db")
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "b1",
                "logger-001",
                1,
                json.dumps({"measurements": {"a.temperature": _make_measurement(20.0)}}),
                now.isoformat(),
            ),
        )
    assert _series(store, "a.temperature", hours=48) == []

    def test_respects_time_window(self, tmp_path):
        """Ereignisse außerhalb des Zeitraums werden nicht geladen."""
        now = datetime.now(UTC)
        old = (now - timedelta(days=30)).isoformat()
        store = _store_batches(
            tmp_path,
            [
                self._batch(1000, True, batch_id="b1", sequence=1),
                _make_batch(
                    {},
                    created_at=old,
                    batch_id="b2",
                    sequence=2,
                    states={"weatherhub_abc": {"contact_open": False, "contact_since": 2000}},
                ),
            ],
        )
        timeline = _contact_timeline(store, "weatherhub_abc", hours=48)
        assert len(timeline) == 1
        assert timeline[0]["open"] is True


class TestContactOpeningsPerDay:
    def _batch(self, since, open_, created_at, batch_id, sequence):
        return _make_batch(
            {},
            created_at=created_at,
            batch_id=batch_id,
            sequence=sequence,
            states={"weatherhub_abc": {"contact_open": open_, "contact_since": since}},
        )

    def test_counts_openings_per_day(self, tmp_path):
        day1 = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
        day2 = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
        store = _store_batches(
            tmp_path,
            [
                self._batch(int(day1.timestamp()), True, day1.isoformat(), "b1", 1),
                self._batch(int(day1.timestamp()) + 3600, True, day1.isoformat(), "b2", 2),
                self._batch(int(day2.timestamp()), True, day2.isoformat(), "b3", 3),
            ],
        )
        result = _contact_openings_per_day(store, "weatherhub_abc", hours=48 * 365)
        assert len(result) == 2
        assert result[0]["day"] == "2026-12-10"
        assert result[0]["openings"] == 2
        assert result[1]["day"] == "2026-12-11"
        assert result[1]["openings"] == 1

    def test_ignores_closed_events(self, tmp_path):
        now = datetime.now(UTC)
        store = _store_batches(
            tmp_path,
            [
                self._batch(int(now.timestamp()), False, now.isoformat(), "b1", 1),
            ],
        )
        assert _contact_openings_per_day(store, "weatherhub_abc", hours=48) == []
