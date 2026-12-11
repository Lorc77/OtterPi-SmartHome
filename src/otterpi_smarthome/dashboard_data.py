"""Daten-/Rechenfunktionen für das Dashboard."""

import glob
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from dashboard_constants import BERLIN
from otterpi_store import BatchStore
from sensor_schemas import MEASUREMENT_DISPLAY_NAMES, STALE_THRESHOLDS
from status import (
    _latest_batch_for_device,
    check_device_limits,
    check_devices_stale,
    check_sensor_stale,
)


def _average_series(
    store: BatchStore,
    sensor_keys: list[tuple[str, str, str]],
    hours: int = 48,
    interval_minutes: int = 7,
    start_date: str = "",
    end_date: str = "",
) -> list[dict]:
    """Mittelwert-Reihe über mehrere Sensoren, aggregiert in SQL.

    Erst pro Sensor und Bucket mitteln, dann über die Sensoren — sonst
    dominieren Sensoren mit kürzerem Sendetakt den Mittelwert.
    """
    if not sensor_keys:
        return []

    cutoff, until = _time_window(hours, start_date, end_date)
    bucket_seconds = interval_minutes * 60
    subqueries = []
    params: list = []

    for _, _, measurement_key in sensor_keys:
        device_key = measurement_key.split(".")[0]
        path = f'$."measurements"."{measurement_key}".value'
        where = "device_key = ? AND created_at >= ?"
        sub_params: list = [bucket_seconds, bucket_seconds, path, device_key, cutoff]
        if until is not None:
            where += " AND created_at < ?"
            sub_params.append(until)
        sub_params.append(path)
        subqueries.append(
            "SELECT CAST(strftime('%s', created_at) AS INTEGER) / ? * ? AS bucket, "
            "device_key, AVG(json_extract(payload, ?)) AS sensor_avg "
            f"FROM batches WHERE {where} "
            "AND json_extract(payload, ?) IS NOT NULL "
            "GROUP BY bucket, device_key"
        )
        params.extend(sub_params)

    query = (
        "SELECT bucket, AVG(sensor_avg) AS value FROM ("
        + " UNION ALL ".join(subqueries)
        + ") GROUP BY bucket ORDER BY bucket ASC"
    )

    with store.connection() as conn:
        rows = conn.execute(query, params).fetchall()

    series = []
    for bucket, value in rows:
        dt = datetime.fromtimestamp(bucket, tz=UTC).astimezone(BERLIN)
        label = dt.strftime("%d.%m.") if interval_minutes >= 1440 else dt.strftime("%H:%M")
        series.append(
            {
                "label": label,
                "date": dt.strftime("%Y-%m-%d"),
                "value": value,
            }
        )
    return series


def _calculate_stats(
    temp_series: list[dict[str, Any]],
    hum_series: list[dict[str, Any]],
) -> dict[str, float]:
    """Berechnet Statistiken (Min/Max/Ø) für die Detailseiten."""
    stats = {
        "temp_min": 0.0,
        "temp_max": 0.0,
        "temp_avg": 0.0,
        "hum_min": 0.0,
        "hum_max": 0.0,
        "hum_avg": 0.0,
    }

    if temp_series:
        temp_values = [point["value"] for point in temp_series if point["value"] is not None]
        if temp_values:
            stats["temp_min"] = min(temp_values)
            stats["temp_max"] = max(temp_values)
            stats["temp_avg"] = sum(temp_values) / len(temp_values)

    if hum_series:
        hum_values = [point["value"] for point in hum_series if point["value"] is not None]
        if hum_values:
            stats["hum_min"] = min(hum_values)
            stats["hum_max"] = max(hum_values)
            stats["hum_avg"] = sum(hum_values) / len(hum_values)

    return stats


