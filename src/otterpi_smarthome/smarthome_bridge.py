"""Bridge: WeatherHub-Packet → Batch → Store."""

import logging
from datetime import datetime, timezone
from typing import Callable, Optional
from uuid import uuid4

from model.batch import Batch
from otterpi_store import BatchStore
from sequence_store import SequenceStore
from weatherhub import WeatherHubReader
from weatherhub_gateway_decoder import GatewayPacket

LOGGER = logging.getLogger(__name__)


class SmartHomeBridge:
    def __init__(
        self,
        *,
        store: BatchStore,
        reader: WeatherHubReader,
        sequence_store: SequenceStore,
        logger_id: str = "smarthome",
        on_id10_packet: Optional[Callable[[], None]] = None,
    ) -> None:
        self.store = store
        self.reader = reader
        self.sequence_store = sequence_store
        self.logger_id = logger_id
        self.on_id10_packet = on_id10_packet
        self._last_events: dict[str, dict] = {}

    def _is_duplicate(self, device_key: str, states: dict) -> bool:
        """Prüft, ob das Event ein Retry des letzten ist (innerhalb 10 s)."""
        if states.get("event_transmission") is not True:
            return False
        last = self._last_events.get(device_key)
        if last is None:
            return False
        age = (datetime.now(timezone.utc) - last["time"]).total_seconds()
        if age > 10:
            return False
        return (
            last["counter"] == states.get("counter")
            and last["contact_open"] == states.get("contact_open")
            and last["contact_previous_open"] == states.get("contact_previous_open")
        )

    def on_packets_received(
        self,
        packets: list,
        client_ip: Optional[str] = None,
    ) -> None:
        for packet in packets:
            if not isinstance(packet, GatewayPacket):
                continue
            if not packet.decoded_values:
                continue

            self.reader.update_from_packets([packet], client_ip=client_ip)
            measurements = self.reader.measurements_from_packet(packet)
            states = self.reader.read_state(packet.sensor_id)

            if not measurements and not states:
                continue

            device_key = f"weatherhub_{packet.sensor_id.lower()}"
            device_states = (states or {}).get(device_key, {})
            if packet.sensor_type == 0x10 and self._is_duplicate(device_key, device_states):
                continue

            batch = Batch(
                batch_id=str(uuid4()),
                logger_id=self.logger_id,
                sequence=self.sequence_store.next(),
                created_at=datetime.now(timezone.utc).isoformat(),
                measurements=measurements,
                states=states or None,
            )
            self.store.store(batch)

            if packet.sensor_type == 0x10:
                if self.on_id10_packet is not None:
                    self.on_id10_packet()
                self._last_events[device_key] = {
                    "time": datetime.now(timezone.utc),
                    "counter": device_states.get("counter"),
                    "contact_open": device_states.get("contact_open"),
                    "contact_previous_open": device_states.get("contact_previous_open"),
                }
