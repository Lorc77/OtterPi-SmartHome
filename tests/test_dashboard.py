"""Tests für das Dashboard."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from dashboard import (
    _device_measurement_keys,
    _render_climate_detail,
    _render_contact_chart,
    _render_device_detail,
    _render_overview,
    _render_room_detail,
)
from dashboard_config import get_rooms
from dashboard_data import _device_current, _device_status, _room_climate, _series
from otterpi_store import BatchStore


@pytest.fixture(autouse=True)
def _isolate_config(tmp_path, monkeypatch):
    """Legt eine Test-rooms.json an und setzt SMARTHOME_CONFIG_DIR."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    rooms = {
        "rooms": {
            "test_room": {
                "name": "Test Room",
                "icon": "🧪",
                "devices": [
                    {
                        "name": "Test ID01",
                        "key": "weatherhub_test01",
                        "type": "weatherhub_id01",
                    },
                    {
                        "name": "Test ID0E",
                        "key": "weatherhub_test0e",
                        "type": "weatherhub_id0e",
                    },
                    {
                        "name": "Test ID10",
                        "key": "weatherhub_test10",
                        "type": "weatherhub_id10",
                    },
                ],
                "weatherhub_climate": ["weatherhub_test03"],
            },
            "test_room_odd": {
                "name": "Test Room Odd",
                "icon": "🧪",
                "devices": [
                    {
                        "name": "Test ID01",
                        "key": "weatherhub_test01",
                        "type": "weatherhub_id01",
                    },
                ],
                "weatherhub_climate": [],
            },
            "test_room_even": {
                "name": "Test Room Even",
                "icon": "🧪",
                "devices": [
                    {
                        "name": "Test ID01",
                        "key": "weatherhub_test01",
                        "type": "weatherhub_id01",
                    },
                    {
                        "name": "Test ID0E",
                        "key": "weatherhub_test0e",
                        "type": "weatherhub_id0e",
                    },
                ],
                "weatherhub_climate": [],
            },
        }
    }
    (config_dir / "rooms.json").write_text(json.dumps(rooms), encoding="utf-8")
    monkeypatch.setenv("SMARTHOME_CONFIG_DIR", str(config_dir))
    return config_dir


# ---------------------------------------------------------------------------
# Fixtures & Helper
# ---------------------------------------------------------------------------


def _make_measurement(value, unit="celsius", validity="valid", measured_at=None):
    """Erzeugt ein Measurement-Dict wie es im Batch vorkommt."""
    return {
        "value": value,
        "unit": unit,
        "measured_at": measured_at or "2026-10-27T12:00:00+00:00",
        "validity": validity,
        "source": "weatherhub",
    }


def _make_batch(
    measurements=None,
    created_at=None,
    states=None,
    batch_id="test-batch",
    sequence=0,
):
    """Erzeugt einen Batch-Dict für Tests."""
    result = {
        "batch_id": batch_id,
        "logger_id": "smarthome",
        "sequence": sequence,
        "created_at": created_at or datetime.now(UTC).isoformat(),
        "measurements": measurements or {},
        "system": {
            "cpu": {"temperature_celsius": 45.0},
        },
        "memory": {
            "total_bytes": 1000,
            "used_bytes": 500,
        },
    }
    if states is not None:
        result["states"] = states
    return result


def _store_batches(tmp_path, batches):
    """Speichert Batches in einer SQLite-Datenbank."""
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
                (
                    "INSERT INTO batches "
                    "(batch_id, logger_id, sequence, payload, created_at, device_key) "
                    "VALUES (?, ?, ?, ?, ?, ?)"
                ),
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