def _room_climate(store: BatchStore, room: dict) -> dict:
    """Berechnet Raumtemperatur und -feuchte aus den WeatherHub-Sensoren."""
    temps = []
    hums = []

    for device in room["devices"]:
        if device.get("type") == "weatherhub_id01":
            key = device["key"]
            latest = _latest_batch_for_device(store, key)
            measurements = latest.get("measurements", {})
            temp = measurements.get(f"{key}.temperature_1", {})
            if temp.get("value") is not None:
                temps.append(temp["value"])

    for sensor_key in room.get("weatherhub_climate", []):
        latest = _latest_batch_for_device(store, sensor_key)
        measurements = latest.get("measurements", {})

        temp = measurements.get(f"{sensor_key}.temperature", {})
        if temp.get("value") is not None:
            temps.append(temp["value"])

        hum = measurements.get(f"{sensor_key}.humidity", {})
        if hum.get("value") is not None:
            hums.append(hum["value"])

    result = {"temp": None, "hum": None}

    if temps:
        result["temp"] = sum(temps) / len(temps)

    if hums:
        result["hum"] = sum(hums) / len(hums)

    return result


def _count_recent_batches(store: BatchStore, hours: int = 48) -> int:
    """Zählt die Batches der letzten ``hours`` Stunden (SQL COUNT)."""
    cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    with store.connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM batches WHERE created_at >= ?",
            (cutoff,),
        ).fetchone()
    return row[0] if row else 0


def _system_metrics() -> dict:
    """Liest CPU-Temperatur und Memory-Auslastung vom Host.

    Gibt None zurück, wenn die Werte nicht verfügbar sind
    (z. B. unter Windows bei Tests).
    """
    result = {"cpu_temp": None, "memory_used": None}

    # CPU-Temperatur (Raspberry Pi: thermal_zone0)
    for path in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        try:
            with open(path) as f:
                result["cpu_temp"] = int(f.read().strip()) / 1000.0
            break
        except (OSError, ValueError):
            continue

    # Memory
    try:
        meminfo = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, value = line.partition(":")
                meminfo[key.strip()] = int(value.strip().split()[0])
        total = meminfo.get("MemTotal")
        available = meminfo.get("MemAvailable")
        if total and available:
            result["memory_used"] = (total - available) / total * 100
    except (OSError, ValueError):
        pass

    return result


def _current_values(store: BatchStore) -> dict:
    """Ermittelt die aktuellen Werte aus dem letzten Batch."""
    current = {"last_batch": "–"}

    latest = store.latest()
    if latest is None:
        return current

    current["last_batch"] = (
        datetime.fromisoformat(latest.created_at).astimezone(BERLIN).strftime("%d.%m.%Y %H:%M Uhr")
    )

    return current


def _device_current(store: BatchStore, key: str, device_type: str = "") -> dict:
    """Ermittelt aktuelle Werte + Status für ein Gerät."""
    result = {
        "temp": 0.0,
        "hum": 0.0,
        "value": "–",
        "status": "lamp-off",
    }

    latest = _latest_batch_for_device(store, key)
    if not latest:
        return result
    measurements = latest.get("measurements", {})

    if device_type == "placeholder":
        return result

    if device_type == "weatherhub_id01":
        temp = measurements.get(f"{key}.temperature_2", {})
        if temp.get("value") is not None:
            result["temp"] = temp["value"]
            result["value"] = f"{temp['value']:.1f} °C"

        if result["temp"] != 0.0:
            result["status"] = "lamp-ok"

        return result

    if device_type == "weatherhub_id02":
        temp = measurements.get(f"{key}.temperature", {})
        if temp.get("value") is not None:
            result["temp"] = temp["value"]
            result["value"] = f"{temp['value']:.1f} °C"
        if result["temp"] != 0.0:
            result["status"] = "lamp-ok"
        return result

    if device_type in ("weatherhub_id0e", "weatherhub_id03", "weatherhub_id04"):
        temp = measurements.get(f"{key}.temperature", {})
        hum = measurements.get(f"{key}.humidity", {})

        if temp.get("value") is not None:
            result["temp"] = temp["value"]
            result["value"] = f"{temp['value']:.1f} °C"

        if hum.get("value") is not None:
            result["hum"] = hum["value"]

        if result["temp"] > 0 or result["hum"] > 0:
            result["status"] = "lamp-ok"

        return result

    if device_type == "weatherhub_id10":
        return result

    return result


