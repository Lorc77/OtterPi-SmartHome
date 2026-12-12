"""WeatherHub measurement adapter.

Provides the WeatherHubReader to convert decoded Gateway packets
into Core Measurement objects.
"""

import logging
from datetime import UTC, datetime, timedelta

from model.measurement import Measurement
from weatherhub_gateway_decoder import BootPacket, GatewayPacket

LOGGER = logging.getLogger(__name__)


def _contact_elapsed_seconds(contact: dict) -> int:
    """Berechnet die verstrichenen Sekunden aus time_unit/elapsed_value."""
    unit = contact.get("time_unit", 3)
    elapsed = contact.get("elapsed_value", 0)
    if unit == 0:
        return 86400 * elapsed
    if unit == 1:
        return 3600 * elapsed
    if unit == 2:
        return 60 * elapsed
    return elapsed


def measured_datetime(packet: GatewayPacket) -> datetime:
    """Messzeit aus dem Paket, mit Plausibilitätsprüfung.

    Die Gateway-Uhr wird aus unserer HTTP-Antwort synchronisiert. Nach einem
    Kaltstart mit leerem RTC kann der erste Timestamp aber unsinnig sein —
    dann fällt die Messzeit auf die Empfangszeit zurück.

    Das Fenster ist bewusst weit: Der Gateway-Puffer hält Wochen, ein
    gespooltes Paket darf also deutlich in der Vergangenheit liegen.
    """
    measured = datetime.fromtimestamp(packet.gateway_timestamp, tz=UTC)
    now = datetime.now(UTC)
    if not (now - timedelta(days=400) < measured < now + timedelta(days=1)):
        LOGGER.warning(
            "Implausible gateway timestamp %s for %s — using reception time",
            packet.gateway_timestamp,
            packet.sensor_id,
        )
        return now
    return measured


def measured_at_from_packet(packet: GatewayPacket) -> str:
    """Messzeit als ISO-String."""
    return measured_datetime(packet).isoformat()


class WeatherHubReader:
    """Adapter between WeatherHub Gateway packets and Core Measurements."""

    def __init__(self) -> None:
        self._latest_packets: dict[str, GatewayPacket] = {}

    def update_from_packets(
        self,
        packets: list[BootPacket | GatewayPacket],
    ) -> None:
        """Process new decoded packets and update the internal state."""
        for packet in packets:
            # Skip BootPackets or packets without decoded values
            if not isinstance(packet, GatewayPacket):
                continue
            if not packet.decoded_values:
                continue

            self._latest_packets[packet.sensor_id] = packet

    def measurements_from_packet(
        self,
        packet: GatewayPacket,
    ) -> dict[str, Measurement]:
        """Liefert die Measurements eines einzelnen Pakets."""
        if not isinstance(packet, GatewayPacket):
            return {}
        if not packet.decoded_values:
            return {}

        sensor_id = packet.sensor_id
        measured_at = measured_at_from_packet(packet)
        sensor_type = packet.sensor_type
        decoded = packet.decoded_values
        prefix = f"weatherhub_{sensor_id.lower()}"

        fields_to_extract = {}

        if sensor_type == 0x01:
            fields_to_extract = {
                "temperature_1": ("celsius", decoded.get("temperature_1")),
                "temperature_2": ("celsius", decoded.get("temperature_2")),
            }
        elif sensor_type == 0x02:
            fields_to_extract = {
                "temperature": ("celsius", decoded.get("temperature")),
            }
        elif sensor_type == 0x03:
            fields_to_extract = {
                "temperature": ("celsius", decoded.get("temperature")),
                "humidity": ("percent", decoded.get("humidity")),
            }
        elif sensor_type == 0x04:
            fields_to_extract = {
                "temperature": ("celsius", decoded.get("temperature")),
                "humidity": ("percent", decoded.get("humidity")),
            }
        elif sensor_type == 0x07:
            fields_to_extract = {
                "temperature_indoor": ("celsius", decoded.get("temperature_indoor")),
                "humidity_indoor": ("percent", decoded.get("humidity_indoor")),
                "temperature_outdoor": ("celsius", decoded.get("temperature_outdoor")),
                "humidity_outdoor": ("percent", decoded.get("humidity_outdoor")),
            }
        elif sensor_type == 0x0E:
            fields_to_extract = {
                "temperature": ("celsius", decoded.get("temperature")),
                "humidity": ("percent", decoded.get("humidity")),
            }
        elif sensor_type == 0x10:
            pass

        measurements: dict[str, Measurement] = {}
        for field_name, config in fields_to_extract.items():
            unit = config[0]
            value_dict = config[1]

            if not isinstance(value_dict, dict):
                continue

            value = value_dict.get("value")
            validity = "valid"
            validity_reason = None

            if value_dict.get("error"):
                validity = "invalid"
                validity_reason = "sensor_error"
            elif value_dict.get("overflow"):
                validity = "invalid"
                validity_reason = "overflow"

            measurement = Measurement(
                value=value if validity in ("valid", "stale") else None,
                unit=unit,
                measured_at=measured_at,
                validity=validity,
                source="weatherhub",
                validity_reason=validity_reason,
            )

            measurements[f"{prefix}.{field_name}"] = measurement

        return measurements

    def read_state(self, sensor_id: str | None = None) -> dict[str, object]:
        """Liefert die States für einen Sensor oder alle.

        Enthält ``battery_low`` und ``counter`` (alle Sensoren),
        ``water_contact`` (ID04) und ``contact_open`` (ID10).
        """
        states: dict[str, object] = {}
        for sid, packet in self._latest_packets.items():
            if sensor_id is not None and sid != sensor_id:
                continue
            prefix = f"weatherhub_{sid.lower()}"
            decoded = packet.decoded_values
            sensor_states: dict[str, object] = {}

            status = decoded.get("status")
            if isinstance(status, dict):
                if "battery_low" in status:
                    sensor_states["battery_low"] = status["battery_low"]
                if "counter" in status:
                    sensor_states["counter"] = status["counter"]

            # ID04: water_contact
            if packet.sensor_type == 0x04 and "water_contact_raw" in decoded:
                sensor_states["water_contact"] = bool(decoded["water_contact_raw"])

            # ID10: contact_open + Zeitpunkt + previous events
            if packet.sensor_type == 0x10:
                if isinstance(status, dict) and "event_transmission" in status:
                    sensor_states["event_transmission"] = status["event_transmission"]
                current_ts = int(measured_datetime(packet).timestamp())
                for suffix in ("", "_previous", "_previous_1", "_previous_2"):
                    contact = decoded.get(f"contact{suffix}")
                    if isinstance(contact, dict):
                        sensor_states[f"contact{suffix}_open"] = contact.get("open", False)
                        if "time_unit" in contact:
                            current_ts -= _contact_elapsed_seconds(contact)
                            sensor_states[f"contact{suffix}_since"] = current_ts

            if sensor_states:
                states[prefix] = sensor_states
        return states