@pytest.fixture
def sample_batches():
    """Erzeugt Beispiel-Batches mit generischen Dummy-Sensoren.

    Ein Batch pro Gerät — so wie in der Produktion: ein Gateway-Paket
    gehört zu genau einem Sensor.
    """
    return [
        _make_batch(
            {
                "weatherhub_test01.temperature_1": _make_measurement(21.8),
                "weatherhub_test01.temperature_2": _make_measurement(-21.5),
            },
            batch_id="b-id01",
            sequence=1,
        ),
        _make_batch(
            {
                "weatherhub_test03.temperature": _make_measurement(21.3),
                "weatherhub_test03.humidity": _make_measurement(48.0, unit="percent"),
            },
            batch_id="b-id03",
            sequence=2,
        ),
        _make_batch(
            {
                "weatherhub_test0e.temperature": _make_measurement(16.4),
                "weatherhub_test0e.humidity": _make_measurement(70.0, unit="percent"),
            },
            batch_id="b-id0e",
            sequence=3,
        ),
    ]


# ---------------------------------------------------------------------------
# _room_climate
# ---------------------------------------------------------------------------


class TestRoomClimate:
    """Testet die Raumklima-Berechnung."""

    def test_room_climate_with_id03(self, sample_batches, tmp_path):
        """ID03 liefert Raumtemperatur und -feuchte."""
        store = _store_batches(tmp_path, sample_batches)
        room = get_rooms()["test_room"]
        climate = _room_climate(store, room)

        assert climate["temp"] == pytest.approx(21.55, abs=0.01)
        assert climate["hum"] == pytest.approx(48.0, abs=0.01)

    def test_room_climate_with_id01(self, sample_batches, tmp_path):
        """ID01-Sensoren fließen in die Raumtemperatur ein."""
        store = _store_batches(tmp_path, sample_batches)
        room = get_rooms()["test_room_odd"]
        climate = _room_climate(store, room)

        assert climate["temp"] == pytest.approx(21.8, abs=0.01)
        assert climate["hum"] is None

    def test_room_climate_ignores_id0e(self, sample_batches, tmp_path):
        """ID0E (DryAger) darf nicht in die Raumtemperatur einfließen."""
        store = _store_batches(tmp_path, sample_batches)
        room = get_rooms()["test_room"]
        climate = _room_climate(store, room)

        assert climate["temp"] == pytest.approx(21.55, abs=0.01)

    def test_room_climate_empty_batches(self, tmp_path):
        """Ohne Batches gibt es kein Raumklima."""
        store = _store_batches(tmp_path, [])
        room = get_rooms()["test_room"]
        climate = _room_climate(store, room)

        assert climate["temp"] is None
        assert climate["hum"] is None

    def test_room_climate_missing_values(self, tmp_path):
        """Fehlende Messwerte werden ignoriert."""
        measurements = {
            "weatherhub_test01.temperature_1": _make_measurement(21.5),
            "weatherhub_test01.temperature_2": _make_measurement(4.5),
        }
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        room = get_rooms()["test_room_odd"]

        climate = _room_climate(store, room)

        assert climate["temp"] == pytest.approx(21.5, abs=0.01)


# ---------------------------------------------------------------------------
# _device_current
# ---------------------------------------------------------------------------