def _device_status(store: BatchStore, key: str, device_type: str = "") -> str:
    """Ermittelt den erweiterten Status für die Gerätekachel."""
    if device_type == "placeholder":
        return "status-off"

    latest = _latest_batch_for_device(store, key)
    if not latest:
        return "status-off"
    measurements = latest.get("measurements", {})
    states = latest.get("states", {}).get(key, {})

    if states.get("alarms"):
        return "status-critical"

    limits = _device_limits(key)
    limit_status = _limit_status(store, key, measurements, limits)
    if limit_status == "status-critical":
        return "status-critical"

    system = _load_alarm_limits_cached().get("system", {})
    stale_after = system.get("stale_after_seconds", 1800)
    offline_after = system.get("offline_after_seconds", 43200)
    id10_stale_after = system.get("id10_stale_after_seconds")
    id10_offline_after = system.get("id10_offline_after_seconds")
    device_config = _load_alarm_limits_cached().get("device", {})
    device = {"key": key, "type": device_type}
    violations = check_devices_stale(
        store,
        [device],
        device_config,
        stale_after,
        offline_after,
        id10_stale_after,
        id10_offline_after,
    )
    for v in violations:
        if v.device_key == key:
            if v.severity == "critical":
                return "status-off"
            return "status-warn"

    if device_type == "weatherhub_id10":
        if not states:
            return "status-off"
        if states.get("battery_low"):
            return "status-warn"
        system = _load_alarm_limits_cached().get("system", {})
        id10_armed = system.get("id10_armed", False)
        id10_max_open = system.get("id10_max_open_seconds")
        if id10_armed and id10_max_open is not None and states.get("contact_open"):
            since = states.get("contact_since")
            if since is not None:
                duration = datetime.now(UTC).timestamp() - since
                if duration > id10_max_open:
                    return "status-critical"
        contact_rule = _load_alarm_limits_cached().get("states", {}).get(f"{key}.contact_open", {})
        if contact_rule.get("enabled") and states.get("contact_open"):
            return "status-warn"
        return "status-ok"

    if device_type in ("weatherhub_id01", "weatherhub_id02"):
        if device_type == "weatherhub_id01":
            measurement_key = f"{key}.temperature_2"
        else:
            measurement_key = f"{key}.temperature"

        temp = measurements.get(measurement_key, {})
        validity = temp.get("validity")

        if validity == "invalid":
            return "status-critical"
        if validity == "stale":
            return "status-warn"
        if validity == "valid":
            if states.get("battery_low"):
                return "status-warn"
            if limit_status == "status-warn":
                return "status-warn"
            return "status-ok"
        return "status-off"

    if device_type in ("weatherhub_id0e", "weatherhub_id03", "weatherhub_id04"):
        temp = measurements.get(f"{key}.temperature", {})
    else:
        temp = measurements.get(f"{key}.temperature_1", {})
    hum = measurements.get(f"{key}.humidity", {})
    validities = {temp.get("validity"), hum.get("validity")}

    if "invalid" in validities:
        return "status-critical"
    if validities <= {"valid", "stale"} and len(validities) == 1:
        if "stale" in validities:
            return "status-warn"
        if states.get("battery_low"):
            return "status-warn"
        if limit_status == "status-warn":
            return "status-warn"
        return "status-ok"
    if temp.get("value") is not None or hum.get("value") is not None:
        return "status-warn"
    return "status-off"


def _time_window(
    hours: int,
    start_date: str = "",
    end_date: str = "",
) -> tuple[str, str | None]:
    """Liefert ``(cutoff, until)`` für einen Zeitraum.

    Mit ``start_date``/``end_date`` wird der Bereich exakt begrenzt, sonst
    gilt ``now - hours`` ohne Obergrenze.
    """
    if start_date and end_date:
        cutoff = start_date + "T00:00:00"
        until = (datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)).strftime(
            "%Y-%m-%dT00:00:00"
        )
        return cutoff, until
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat(), None


