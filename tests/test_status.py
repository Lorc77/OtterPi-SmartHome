"""Tests für die gemeinsame Status-/Violation-Logik."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from otterpi_store import BatchStore
from status import (
    _latest_batch_for_device,
    calculate_rate_of_change,
    check_contact_open_duration,
    check_device_limits,
    check_devices_stale,
    check_limits,
    check_stale_invalid,
    check_states,
)


class TestCalculateRateOfChange:
    def test_empty(self):
        assert calculate_rate_of_change([]) is None

    def test_single_value(self):
        assert calculate_rate_of_change([("2026-11-16T10:00:00+00:00", 20.0)]) is None

    def test_two_values(self):
        values = [
            ("2026-11-16T10:00:00+00:00", 20.0),
            ("2026-11-16T11:00:00+00:00", 22.0),
        ]
        assert calculate_rate_of_change(values) == 2.0

    def test_negative_rate(self):
        values = [
            ("2026-11-16T10:00:00+00:00", 22.0),
            ("2026-11-16T11:00:00+00:00", 20.0),
        ]
        assert calculate_rate_of_change(values) == -2.0

    def test_zero_hours(self):
        values = [
            ("2026-11-16T10:00:00+00:00", 20.0),
            ("2026-11-16T10:00:00+00:00", 22.0),
        ]
        assert calculate_rate_of_change(values) is None

    def test_multiple_values_uses_first_and_last(self):
        values = [
            ("2026-11-16T10:00:00+00:00", 20.0),
            ("2026-11-16T10:30:00+00:00", 21.0),
            ("2026-11-16T11:00:00+00:00", 22.0),
        ]
        assert calculate_rate_of_change(values) == 2.0

    def test_unordered_input(self):
        """Absteigend sortierte Eingabe muss dasselbe Ergebnis liefern."""
        values = [
            ("2026-11-16T11:00:00+00:00", 22.0),
            ("2026-11-16T10:00:00+00:00", 20.0),
        ]
        assert calculate_rate_of_change(values) == 2.0


def _measurement(value, unit="celsius", validity="valid", validity_reason=None):
    result = {
        "value": value,
        "unit": unit,
        "validity": validity,
    }
    if validity_reason is not None:
        result["validity_reason"] = validity_reason
    return result


class TestCheckLimits:
    def test_empty_limits(self):
        assert check_limits({}, {}) == []

    def test_disabled_limit(self):
        measurements = {"sensor.temperature": _measurement(30.0)}
        limits = {"sensor.temperature": {"critical_max": 28.0, "enabled": False}}
        assert check_limits(measurements, limits) == []

    def test_missing_measurement(self):
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        assert check_limits({}, limits) == []

    def test_value_none(self):
        measurements = {"sensor.temperature": _measurement(None, validity="unavailable")}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        assert check_limits(measurements, limits) == []

    def test_invalid_skipped(self):
        measurements = {"sensor.temperature": _measurement(None, validity="invalid")}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        assert check_limits(measurements, limits) == []

    def test_stale_skipped_by_default(self):
        measurements = {"sensor.temperature": _measurement(30.0, validity="stale")}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        assert check_limits(measurements, limits) == []

    def test_stale_checked_when_skip_stale_false(self):
        measurements = {"sensor.temperature": _measurement(30.0, validity="stale")}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        violations = check_limits(measurements, limits, skip_stale=False)
        assert len(violations) == 1
        assert violations[0].rule == "critical_max"

    def test_critical_max(self):
        measurements = {"sensor.temperature": _measurement(30.0)}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        violations = check_limits(measurements, limits)
        assert len(violations) == 1
        assert violations[0].rule == "critical_max"
        assert violations[0].severity == "critical"
        assert violations[0].value == 30.0
        assert violations[0].threshold == 28.0
        assert violations[0].unit == "celsius"

    def test_critical_min(self):
        measurements = {"sensor.temperature": _measurement(15.0)}
        limits = {"sensor.temperature": {"critical_min": 18.0}}
        violations = check_limits(measurements, limits)
        assert len(violations) == 1
        assert violations[0].rule == "critical_min"
        assert violations[0].severity == "critical"

    def test_warning_max(self):
        measurements = {"sensor.temperature": _measurement(24.0)}
        limits = {"sensor.temperature": {"warning_max": 23.0}}
        violations = check_limits(measurements, limits)
        assert len(violations) == 1
        assert violations[0].rule == "warning_max"
        assert violations[0].severity == "warning"

    def test_warning_min(self):
        measurements = {"sensor.temperature": _measurement(19.0)}
        limits = {"sensor.temperature": {"warning_min": 20.0}}
        violations = check_limits(measurements, limits)
        assert len(violations) == 1
        assert violations[0].rule == "warning_min"
        assert violations[0].severity == "warning"

    def test_no_violation(self):
        measurements = {"sensor.temperature": _measurement(22.0)}
        limits = {"sensor.temperature": {"critical_max": 28.0, "warning_max": 23.0}}
        assert check_limits(measurements, limits) == []

    def test_rate_of_change(self):
        measurements = {"sensor.temperature": _measurement(22.0)}
        limits = {"sensor.temperature": {"rate_of_change_max_per_hour": 2.0}}
        rate_values = {"sensor.temperature": 3.0}
        violations = check_limits(measurements, limits, rate_values)
        assert len(violations) == 1
        assert violations[0].rule == "rate_of_change"
        assert violations[0].severity == "warning"
        assert violations[0].value == 3.0
        assert violations[0].threshold == 2.0

    def test_rate_of_change_no_violation(self):
        measurements = {"sensor.temperature": _measurement(22.0)}
        limits = {"sensor.temperature": {"rate_of_change_max_per_hour": 2.0}}
        rate_values = {"sensor.temperature": 1.0}
        assert check_limits(measurements, limits, rate_values) == []

    def test_rate_of_change_missing_rate(self):
        measurements = {"sensor.temperature": _measurement(22.0)}
        limits = {"sensor.temperature": {"rate_of_change_max_per_hour": 2.0}}
        assert check_limits(measurements, limits) == []

    def test_multiple_violations(self):
        measurements = {"sensor.temperature": _measurement(30.0)}
        limits = {"sensor.temperature": {"critical_max": 28.0, "warning_max": 23.0}}
        violations = check_limits(measurements, limits)
        assert len(violations) == 2
        rules = {v.rule for v in violations}
        assert rules == {"critical_max", "warning_max"}


class TestCheckDeviceLimits:
    def _measurement(self, value, validity="valid"):
        return {"value": value, "unit": "celsius", "validity": validity}

    def _batch(self, created_at, value):
        return {
            "created_at": created_at,
            "measurements": {"sensor.temperature": {"value": value}},
        }

    def test_no_limits(self):
        measurements = {"sensor.temperature": self._measurement(20.0)}
        assert check_device_limits(measurements, [], {}) == []

    def test_critical_max(self):
        measurements = {"sensor.temperature": self._measurement(30.0)}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        violations = check_device_limits(measurements, [], limits)
        assert len(violations) == 1
        assert violations[0].rule == "critical_max"
        assert violations[0].severity == "critical"

    def test_warning_min(self):
        measurements = {"sensor.temperature": self._measurement(19.0)}
        limits = {"sensor.temperature": {"warning_min": 20.0}}
        violations = check_device_limits(measurements, [], limits)
        assert len(violations) == 1
        assert violations[0].rule == "warning_min"
        assert violations[0].severity == "warning"

    def test_rate_of_change(self):
        now = datetime.now(UTC)
        batches = [
            self._batch((now - timedelta(hours=1)).isoformat(), 20.0),
            self._batch(now.isoformat(), 25.0),
        ]
        measurements = {"sensor.temperature": self._measurement(25.0)}
        limits = {"sensor.temperature": {"rate_of_change_max_per_hour": 2.0}}
        violations = check_device_limits(measurements, batches, limits)
        assert len(violations) == 1
        assert violations[0].rule == "rate_of_change"

    def test_rate_of_change_newest_first(self):
        """``_recent_batches_for_device`` liefert neueste zuerst."""
        now = datetime.now(UTC)
        batches = [
            self._batch(now.isoformat(), 25.0),
            self._batch((now - timedelta(hours=1)).isoformat(), 20.0),
        ]
        measurements = {"sensor.temperature": self._measurement(25.0)}
        limits = {"sensor.temperature": {"rate_of_change_max_per_hour": 2.0}}
        violations = check_device_limits(measurements, batches, limits)
        assert len(violations) == 1
        assert violations[0].rule == "rate_of_change"

    def test_skip_stale_true(self):
        measurements = {"sensor.temperature": self._measurement(30.0, validity="stale")}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        assert check_device_limits(measurements, [], limits, skip_stale=True) == []

    def test_skip_stale_false(self):
        measurements = {"sensor.temperature": self._measurement(30.0, validity="stale")}
        limits = {"sensor.temperature": {"critical_max": 28.0}}
        violations = check_device_limits(measurements, [], limits, skip_stale=False)
        assert len(violations) == 1
        assert violations[0].rule == "critical_max"

    def test_disabled_limit(self):
        measurements = {"sensor.temperature": self._measurement(30.0)}
        limits = {"sensor.temperature": {"critical_max": 28.0, "enabled": False}}
        assert check_device_limits(measurements, [], limits) == []


class TestCheckStaleInvalid:
    def test_empty(self):
        assert check_stale_invalid({}, {}) == []

    def test_disabled_limit(self):
        measurements = {"sensor.temperature": _measurement(30.0, validity="invalid")}
        limits = {"sensor.temperature": {"enabled": False}}
        assert check_stale_invalid(measurements, limits) == []

    def test_missing_measurement(self):
        limits = {"sensor.temperature": {}}
        assert check_stale_invalid({}, limits) == []

    def test_valid_measurement(self):
        measurements = {"sensor.temperature": _measurement(22.0)}
        limits = {"sensor.temperature": {}}
        assert check_stale_invalid(measurements, limits) == []

    def test_invalid(self):
        measurements = {
            "sensor.temperature": _measurement(None, validity="invalid", validity_reason="overflow")
        }
        limits = {"sensor.temperature": {}}
        violations = check_stale_invalid(measurements, limits)
        assert len(violations) == 1
        assert violations[0].device_key == "sensor"
        assert violations[0].rule == "invalid"
        assert violations[0].severity == "critical"
        assert violations[0].reason == "overflow"

    def test_stale(self):
        measurements = {"sensor.temperature": _measurement(22.0, validity="stale")}
        limits = {"sensor.temperature": {}}
        violations = check_stale_invalid(measurements, limits)
        assert len(violations) == 1
        assert violations[0].device_key == "sensor"
        assert violations[0].rule == "stale"
        assert violations[0].severity == "warning"

    def test_invalid_takes_precedence_over_stale(self):
        measurements = {
            "sensor.temperature_1": _measurement(None, validity="invalid"),
            "sensor.temperature_2": _measurement(22.0, validity="stale"),
        }
        limits = {"sensor.temperature_1": {}, "sensor.temperature_2": {}}
        violations = check_stale_invalid(measurements, limits)
        assert len(violations) == 1
        assert violations[0].rule == "invalid"

    def test_invalid_disabled(self):
        measurements = {"sensor.temperature": _measurement(None, validity="invalid")}
        limits = {"sensor.temperature": {}}
        device_config = {"sensor": {"invalid_enabled": False}}
        assert check_stale_invalid(measurements, limits, device_config) == []

    def test_stale_disabled(self):
        measurements = {"sensor.temperature": _measurement(22.0, validity="stale")}
        limits = {"sensor.temperature": {}}
        device_config = {"sensor": {"stale_enabled": False}}
        assert check_stale_invalid(measurements, limits, device_config) == []

    def test_one_violation_per_device(self):
        measurements = {
            "sensor.temperature_1": _measurement(22.0, validity="stale"),
            "sensor.temperature_2": _measurement(23.0, validity="stale"),
        }
        limits = {"sensor.temperature_1": {}, "sensor.temperature_2": {}}
        violations = check_stale_invalid(measurements, limits)
        assert len(violations) == 1
        assert violations[0].device_key == "sensor"

    def test_multiple_devices(self):
        measurements = {
            "sensor_a.temperature": _measurement(22.0, validity="stale"),
            "sensor_b.temperature": _measurement(None, validity="invalid"),
        }
        limits = {"sensor_a.temperature": {}, "sensor_b.temperature": {}}
        violations = check_stale_invalid(measurements, limits)
        assert len(violations) == 2
        rules = {v.rule for v in violations}
        assert rules == {"stale", "invalid"}


class TestCheckStates:
    def test_empty(self):
        assert check_states({}, {}) == []

    def test_disabled_rule(self):
        batch_states = {"freezer": {"alarms": ["ac_power_failure"]}}
        rules = {"freezer.alarms": {"enabled": False}}
        assert check_states(batch_states, rules) == []

    def test_missing_state(self):
        rules = {"freezer.alarms": {"enabled": True}}
        assert check_states({}, rules) == []

    def test_alarms_empty(self):
        batch_states = {"freezer": {"alarms": []}}
        rules = {"freezer.alarms": {"enabled": True}}
        assert check_states(batch_states, rules) == []

    def test_alarms_one(self):
        batch_states = {"freezer": {"alarms": ["ac_power_failure"]}}
        rules = {"freezer.alarms": {"enabled": True}}
        violations = check_states(batch_states, rules)
        assert len(violations) == 1
        assert violations[0].key == "freezer.alarms"
        assert violations[0].rule == "alarm"
        assert violations[0].severity == "critical"
        assert violations[0].value == "ac_power_failure"

    def test_alarms_multiple(self):
        batch_states = {"freezer": {"alarms": ["ac_power_failure", "control_probe_fault"]}}
        rules = {"freezer.alarms": {"enabled": True}}
        violations = check_states(batch_states, rules)
        assert len(violations) == 2
        values = {v.value for v in violations}
        assert values == {"ac_power_failure", "control_probe_fault"}

    def test_battery_low_true(self):
        batch_states = {"weatherhub_015f9410f3eb": {"battery_low": True}}
        rules = {"weatherhub_015f9410f3eb.battery_low": {"enabled": True}}
        violations = check_states(batch_states, rules)
        assert len(violations) == 1
        assert violations[0].rule == "battery_low"
        assert violations[0].severity == "warning"

    def test_battery_low_false(self):
        batch_states = {"weatherhub_015f9410f3eb": {"battery_low": False}}
        rules = {"weatherhub_015f9410f3eb.battery_low": {"enabled": True}}
        assert check_states(batch_states, rules) == []

    def test_door_open_true(self):
        batch_states = {"atmoweb_101": {"door_open": True}}
        rules = {"atmoweb_101.door_open": {"enabled": True}}
        violations = check_states(batch_states, rules)
        assert len(violations) == 1
        assert violations[0].rule == "door_open"
        assert violations[0].severity == "warning"

    def test_door_open_false(self):
        batch_states = {"atmoweb_101": {"door_open": False}}
        rules = {"atmoweb_101.door_open": {"enabled": True}}
        assert check_states(batch_states, rules) == []

    def test_contact_open_true(self):
        batch_states = {"weatherhub_010203040506": {"contact_open": True}}
        rules = {"weatherhub_010203040506.contact_open": {"enabled": True}}
        # contact_open wird nicht mehr als Warning gemeldet;
        # die Eskalation läuft über die ID10-Alarmanlage (armed + Dauer).
        assert check_states(batch_states, rules) == []

    def test_contact_open_false(self):
        batch_states = {"weatherhub_010203040506": {"contact_open": False}}
        rules = {"weatherhub_010203040506.contact_open": {"enabled": True}}
        assert check_states(batch_states, rules) == []

    def test_info_states_ignored(self):
        batch_states = {
            "atmoweb_101": {
                "door_locked": True,
                "defrost": True,
                "flap": 50,
            }
        }
        rules = {
            "atmoweb_101.door_locked": {"enabled": True},
            "atmoweb_101.defrost": {"enabled": True},
            "atmoweb_101.flap": {"enabled": True},
        }
        assert check_states(batch_states, rules) == []


class TestCheckDevicesStale:
    def _batch(self, created_at: str, device_key: str = "weatherhub_abc") -> dict:
        return {
            "created_at": created_at,
            "measurements": {f"{device_key}.temperature": {"value": 20.0}},
            "states": {},
        }

    def _device(self, key: str = "weatherhub_abc", device_type: str = "weatherhub_id01") -> dict:
        return {"key": key, "type": device_type}

    def _store(self, tmp_path, *batches):
        store = BatchStore(tmp_path / "otter.db")
        with sqlite3.connect(store.path) as conn:
            for index, batch in enumerate(batches):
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
                        f"b{index}",
                        "logger-001",
                        index,
                        json.dumps(batch),
                        batch.get("created_at", ""),
                        device_key,
                    ),
                )
        return store

    def test_fresh_batch_no_violation(self, tmp_path):
        now = datetime.now(UTC).isoformat()
        store = self._store(tmp_path, self._batch(now))
        violations = check_devices_stale(store, [self._device()], {}, 1800, 43200)
        assert violations == []

    def test_stale_batch_warning(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        violations = check_devices_stale(store, [self._device()], {}, 1800, 43200)
        assert len(violations) == 1
        assert violations[0].rule == "stale"
        assert violations[0].severity == "warning"

    def test_offline_batch_critical(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=13)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        violations = check_devices_stale(store, [self._device()], {}, 1800, 43200)
        assert len(violations) == 1
        assert violations[0].severity == "critical"

    def test_stale_disabled(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        device_config = {"weatherhub_abc": {"stale_enabled": False}}
        violations = check_devices_stale(store, [self._device()], device_config, 1800, 43200)
        assert violations == []

    def test_offline_not_suppressed_by_stale_disabled(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=13)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        device_config = {"weatherhub_abc": {"stale_enabled": False}}
        violations = check_devices_stale(store, [self._device()], device_config, 1800, 43200)
        assert len(violations) == 1
        assert violations[0].severity == "critical"

    def test_id10_uses_type_threshold(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        device = self._device(device_type="weatherhub_id10")
        violations = check_devices_stale(store, [device], {}, 1800, 43200)
        assert violations == []

    def test_id10_offline_after_24h(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        device = self._device(device_type="weatherhub_id10")
        violations = check_devices_stale(store, [device], {}, 1800, 43200)
        assert len(violations) == 1
        assert violations[0].severity == "critical"

    def test_device_override(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        device_config = {"weatherhub_abc": {"stale_after_seconds": 7200}}
        violations = check_devices_stale(store, [self._device()], device_config, 1800, 43200)
        assert violations == []

    def test_id10_system_override(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        store = self._store(tmp_path, self._batch(old))
        device = self._device(device_type="weatherhub_id10")
        violations = check_devices_stale(store, [device], {}, 1800, 43200, id10_stale_after=1800)
        assert len(violations) == 1
        assert violations[0].severity == "warning"


class TestCheckContactOpenDuration:
    def test_contact_closed(self):
        batch_states = {"weatherhub_abc": {"contact_open": False}}
        assert check_contact_open_duration(batch_states, "weatherhub_abc", 300) is False

    def test_contact_open_no_since(self):
        batch_states = {"weatherhub_abc": {"contact_open": True}}
        assert check_contact_open_duration(batch_states, "weatherhub_abc", 300) is False

    def test_contact_open_within_threshold(self):
        since = int(datetime.now(UTC).timestamp()) - 100
        batch_states = {"weatherhub_abc": {"contact_open": True, "contact_since": since}}
        assert check_contact_open_duration(batch_states, "weatherhub_abc", 300) is False

    def test_contact_open_exceeds_threshold(self):
        since = int(datetime.now(UTC).timestamp()) - 600
        batch_states = {"weatherhub_abc": {"contact_open": True, "contact_since": since}}
        assert check_contact_open_duration(batch_states, "weatherhub_abc", 300) is True

    def test_unknown_device(self):
        assert check_contact_open_duration({}, "weatherhub_abc", 300) is False


class TestLatestBatchForDevice:
    def test_returns_newest(self, tmp_path):
        store = BatchStore(tmp_path / "otter.db")
        now = datetime.now(UTC)
        with sqlite3.connect(store.path) as conn:
            for index, value in enumerate([20.0, 21.0]):
                conn.execute(
                    "INSERT INTO batches "
                    "(batch_id, logger_id, sequence, payload, created_at, device_key) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        f"b{index}",
                        "logger-001",
                        index,
                        json.dumps({"measurements": {"a.temperature": {"value": value}}}),
                        (now + timedelta(minutes=index)).isoformat(),
                        "a",
                    ),
                )
        latest = _latest_batch_for_device(store, "a")
        assert latest["measurements"]["a.temperature"]["value"] == 21.0

    def test_empty(self, tmp_path):
        store = BatchStore(tmp_path / "otter.db")
        assert _latest_batch_for_device(store, "unknown") == {}