class TestDeviceCurrent:
    """Testet die aktuellen Gerätewerte."""

    def test_id01_shows_temperature_2(self, sample_batches, tmp_path):
        """ID01-Sensoren zeigen nur temperature_2 (Gerätetemperatur)."""
        store = _store_batches(tmp_path, sample_batches)
        result = _device_current(store, "weatherhub_test01", "weatherhub_id01")

        assert result["temp"] == -21.5
        assert result["value"] == "-21.5 °C"
        assert result["hum"] == 0.0

    def test_id0e_shows_temperature_and_humidity(self, sample_batches, tmp_path):
        """ID0E zeigt temperature + humidity."""
        store = _store_batches(tmp_path, sample_batches)
        result = _device_current(store, "weatherhub_test0e", "weatherhub_id0e")

        assert result["temp"] == 16.4
        assert result["hum"] == 70.0
        assert result["value"] == "16.4 °C"

    def test_id03_shows_temperature_and_humidity(self, sample_batches, tmp_path):
        """ID03 zeigt temperature + humidity (nicht temperature_1)."""
        store = _store_batches(tmp_path, sample_batches)
        result = _device_current(store, "weatherhub_test03", "weatherhub_id03")

        assert result["temp"] == 21.3
        assert result["hum"] == 48.0
        assert result["value"] == "21.3 °C"

    def test_placeholder_returns_empty(self, sample_batches, tmp_path):
        """Platzhalter liefert keine Werte."""
        store = _store_batches(tmp_path, sample_batches)
        result = _device_current(store, "dryager", "placeholder")

        assert result["temp"] == 0.0
        assert result["value"] == "–"

    def test_id04_shows_temperature_and_humidity(self, tmp_path):
        """ID04 zeigt temperature + humidity."""
        measurements = {
            "weatherhub_test04.temperature": _make_measurement(21.3),
            "weatherhub_test04.humidity": _make_measurement(48.0, unit="percent"),
        }
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        result = _device_current(store, "weatherhub_test04", "weatherhub_id04")

        assert result["temp"] == 21.3
        assert result["hum"] == 48.0
        assert result["value"] == "21.3 °C"

    def test_id10_returns_empty(self, tmp_path):
        """ID10 hat keine Measurements → leeres Result."""
        store = _store_batches(tmp_path, [_make_batch({})])
        result = _device_current(store, "weatherhub_test10", "weatherhub_id10")

        assert result["temp"] == 0.0
        assert result["value"] == "–"


# ---------------------------------------------------------------------------
# _device_status
# ---------------------------------------------------------------------------


class TestDeviceStatus:
    """Testet die Status-Berechnung."""

    def test_status_valid(self, sample_batches, tmp_path):
        """Gültige Werte → status-ok."""
        store = _store_batches(tmp_path, sample_batches)
        assert _device_status(store, "weatherhub_test01", "weatherhub_id01") == "status-ok"
        assert _device_status(store, "weatherhub_test0e", "weatherhub_id0e") == "status-ok"

    def test_status_id03(self, sample_batches, tmp_path):
        """ID03 mit gültigen Werten → status-ok."""
        store = _store_batches(tmp_path, sample_batches)
        assert _device_status(store, "weatherhub_test03", "weatherhub_id03") == "status-ok"

    def test_status_invalid(self, tmp_path):
        """Invalid → status-critical."""
        measurements = {
            "weatherhub_test01.temperature_2": _make_measurement(None, validity="invalid"),
        }
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        assert _device_status(store, "weatherhub_test01", "weatherhub_id01") == "status-critical"

    def test_status_stale(self, tmp_path):
        """Stale → status-warn."""
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        measurements = {
            "weatherhub_test01.temperature_2": _make_measurement(
                4.5, validity="stale", measured_at=old_time
            ),
        }
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        assert _device_status(store, "weatherhub_test01", "weatherhub_id01") == "status-warn"

    def test_status_no_batches(self, tmp_path):
        """Ohne Batches → status-off."""
        store = _store_batches(tmp_path, [])
        assert _device_status(store, "weatherhub_test01", "weatherhub_id01") == "status-off"

    def test_status_placeholder(self, sample_batches, tmp_path):
        """Platzhalter → status-off."""
        store = _store_batches(tmp_path, sample_batches)
        assert _device_status(store, "dryager", "placeholder") == "status-off"

    def test_status_id04(self, tmp_path):
        """ID04 mit gültigen Werten → status-ok."""
        measurements = {
            "weatherhub_test04.temperature": _make_measurement(21.3),
            "weatherhub_test04.humidity": _make_measurement(48.0, unit="percent"),
        }
        store = _store_batches(tmp_path, [_make_batch(measurements)])
        assert _device_status(store, "weatherhub_test04", "weatherhub_id04") == "status-ok"

    def test_status_id10_contact_open_with_alert_enabled(self, tmp_path, monkeypatch):
        """ID10 mit contact_open=True und Alert aktiviert → status-warn."""
        monkeypatch.setenv("SMARTHOME_CONFIG_DIR", str(tmp_path))
        (tmp_path / "alarm_limits.json").write_text(
            json.dumps(
                {
                    "sensors": {},
                    "states": {"weatherhub_test10.contact_open": {"enabled": True}},
                }
            ),
            encoding="utf-8",
        )
        from dashboard_data import _alarm_limits_cache

        _alarm_limits_cache["mtime"] = None
        _alarm_limits_cache["data"] = None

        store = _store_batches(
            tmp_path,
            [_make_batch({}, states={"weatherhub_test10": {"contact_open": True}})],
        )
        assert _device_status(store, "weatherhub_test10", "weatherhub_id10") == "status-warn"

    def test_status_id10_contact_open_without_alert(self, tmp_path):
        """ID10 mit contact_open=True und Alert nicht aktiviert → status-ok."""
        store = _store_batches(
            tmp_path,
            [_make_batch({}, states={"weatherhub_test10": {"contact_open": True}})],
        )
        assert _device_status(store, "weatherhub_test10", "weatherhub_id10") == "status-ok"

    def test_status_id10_contact_closed(self, tmp_path):
        """ID10 mit contact_open=False → status-ok."""
        store = _store_batches(
            tmp_path,
            [_make_batch({}, states={"weatherhub_test10": {"contact_open": False}})],
        )
        assert _device_status(store, "weatherhub_test10", "weatherhub_id10") == "status-ok"