def _interval_for_hours(hours: int) -> int:
    """Liefert das Aggregations-Intervall (Minuten) für einen Zeitraum."""
    if hours <= 48:
        return 7
    if hours <= 7 * 24:
        return 30
    if hours <= 14 * 24:
        return 60
    if hours <= 30 * 24:
        return 120
    if hours <= 90 * 24:
        return 360
    return 1440


def _series(
    store: BatchStore,
    key: str,
    hours: int = 48,
    interval_minutes: int = 7,
    start_date: str = "",
    end_date: str = "",
) -> list[dict]:
    """Extrahiert eine Messwert-Reihe, aggregiert in SQL.

    Der Bucket wird über ``created_at`` in Epoch-Sekunden gebildet. Damit
    funktioniert jedes Intervall — auch 6 h und 1 Tag.
    """
    device_key = key.split(".")[0]
    path = f'$."measurements"."{key}".value'
    cutoff, until = _time_window(hours, start_date, end_date)
    bucket_seconds = interval_minutes * 60

    where = "device_key = ? AND created_at >= ?"
    params: list = [bucket_seconds, bucket_seconds, path, device_key, cutoff]
    if until is not None:
        where += " AND created_at < ?"
        params.append(until)
    params.append(path)

    with store.connection() as conn:
        rows = conn.execute(
            "SELECT CAST(strftime('%s', created_at) AS INTEGER) / ? * ? AS bucket, "
            "AVG(json_extract(payload, ?)) AS value "
            f"FROM batches WHERE {where} "
            "AND json_extract(payload, ?) IS NOT NULL "
            "GROUP BY bucket "
            "ORDER BY bucket ASC",
            params,
        ).fetchall()

    series = []
    for bucket, value in rows:
        dt = datetime.fromtimestamp(bucket, tz=UTC).astimezone(BERLIN)
        label = dt.strftime("%d.%m.") if interval_minutes >= 1440 else dt.strftime("%H:%M")
        series.append(
            {
                "label": label,
                "date": dt.strftime("%Y-%m-%d"),
                "value": value,
            }
        )
    return series


def _latest_device(store: BatchStore, device_key: str) -> dict:
    latest = _latest_batch_for_device(store, device_key)
    return latest.get("device", {}).get(device_key, {})


_alarm_limits_cache = {"mtime": None, "data": None}


def _load_alarm_limits_cached() -> dict:
    """Lädt alarm_limits.json mit mtime-Cache."""
    config_dir = os.environ.get(
        "SMARTHOME_CONFIG_DIR",
        "/var/lib/otterpi-smarthome/config",
    )
    path = Path(config_dir) / "alarm_limits.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _alarm_limits_cache["mtime"] == mtime and _alarm_limits_cache["data"] is not None:
        return _alarm_limits_cache["data"]
    try:
        from config_store import load_alarm_limits

        data = load_alarm_limits()
    except Exception:
        return {}
    _alarm_limits_cache["mtime"] = mtime
    _alarm_limits_cache["data"] = data
    return data


def _device_limits(device_key: str) -> dict:
    """Liest die Limits für ein Gerät aus alarm_limits.json.

    Gibt ein Dict ``{full_key: limits}`` zurück (z.B.
    ``{"atmoweb_101.temperature_1": {"warning_min": 22, ...}}``).
    Leeres Dict, wenn keine Limits gesetzt sind.
    """
    data = _load_alarm_limits_cached()
    sensors = data.get("sensors", {})
    result = {}
    for key, limits in sensors.items():
        if key.startswith(device_key + "."):
            result[key] = limits
    return result


