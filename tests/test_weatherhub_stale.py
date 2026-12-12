"""Tests fÃ¼r die WeatherHub-Stale-Logik."""

from datetime import UTC, datetime
from typing import Any

from weatherhub import WeatherHubReader
from weatherhub_gateway_decoder import GatewayPacket


class TestWeatherHubStaleLogic:
    """Testet die Stale-Logik des WeatherHubReaders."""

    def _make_gateway_packet(
        self,
        sensor_id: str,
        sensor_type: int,
        decoded_values: dict[str, Any],
        gateway_timestamp: int = 1000,
    ) -> GatewayPacket:
        """Erzeugt ein GatewayPacket mit den gegebenen Werten."""
        return GatewayPacket(
            gateway_timestamp=gateway_timestamp,
            sensor_id=sensor_id,
            sensor_type=sensor_type,
            decoded_values=decoded_values,
            raw_data=bytes(64),
        )

    def _make_id01_packet(self, sensor_id: str, temp1: float, temp2: float) -> GatewayPacket:
        """Erzeugt ein ID01-Paket mit zwei Temperaturen."""
        return self._make_gateway_packet(
            sensor_id=sensor_id,
            sensor_type=0x01,
            decoded_values={
                "temperature_1": {"value": temp1, "error": False, "overflow": False},
                "temperature_2": {"value": temp2, "error": False, "overflow": False},
            },
        )

    def test_read_state_battery_low(self) -> None:
        reader = WeatherHubReader()
        packet = self._make_id01_packet("017A5CD3FC1C", 23.4, -25.1)
        packet = GatewayPacket(
            gateway_timestamp=packet.gateway_timestamp,
            sensor_id=packet.sensor_id,
            sensor_type=packet.sensor_type,
            decoded_values={
                **packet.decoded_values,
                "status": {"battery_low": True, "event_transmission": False, "counter": 1},
            },
            raw_data=packet.raw_data,
        )

        reader.update_from_packets([packet])
        states = reader.read_state()

        assert states["weatherhub_017a5cd3fc1c"]["battery_low"] is True

    def test_read_state_id04_water_contact(self) -> None:
        """ID04: water_contact wird als State zurÃ¼ckgegeben."""
        reader = WeatherHubReader()
        packet = self._make_gateway_packet(
            sensor_id="041234567890",
            sensor_type=0x04,
            decoded_values={
                "temperature": {"value": 21.3, "error": False, "overflow": False},
                "humidity": {"value": 48.0, "error": False, "overflow": False},
                "water_contact_raw": 1,
                "status": {"battery_low": False, "event_transmission": False, "counter": 1},
            },
        )

        reader.update_from_packets([packet])
        states = reader.read_state()

        assert states["weatherhub_041234567890"]["battery_low"] is False
        assert states["weatherhub_041234567890"]["water_contact"] is True

    def test_read_state_id10_contact_open(self) -> None:
        """ID10: contact_open wird als State zurÃ¼ckgegeben."""
        reader = WeatherHubReader()
        packet = self._make_gateway_packet(
            sensor_id="101234567890",
            sensor_type=0x10,
            decoded_values={
                "contact": {"open": True, "time_unit": 0, "elapsed_value": 0},
                "status": {"battery_low": False, "event_transmission": False, "counter": 1},
            },
        )

        reader.update_from_packets([packet])
        states = reader.read_state()

        assert states["weatherhub_101234567890"]["battery_low"] is False
        assert states["weatherhub_101234567890"]["contact_open"] is True

    def test_read_state_id10_previous_events(self) -> None:
        """ID10: previous-Ereignisse werden als States zurÃ¼ckgegeben."""
        reader = WeatherHubReader()
        packet = self._make_gateway_packet(
            sensor_id="101234567890",
            sensor_type=0x10,
            decoded_values={
                "contact": {"open": True, "time_unit": 2, "elapsed_value": 5},
                "contact_previous": {"open": False, "time_unit": 2, "elapsed_value": 10},
                "contact_previous_1": {"open": True, "time_unit": 2, "elapsed_value": 15},
                "contact_previous_2": {"open": False, "time_unit": 2, "elapsed_value": 20},
                "status": {"battery_low": False},
            },
        )

        reader.update_from_packets([packet])
        states = reader.read_state()

        s = states["weatherhub_101234567890"]
        assert s["contact_open"] is True
        assert s["contact_previous_open"] is False
        assert s["contact_previous_1_open"] is True
        assert s["contact_previous_2_open"] is False

    def test_read_state_guards_implausible_timestamp(self) -> None:
        """Ein Paket mit kaputter Gateway-Uhr darf keinen Tür-Alarm auslösen."""
        reader = WeatherHubReader()
        packet = self._make_gateway_packet(
            sensor_id="101234567890",
            sensor_type=0x10,
            decoded_values={
                "contact": {"open": True, "time_unit": 3, "elapsed_value": 0},
                "status": {"battery_low": False},
            },
            gateway_timestamp=1000,  # 1970 — unplausibel
        )

        reader.update_from_packets([packet])
        states = reader.read_state()

        since = states["weatherhub_101234567890"]["contact_since"]
        age = datetime.now(UTC).timestamp() - since
        assert age < 60

    def test_read_state_counter_for_all_sensors(self) -> None:
        """Der Zähler wird für jeden Sensortyp übernommen, nicht nur ID10."""
        reader = WeatherHubReader()
        packet = self._make_gateway_packet(
            sensor_id="017A5CD3FC1C",
            sensor_type=0x01,
            decoded_values={
                "temperature_1": {"value": 23.4, "error": False, "overflow": False},
                "status": {
                    "battery_low": False,
                    "event_transmission": False,
                    "counter": 4711,
                },
            },
        )

        reader.update_from_packets([packet])
        states = reader.read_state()

        assert states["weatherhub_017a5cd3fc1c"]["counter"] == 4711