# ---------------------------------------------------------------------------
# _series
# ---------------------------------------------------------------------------


class TestSeries:
    """Testet die Messwert-Reihen-Extraktion."""

    def test_series_extracts_values(self, tmp_path):
        """Serie extrahiert nur Werte mit measured_at."""
        now = datetime.now(UTC)
        measurements = {
            "weatherhub_test01.temperature_2": _make_measurement(4.5, measured_at=now.isoformat()),
        }
        store = _store_batches(tmp_path, [_make_batch(measurements, created_at=now.isoformat())])

        series = _series(store, "weatherhub_test01.temperature_2", hours=48)

        assert len(series) == 1
        assert series[0]["value"] == 4.5

    def test_series_skips_missing_values(self, tmp_path):
        """Serie überspringt Measurements ohne Wert."""
        now = datetime.now(UTC)
        measurements = {
            "weatherhub_test01.temperature_2": _make_measurement(None, validity="unavailable"),
        }
        store = _store_batches(tmp_path, [_make_batch(measurements, created_at=now.isoformat())])

        series = _series(store, "weatherhub_test01.temperature_2", hours=48)

        assert series == []

    def test_series_multiple_batches(self, tmp_path):
        """Serie aus mehreren Batches in chronologischer Reihenfolge."""
        now = datetime.now(UTC)
        earlier = now - timedelta(hours=1)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.5, measured_at=earlier.isoformat()
                        )
                    },
                    created_at=earlier.isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            5.0, measured_at=now.isoformat()
                        )
                    },
                    created_at=now.isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )

        series = _series(store, "weatherhub_test01.temperature_2", hours=48)

        assert len(series) == 2
        assert series[0]["value"] == 4.5
        assert series[1]["value"] == 5.0

    def test_series_converts_to_berlin_time(self, tmp_path):
        """Der Bucket wird in Berliner Zeit beschriftet."""
        created = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.5, measured_at=created.isoformat()
                        )
                    },
                    created_at=created.isoformat(),
                )
            ],
        )

        series = _series(
            store,
            "weatherhub_test01.temperature_2",
            hours=48 * 365,
            interval_minutes=60,
        )

        assert series[0]["label"] == "13:00"
        assert series[0]["date"] == "2026-10-27"

    def test_series_custom_range(self, tmp_path):
        """Custom-Zeitraum begrenzt exakt auf die gewählten Tage."""
        inside = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
        outside = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.5, measured_at=inside.isoformat()
                        )
                    },
                    created_at=inside.isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            9.9, measured_at=outside.isoformat()
                        )
                    },
                    created_at=outside.isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )

        series = _series(
            store,
            "weatherhub_test01.temperature_2",
            start_date="2026-10-27",
            end_date="2026-10-27",
            interval_minutes=60,
        )

        assert len(series) == 1
        assert series[0]["value"] == 4.5

    def test_series_aggregates_multiple_values_per_bucket(self, tmp_path):
        """Mehrere Werte im selben Bucket werden gemittelt."""
        now = datetime.now(UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.0, measured_at=now.isoformat()
                        )
                    },
                    created_at=now.isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            6.0, measured_at=now.isoformat()
                        )
                    },
                    created_at=now.isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )

        series = _series(store, "weatherhub_test01.temperature_2", hours=48, interval_minutes=7)

        assert len(series) == 1
        assert series[0]["value"] == 5.0

    def test_series_aggregates_per_hour(self, tmp_path):
        """Mehrere Werte in derselben Stunde werden gemittelt."""
        base = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.0, measured_at=(base + timedelta(minutes=10)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(minutes=10)).isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            6.0, measured_at=(base + timedelta(minutes=50)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(minutes=50)).isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )

        series = _series(store, "weatherhub_test01.temperature_2", hours=48, interval_minutes=60)

        assert len(series) == 1
        assert series[0]["value"] == 5.0

    def test_series_aggregates_per_six_hours(self, tmp_path):
        """6-h-Intervall gruppiert korrekt (der Bug aus 0.4.0)."""
        base = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.0, measured_at=(base + timedelta(hours=7)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(hours=7)).isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            6.0, measured_at=(base + timedelta(hours=10)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(hours=10)).isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )

        series = _series(store, "weatherhub_test01.temperature_2", hours=48, interval_minutes=360)

        assert len(series) == 1
        assert series[0]["value"] == 5.0

    def test_series_daily_label_is_date(self, tmp_path):
        """Bei Tages-Buckets ist das Label ein Datum, keine Uhrzeit."""
        created = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.5, measured_at=created.isoformat()
                        )
                    },
                    created_at=created.isoformat(),
                )
            ],
        )

        series = _series(
            store,
            "weatherhub_test01.temperature_2",
            hours=48 * 365,
            interval_minutes=1440,
        )

        assert series[0]["label"] == "27.10."

    def test_series_aggregates_per_day(self, tmp_path):
        """1-Tag-Intervall gruppiert korrekt (der Bug aus 0.4.0)."""
        base = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        store = _store_batches(
            tmp_path,
            [
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            4.0, measured_at=(base + timedelta(hours=10)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(hours=10)).isoformat(),
                    batch_id="b1",
                    sequence=1,
                ),
                _make_batch(
                    {
                        "weatherhub_test01.temperature_2": _make_measurement(
                            6.0, measured_at=(base + timedelta(hours=14)).isoformat()
                        )
                    },
                    created_at=(base + timedelta(hours=14)).isoformat(),
                    batch_id="b2",
                    sequence=2,
                ),
            ],
        )

        series = _series(store, "weatherhub_test01.temperature_2", hours=48, interval_minutes=1440)

        assert len(series) == 1
        assert series[0]["value"] == 5.0


