"""Tests fÃ¼r die SmartHomeBridge."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from model.batch import Batch
from otterpi_store import BatchStore
from sequence_store import SequenceStore
from smarthome_bridge import SmartHomeBridge
from weatherhub import WeatherHubReader
from weatherhub_gateway_decoder import BootPacket, GatewayPacket


def _now_ts() -> int:
    """Aktuelle Zeit als Gateway-Timestamp (Sekunden)."""
    return int(datetime.now(UTC).timestamp())


def _make_id01_packet(sensor_id="017A5CD3FC1C", temp1=23.4, temp2=-25.1):
    return GatewayPacket(
        gateway_timestamp=_now_ts(),
        sensor_id=sensor_id,
        sensor_type=0x01,
        decoded_values={
            "temperature_1": {"value": temp1, "error": False, "overflow": False},
            "temperature_2": {"value": temp2, "error": False, "overflow": False},
        },
        raw_data=bytes(64),
    )


def _make_id10_packet(sensor_id="101F2152CFD0", counter=1, open_=True):
    return GatewayPacket(
        gateway_timestamp=_now_ts(),
        sensor_id=sensor_id,
        sensor_type=0x10,
        decoded_values={
            "status": {
                "battery_low": False,
                "event_transmission": True,
                "counter": counter,
            },
            "contact": {"open": open_, "time_unit": 3, "elapsed_value": 0},
            "contact_previous": {"open": not open_, "time_unit": 3, "elapsed_value": 10},
            "contact_previous_1": {"open": open_, "time_unit": 3, "elapsed_value": 20},
            "contact_previous_2": {"open": not open_, "time_unit": 3, "elapsed_value": 30},
        },
        raw_data=bytes(64),
    )


def _make_bridge(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    reader = WeatherHubReader()
    sequence_store = SequenceStore()
    bridge = SmartHomeBridge(
        store=store,
        reader=reader,
        sequence_store=sequence_store,
    )
    return bridge, store


def test_bridge_stores_batch(tmp_path):
    bridge, store = _make_bridge(tmp_path)
    packet = _make_id01_packet()

    bridge.on_packets_received([packet])

    latest = store.latest()
    assert latest is not None
    assert latest.logger_id == "smarthome"
    assert latest.sequence == 0
    assert latest.sensor_type == 0x01
    assert "weatherhub_017a5cd3fc1c.temperature_1" in latest.measurements
    assert "weatherhub_017a5cd3fc1c.temperature_2" in latest.measurements
    assert latest.measurements["weatherhub_017a5cd3fc1c.temperature_2"].value == -25.1


def test_bridge_skips_boot_packets(tmp_path):
    bridge, store = _make_bridge(tmp_path)
    boot = BootPacket(raw_data=bytes(15))

    bridge.on_packets_received([boot])

    assert store.latest() is None


def test_bridge_skips_empty_packets(tmp_path):
    bridge, store = _make_bridge(tmp_path)
    packet = GatewayPacket(
        gateway_timestamp=_now_ts(),
        sensor_id="017A5CD3FC1C",
        sensor_type=0x01,
        decoded_values={},
        raw_data=bytes(64),
    )

    bridge.on_packets_received([packet])

    assert store.latest() is None


def test_bridge_uses_sequence(tmp_path):
    bridge, store = _make_bridge(tmp_path)

    bridge.on_packets_received([_make_id01_packet()])
    bridge.on_packets_received([_make_id01_packet()])

    latest = store.latest()
    assert latest is not None
    assert latest.sequence == 1


def test_bridge_uses_logger_id(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    reader = WeatherHubReader()
    sequence_store = SequenceStore()
    bridge = SmartHomeBridge(
        store=store,
        reader=reader,
        sequence_store=sequence_store,
        logger_id="custom-smarthome",
    )

    bridge.on_packets_received([_make_id01_packet()])

    latest = store.latest()
    assert latest is not None
    assert latest.logger_id == "custom-smarthome"


class TestIsDuplicate:
    def _states(self, counter=1, contact_open=True, previous_open=False, event=True):
        return {
            "event_transmission": event,
            "counter": counter,
            "contact_open": contact_open,
            "contact_previous_open": previous_open,
        }

    def _remember(self, bridge, seconds_ago=0, counter=1, contact_open=True, previous_open=False):
        bridge._last_events["weatherhub_abc"] = {
            "time": datetime.now(UTC) - timedelta(seconds=seconds_ago),
            "counter": counter,
            "contact_open": contact_open,
            "contact_previous_open": previous_open,
        }

    def test_first_event_not_duplicate(self, tmp_path):
        bridge, _ = _make_bridge(tmp_path)
        assert bridge._is_duplicate("weatherhub_abc", self._states()) is False

    def test_heartbeat_not_duplicate(self, tmp_path):
        bridge, _ = _make_bridge(tmp_path)
        self._remember(bridge)
        assert bridge._is_duplicate("weatherhub_abc", self._states(event=False)) is False

    def test_retry_within_10s(self, tmp_path):
        bridge, _ = _make_bridge(tmp_path)
        self._remember(bridge)
        assert bridge._is_duplicate("weatherhub_abc", self._states()) is True

    def test_retry_after_10s(self, tmp_path):
        bridge, _ = _make_bridge(tmp_path)
        self._remember(bridge, seconds_ago=11)
        assert bridge._is_duplicate("weatherhub_abc", self._states()) is False

    def test_different_counter(self, tmp_path):
        bridge, _ = _make_bridge(tmp_path)
        self._remember(bridge)
        assert bridge._is_duplicate("weatherhub_abc", self._states(counter=2)) is False

    def test_different_contact(self, tmp_path):
        bridge, _ = _make_bridge(tmp_path)
        self._remember(bridge)
        assert bridge._is_duplicate("weatherhub_abc", self._states(contact_open=False)) is False


class TestOnId10Packet:
    def test_called_for_id10(self, tmp_path):
        calls = []
        bridge, _ = _make_bridge(tmp_path)
        bridge.on_id10_packet = lambda: calls.append(1)
        bridge.on_packets_received([_make_id10_packet()])
        assert len(calls) == 1

    def test_not_called_for_id01(self, tmp_path):
        calls = []
        bridge, _ = _make_bridge(tmp_path)
        bridge.on_id10_packet = lambda: calls.append(1)
        bridge.on_packets_received([_make_id01_packet()])
        assert len(calls) == 0


def test_bridge_warns_on_conflict(tmp_path, caplog):
    store = BatchStore(tmp_path / "otter.db")
    store.store(
        Batch(
            batch_id=str(uuid4()),
            logger_id="smarthome",
            sequence=0,
            created_at=datetime.now(UTC).isoformat(),
        )
    )

    bridge, _ = _make_bridge(tmp_path)

    with caplog.at_level(logging.WARNING):
        bridge.on_packets_received([_make_id01_packet()])

    assert "conflict" in caplog.text.lower()


def test_bridge_uses_gateway_timestamp_as_created_at(tmp_path):
    bridge, store = _make_bridge(tmp_path)
    measured = datetime.now(UTC) - timedelta(minutes=47)
    packet = GatewayPacket(
        gateway_timestamp=int(measured.timestamp()),
        sensor_id="017A5CD3FC1C",
        sensor_type=0x01,
        decoded_values={
            "temperature_1": {"value": 23.4, "error": False, "overflow": False},
        },
        raw_data=bytes(64),
    )

    bridge.on_packets_received([packet])

    latest = store.latest()
    assert latest is not None
    expected = datetime.fromtimestamp(int(measured.timestamp()), tz=UTC)
    assert datetime.fromisoformat(latest.created_at) == expected


def test_bridge_falls_back_on_implausible_timestamp(tmp_path, caplog):
    bridge, store = _make_bridge(tmp_path)
    packet = GatewayPacket(
        gateway_timestamp=1000,  # 1970 — unplausibel
        sensor_id="017A5CD3FC1C",
        sensor_type=0x01,
        decoded_values={
            "temperature_1": {"value": 23.4, "error": False, "overflow": False},
        },
        raw_data=bytes(64),
    )

    with caplog.at_level(logging.WARNING):
        bridge.on_packets_received([packet])

    latest = store.latest()
    assert latest is not None
    age = datetime.now(UTC) - datetime.fromisoformat(latest.created_at)
    assert age.total_seconds() < 60
    assert "implausible" in caplog.text.lower()