def _recent_batches_for_device(
    store: BatchStore,
    key: str,
    hours: int = 1,
    limit: int = 100,
) -> list[dict]:
    """Lädt die letzten Batches eines Geräts (begrenzt)."""
    cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    with store.connection() as conn:
        rows = conn.execute(
            "SELECT payload FROM batches WHERE device_key = ? AND created_at >= ? "
            "ORDER BY rowid DESC LIMIT ?",
            (key, cutoff, limit),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def _limit_status(store: BatchStore, key: str, measurements: dict, limits: dict) -> str:
    """Prüft Limit-Verletzungen.

    Gibt ``"status-critical"``, ``"status-warn"`` oder ``""`` zurück.
    """
    batches = _recent_batches_for_device(store, key)
    violations = check_device_limits(measurements, batches, limits, skip_stale=False)
    if any(v.severity == "critical" for v in violations):
        return "status-critical"
    if any(v.severity == "warning" for v in violations):
        return "status-warn"
    return ""


def _primary_measurement(measurements: dict, key: str, device_type: str) -> dict:
    if device_type in (
        "weatherhub_id0e",
        "weatherhub_id02",
        "weatherhub_id03",
        "weatherhub_id04",
    ):
        return measurements.get(f"{key}.temperature", {})
    if device_type == "weatherhub_id01":
        return measurements.get(f"{key}.temperature_2", {})
    if device_type == "weatherhub_id10":
        return {}
    return measurements.get(f"{key}.temperature_1", {})


def _invalid_reason(measurements: dict, key: str, device_type: str) -> str | None:
    return _primary_measurement(measurements, key, device_type).get("validity_reason")


def _contact_events(states: dict) -> list[dict]:
    """Extrahiert die Kontakt-Ereignisse aus den States."""
    events = []
    for suffix, label in (
        ("", "Current"),
        ("_previous", "Previous"),
        ("_previous_1", "Previous 1"),
        ("_previous_2", "Previous 2"),
    ):
        open_key = f"contact{suffix}_open"
        since_key = f"contact{suffix}_since"
        if open_key in states:
            events.append(
                {
                    "label": label,
                    "open": states[open_key],
                    "since": states.get(since_key),
                }
            )
    events.sort(key=lambda e: e["since"] or 0, reverse=True)
    return events


def _contact_timeline(
    store: BatchStore,
    device_key: str,
    hours: int = 48,
    start_date: str = "",
    end_date: str = "",
    limit: int = 2000,
) -> list[dict]:
    """Baut eine Step-Chart-Timeline aus den Batches.

    Liefert eine Liste von ``{"time": iso, "open": bool}``, sortiert nach
    Zeit, dedupliziert nach ``contact_since``.

    Gefiltert wird auf ``contact_since`` (die Messzeit), nicht auf
    ``created_at`` — sonst dehnt sich die X-Achse über den Zeitraum hinaus.
    Zusätzlich wird der Zustand am Anfang des Zeitraums geladen (das letzte
    Ereignis vor dem Cutoff), damit der Chart auch bei geschlossener Tür
    eine Linie zeigt.
    """
    path_open = f"$.states.{device_key}.contact_open"
    path_since = f"$.states.{device_key}.contact_since"
    cutoff, until = _time_window(hours, start_date, end_date)
    cutoff_ts = int(datetime.fromisoformat(cutoff).timestamp())
    until_ts = int(datetime.fromisoformat(until).timestamp()) if until else None

    points: dict[int, bool] = {}

    with store.connection() as conn:
        # 1) Zustand am Anfang: letztes Ereignis vor dem Cutoff
        row = conn.execute(
            "SELECT json_extract(payload, ?) AS open_, "
            "json_extract(payload, ?) AS since_ "
            "FROM batches "
            "WHERE device_key = ? "
            "AND json_extract(payload, ?) < ? "
            "AND json_extract(payload, ?) IS NOT NULL "
            "AND json_extract(payload, ?) IS NOT NULL "
            "ORDER BY json_extract(payload, ?) DESC LIMIT 1",
            (
                path_open,
                path_since,
                device_key,
                path_since,
                cutoff_ts,
                path_open,
                path_since,
                path_since,
            ),
        ).fetchone()
        if row is not None:
            points[cutoff_ts] = bool(row[0])

        # 2) Ereignisse im Zeitraum
        where = "device_key = ? AND json_extract(payload, ?) >= ?"
        params: list = [path_open, path_since, device_key, path_since, cutoff_ts]
        if until_ts is not None:
            where += " AND json_extract(payload, ?) < ?"
            params.extend([path_since, until_ts])
        params.extend([path_open, path_since, limit])

        rows = conn.execute(
            "SELECT json_extract(payload, ?) AS open_, "
            "json_extract(payload, ?) AS since_ "
            "FROM batches "
            f"WHERE {where} "
            "AND json_extract(payload, ?) IS NOT NULL "
            "AND json_extract(payload, ?) IS NOT NULL "
            "ORDER BY rowid DESC LIMIT ?",
            params,
        ).fetchall()
        for open_, since in rows:
            points[since] = bool(open_)

    return [
        {
            "time": datetime.fromtimestamp(ts, tz=UTC).isoformat(),
            "label": datetime.fromtimestamp(ts, tz=UTC).astimezone(BERLIN).strftime("%d.%m. %H:%M"),
            "open": open_,
        }
        for ts, open_ in sorted(points.items())
    ]


def _heartbeat_events(store: BatchStore, device_key: str, limit: int = 4) -> list[dict]:
    """Liefert die letzten N Heartbeats für ein Gerät.

    Liefert eine Liste von ``{"time": iso}``, sortiert nach Zeit
    (neueste zuerst).
    """
    path = f"$.states.{device_key}.event_transmission"
    with store.connection() as conn:
        rows = conn.execute(
            "SELECT created_at FROM batches "
            "WHERE device_key = ? AND json_extract(payload, ?) = 0 "
            "ORDER BY rowid DESC LIMIT ?",
            (device_key, path, limit),
        ).fetchall()
    return [{"time": row[0]} for row in rows]


def _device_chips(
    store: BatchStore, key: str, device_type: str = "atmoweb"
) -> list[tuple[str, str]]:
    """Liefert die Chips (Text, CSS-Klasse) für ein Gerät."""
    if device_type == "placeholder":
        return []

    latest = _latest_batch_for_device(store, key)
    if not latest:
        return []
    measurements = latest.get("measurements", {})
    states = latest.get("states", {}).get(key, {})
    operation = latest.get("operation", {}).get(key, {})
    chips: list[tuple[str, str]] = []

    # 1) Limit-Chips: pro Measurement nur der höchste (crit > warning)
    limits = _device_limits(key)
    violations = check_device_limits(
        measurements, _recent_batches_for_device(store, key), limits, skip_stale=False
    )
    violations_by_key = {}
    for v in violations:
        violations_by_key.setdefault(v.key, []).append(v)

    limit_critical_added = False
    for limit_key in limits:
        key_violations = violations_by_key.get(limit_key, [])
        if not key_violations:
            continue
        measurement_name = limit_key.split(".", 1)[1]
        display_name = MEASUREMENT_DISPLAY_NAMES.get(measurement_name, measurement_name)
        minmax = [v for v in key_violations if v.rule != "rate_of_change"]
        if minmax:
            v = minmax[0]
            direction = "below" if v.rule.endswith("_min") else "above"
            if v.severity == "critical":
                chips.append((f"⛔ {display_name} {direction} limit", "chip-critical"))
                limit_critical_added = True
            else:
                chips.append((f"⚠ {display_name} {direction} limit", "chip-warn"))
        for v in key_violations:
            if v.rule == "rate_of_change":
                chips.append((f"⚠ {display_name} rate of change above limit", "chip-warn"))

    # 2) Alarm-Chips
    alarms = states.get("alarms") or []
    for alarm in alarms:
        chips.append((f"🚨 Alarm: {alarm}", "chip-critical"))

    # 3) Status-Chips (invalid, OK, Offline)
    status = _device_status(store, key, device_type)
    if (
        status == "status-critical"
        and not alarms
        and not limit_critical_added
        and device_type != "weatherhub_id10"
    ):
        reason = _invalid_reason(measurements, key, device_type)
        if reason == "overflow":
            chips.append(("⛔ Sensor overflow", "chip-critical"))
        elif reason == "sensor_error":
            chips.append(("⛔ Sensor error", "chip-critical"))
        else:
            chips.append(("⛔ Invalid", "chip-critical"))
    elif status == "status-ok":
        chips.append(("OK", "chip-ok"))
    elif status == "status-off":
        chips.append(("Offline", "chip-off"))

    # 4) Immer sichtbare Warnungen (stale, battery low)
    if states.get("battery_low"):
        chips.append(("⚠ Battery low", "chip-warn"))
    system = _load_alarm_limits_cached().get("system", {})
    stale_after = system.get("stale_after_seconds", 1800)
    offline_after = system.get("offline_after_seconds", 43200)
    type_thresholds = STALE_THRESHOLDS.get(device_type, {})
    stale_after = type_thresholds.get("stale_after_seconds", stale_after)
    offline_after = type_thresholds.get("offline_after_seconds", offline_after)
    sensor_state = check_sensor_stale(store, key, stale_after, offline_after)
    if sensor_state == "stale":
        latest = _latest_batch_for_device(store, key)
        created_at = latest.get("created_at")
        if created_at:
            age = (datetime.now(UTC) - datetime.fromisoformat(created_at)).total_seconds()
            minutes = int(age // 60)
            chips.append((f"⚠ No data for {minutes} min", "chip-warn"))

    # 5) State-Chips
    if states.get("water_contact"):
        chips.append(("Water contact", "chip-warn"))
    if device_type == "weatherhub_id10" and states.get("contact_open"):
        system = _load_alarm_limits_cached().get("system", {})
        id10_armed = system.get("id10_armed", False)
        id10_max_open = system.get("id10_max_open_seconds")
        if id10_armed and id10_max_open is not None:
            since = states.get("contact_since")
            if since is not None:
                duration = datetime.now(UTC).timestamp() - since
                if duration > id10_max_open:
                    chips.append(("🚨 Alert: contact open too long", "chip-critical"))

    if device_type == "weatherhub_id10" and "contact_open" in states:
        contact_rule = _load_alarm_limits_cached().get("states", {}).get(f"{key}.contact_open", {})
        if states["contact_open"]:
            since = states.get("contact_since")
            if since:
                minutes = int((datetime.now(UTC).timestamp() - since) / 60)
                label = f"Contact open (since {minutes} min)"
            else:
                label = "Contact open"
            if contact_rule.get("enabled"):
                chips.append((f"⚠ {label}", "chip-warn"))
            else:
                chips.append((label, "chip-info"))
        else:
            chips.append(("Contact closed", "chip-info"))

    if states.get("door_open"):
        chips.append(("Door open", "chip-info"))
    if states.get("door_locked"):
        chips.append(("Door locked", "chip-info"))
    if states.get("defrost"):
        chips.append(("Defrost", "chip-info"))
    if "flap" in states:
        chips.append((f"Flap {states['flap']:.0f}%", "chip-info"))
    if "mode" in operation:
        chips.append((f"Mode: {operation['mode']}", "chip-info"))
    if "operation_mode" in states:
        mode = "local" if states["operation_mode"] == 0 else "remote"
        chips.append((f"Mode: {mode}", "chip-info"))

    return chips


def _contact_openings_per_day(
    store: BatchStore,
    device_key: str,
    hours: int = 48,
    start_date: str = "",
    end_date: str = "",
) -> list[dict]:
    """Zählt die Kontakt-Öffnungen pro Tag.

    Liefert ``[{"day": "YYYY-MM-DD", "openings": n}, ...]``, aufsteigend.
    Dedupliziert über ``contact_since`` — Retries zählen nicht doppelt.
    """
    path_open = f"$.states.{device_key}.contact_open"
    path_since = f"$.states.{device_key}.contact_since"
    cutoff, until = _time_window(hours, start_date, end_date)

    where = "device_key = ? AND created_at >= ?"
    params: list = [path_since, path_since, device_key, cutoff]
    if until is not None:
        where += " AND created_at < ?"
        params.append(until)
    params.extend([path_open, path_since])

    with store.connection() as conn:
        rows = conn.execute(
            "SELECT date(json_extract(payload, ?), 'unixepoch') AS day, "
            "COUNT(DISTINCT json_extract(payload, ?)) AS openings "
            "FROM batches "
            f"WHERE {where} "
            "AND json_extract(payload, ?) = 1 "
            "AND json_extract(payload, ?) IS NOT NULL "
            "GROUP BY day "
            "ORDER BY day ASC",
            params,
        ).fetchall()
    return [{"day": day, "openings": count} for day, count in rows]