# ---------------------------------------------------------------------------
# _render_overview
# ---------------------------------------------------------------------------


class TestRenderOverview:
    """Testet die Übersichtsseite."""

    def test_overview_contains_room_climate(self, sample_batches, tmp_path):
        """Übersicht enthält Raumklima in der Raum-Kopfzeile."""
        store = _store_batches(tmp_path, sample_batches)

        html = _render_overview(store)

        assert "🌡️ 21.6 °C" in html
        assert "💧 48 %" in html

    def test_overview_contains_english_texts(self, sample_batches, tmp_path):
        """Übersicht enthält englische Texte."""
        store = _store_batches(tmp_path, sample_batches)

        html = _render_overview(store)

        assert "Last measurement" in html


# ---------------------------------------------------------------------------
# _render_room_detail
# ---------------------------------------------------------------------------


class TestRenderRoomDetail:
    """Testet die Raum-Detailseite."""

    def test_room_detail_contains_climate(self, sample_batches, tmp_path):
        """Detailseite enthält Raumklima im Subtitle."""
        store = _store_batches(tmp_path, sample_batches)

        html = _render_room_detail(store, "test_room")

        assert "🌡️ Room temperature: 21.6 °C" in html
        assert "💧 Relative Humidity: 48.0 %" in html

    def test_room_detail_contains_english_back_button(self, sample_batches, tmp_path):
        """Detailseite enthält englischen Back-Button."""
        store = _store_batches(tmp_path, sample_batches)

        html = _render_room_detail(store, "test_room")

        assert "← Back to Overview" in html

    def test_room_detail_odd_number_cards_full_width(self, sample_batches, tmp_path):
        """Letzte Kachel bei ungerader Anzahl auf voller Breite."""
        store = _store_batches(tmp_path, sample_batches)

        html = _render_room_detail(store, "test_room_odd")

        assert "device-card device-card-full" in html

    def test_room_detail_even_number_cards_no_full_width(self, sample_batches, tmp_path):
        """Bei gerader Anzahl keine volle Breite."""
        store = _store_batches(tmp_path, sample_batches)

        html = _render_room_detail(store, "test_room_even")

        assert "device-card device-card-full" not in html


class TestRenderClimateDetail:
    """Smoke-Tests für die Raumklima-Detailseite."""

    def test_climate_detail_renders(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_climate_detail(store, "test_room")
        assert "Room Climate" in html
        assert "Average Temperature" in html

    def test_climate_detail_not_found(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_climate_detail(store, "unknown")
        assert "Not Found" in html

    def test_climate_detail_contains_temperature_color(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_climate_detail(store, "test_room")
        assert "temperatureColor" in html
        assert "segment:" in html

    def test_climate_detail_contains_point_border_color(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_climate_detail(store, "test_room")
        assert "pointBorderColor" in html

    def test_climate_detail_escapes_date_params(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_climate_detail(
            store,
            "test_room",
            start_date='"><script>alert(1)</script>',
        )
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;" in html


class TestRenderDeviceDetail:
    """Smoke-Tests für die Geräte-Detailseite."""

    def test_device_detail_renders(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_device_detail(store, "weatherhub_test01")
        assert "Statistics" in html
        assert "weatherhub_test01" in html

    def test_device_detail_not_found(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_device_detail(store, "unknown")
        assert "Not Found" in html


class TestRenderDeviceDetailID10:
    def test_id10_detail_no_temperature(self, tmp_path):
        batches = [
            _make_batch(
                {},
                states={
                    "weatherhub_test10": {
                        "contact_open": True,
                        "contact_since": 1000,
                        "event_transmission": False,
                    }
                },
            )
        ]
        store = _store_batches(tmp_path, batches)
        html = _render_device_detail(store, "weatherhub_test10")
        assert "🌡️ Temperature" not in html
        assert "device-chart" in html
        assert "History" in html
        assert "Last heartbeats" in html


def test_render_chips():
    from dashboard import _render_chips

    html = _render_chips([("OK", "chip-ok"), ("Door open", "chip-info")])
    assert 'class="chip chip-ok"' in html
    assert "OK" in html
    assert "Door open" in html


class TestRenderOverviewStatus:
    def test_overview_shows_status_lamp(self, sample_batches, tmp_path):
        store = _store_batches(tmp_path, sample_batches)
        html = _render_overview(store)
        assert 'class="lamp status-ok"' in html
        assert "Last packet" in html

    def test_overview_shows_offline_status(self, tmp_path):
        old = (datetime.now(UTC) - timedelta(minutes=61)).isoformat()
        batches = [_make_batch(created_at=old)]
        store = _store_batches(tmp_path, batches)
        html = _render_overview(store)
        assert "Gateway offline" in html
        assert "status-critical" in html


def test_status_text_critical():
    from dashboard import _status_text

    assert _status_text("status-critical") == "CRITICAL"
    assert _status_text("status-ok") == "OK"
    assert _status_text("status-warn") == "STALE"
    assert _status_text("status-off") == "OFFLINE"


def test_device_measurement_keys_id03():
    """ID03 liefert temperature/humidity, nicht temperature_1."""
    device = {"key": "weatherhub_test03", "type": "weatherhub_id03"}
    temp_key, hum_key = _device_measurement_keys(device)

    assert temp_key == "weatherhub_test03.temperature"
    assert hum_key == "weatherhub_test03.humidity"


def test_device_measurement_keys_id0e():
    """ID0E liefert temperature/humidity."""
    device = {"key": "weatherhub_test0e", "type": "weatherhub_id0e"}
    temp_key, hum_key = _device_measurement_keys(device)

    assert temp_key == "weatherhub_test0e.temperature"
    assert hum_key == "weatherhub_test0e.humidity"


def test_device_measurement_keys_id01():
    """ID01 liefert temperature_2 (Gerätetemperatur), keine Feuchte."""
    device = {"key": "weatherhub_test01", "type": "weatherhub_id01"}
    temp_key, hum_key = _device_measurement_keys(device)

    assert temp_key == "weatherhub_test01.temperature_2"
    assert hum_key is None


def test_device_measurement_keys_id02():
    """ID02 liefert temperature (Gerätetemperatur), keine Feuchte."""
    device = {"key": "weatherhub_test02", "type": "weatherhub_id02"}
    temp_key, hum_key = _device_measurement_keys(device)

    assert temp_key == "weatherhub_test02.temperature"
    assert hum_key is None


def test_device_measurement_keys_id04():
    """ID04 liefert temperature/humidity (wie ID03/ID0E)."""
    device = {"key": "weatherhub_test04", "type": "weatherhub_id04"}
    temp_key, hum_key = _device_measurement_keys(device)

    assert temp_key == "weatherhub_test04.temperature"
    assert hum_key == "weatherhub_test04.humidity"


def test_device_measurement_keys_id10():
    """ID10 hat keine Measurements."""
    device = {"key": "weatherhub_test10", "type": "weatherhub_id10"}
    temp_key, hum_key = _device_measurement_keys(device)

    assert temp_key is None
    assert hum_key is None


def test_render_contact_chart_uses_slate():
    from dashboard import _render_contact_chart

    timeline = [
        {"label": "12:00", "time": "2026-11-20T12:00:00+00:00", "open": True},
        {"label": "13:00", "time": "2026-11-20T13:00:00+00:00", "open": False},
    ]
    html, script = _render_contact_chart(timeline, "test-chart")
    assert "#64748b" in script
    assert "rgba(100,116,139,0.2)" in script
    assert "#fb923c" not in script


def test_contact_chart_uses_time_axis():
    """Die X-Achse ist linear (Epoch-ms), nicht kategorisch."""
    timeline = [
        {"time": "2026-12-11T10:00:00+00:00", "label": "11.12. 11:00", "open": True},
        {"time": "2026-12-11T12:00:00+00:00", "label": "11.12. 13:00", "open": False},
    ]
    _html, script = _render_contact_chart(timeline, "test-chart")

    assert "type: 'linear'" in script
    assert "id10Points" in script
    assert "id10Labels" not in script
