"""Alert-Engine für den OtterPi."""

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from alert_store import AlertStore
from config_store import (
    ConfigValidationError,
    load_alarm_limits,
    load_mail,
    load_messages,
    load_notifications,
)
from dashboard_config import get_rooms
from dashboard_data import _load_alarm_limits_cached
from heartbeat import load_offline_thresholds
from notifier import Alert, create_notifiers
from otterpi_store import BatchStore
from sensor_schemas import MEASUREMENT_DISPLAY_NAMES, UNIT_LABELS
from status import (
    check_device_limits,
    check_devices_stale,
    check_stale_invalid,
    check_states,
)

LOGGER = logging.getLogger(__name__)


class AlertEngine(threading.Thread):
    def __init__(
        self,
        *,
        store: BatchStore,
        alert_store: AlertStore,
        smtp_password: Optional[str],
        interval_seconds: int = 300,
    ) -> None:
        super().__init__(name="AlertEngine", daemon=True)
        self._store = store
        self._alert_store = alert_store
        self._smtp_password = smtp_password
        self._interval = interval_seconds
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._pending_alerts: list = []
        self._id10_timer: Optional[threading.Timer] = None

    def notify_batch(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._cancel_id10_recheck()

    def _schedule_id10_recheck(self, delay_seconds: float) -> None:
        """Plant eine Nachprüfung nach ``delay_seconds``."""
        self._cancel_id10_recheck()
        self._id10_timer = threading.Timer(delay_seconds, self._wake.set)
        self._id10_timer.daemon = True
        self._id10_timer.start()

    def _cancel_id10_recheck(self) -> None:
        """Bricht eine geplante Nachprüfung ab."""
        if self._id10_timer is not None:
            self._id10_timer.cancel()
            self._id10_timer = None

    def run(self) -> None:
        LOGGER.info("AlertEngine started (interval=%ss)", self._interval)
        while not self._stop.is_set():
            self._wake.wait(timeout=self._interval)
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                self._check()
            except Exception:
                LOGGER.exception("AlertEngine check failed")
        LOGGER.info("AlertEngine stopped")

    def _check(self) -> None:
        try:
            alarm_limits = load_alarm_limits()
        except ConfigValidationError:
            LOGGER.warning("alarm_limits.json invalid; skipping check")
            return

        try:
            mail = load_mail()
        except ConfigValidationError:
            mail = {}
        try:
            notifications = load_notifications()
        except ConfigValidationError:
            notifications = {"channels": []}
        try:
            messages = load_messages()
        except ConfigValidationError:
            messages = {}

        notifiers = create_notifiers(notifications, mail, self._smtp_password)

        # Sensor-Map: sensor_key -> (room_name, device_name)
        sensor_map = {}
        devices = []
        for room in get_rooms().values():
            for device in room["devices"]:
                sensor_map[device["key"]] = (room["name"], device["name"])
                devices.append(device)

        # Heartbeat zuerst prüfen (auch wenn noch kein Paket empfangen wurde)
        system_config = alarm_limits.get("system", {})
        offline_alert, is_offline = self._check_gateway_heartbeat(system_config, messages)
        if is_offline:
            if offline_alert is not None:
                self._dispatch(offline_alert, mail, notifiers)
            # Sensor-/State-Checks aussetzen, solange das Gateway offline ist
            return

        # Gateway ist wieder online → Offline-Alerts resolven
        for severity in ("critical", "warning"):
            dedup_key = f"system:gateway_offline:{severity}"
            self._alert_store.resolve(dedup_key)

        batch = self._store.latest()
        if batch is None:
            return

        batch_dict = batch.to_dict()
        self._pending_alerts = self._check_sensors(
            batch_dict,
            alarm_limits.get("sensors", {}),
            messages,
            sensor_map,
            alarm_limits.get("device", {}),
            devices,
        )
        self._pending_alerts.extend(
            self._check_states(
                batch_dict,
                alarm_limits.get("states", {}),
                messages,
                sensor_map,
                alarm_limits.get("system", {}),
            )
        )

        for alert in self._pending_alerts:
            self._dispatch(alert, mail, notifiers)

    def _sensor_display(self, sensor_key: str, sensor_map: dict) -> tuple[str, str]:
        """Liefert (room_name, device_name) für einen sensor_key."""
        device_key = sensor_key.split(".")[0]
        return sensor_map.get(device_key, ("", device_key))

    def _measurement_name(self, sensor_key: str) -> str:
        """Liefert den Anzeigenamen des Measurements."""
        parts = sensor_key.split(".", 1)
        measurement = parts[1] if len(parts) == 2 else parts[0]
        return MEASUREMENT_DISPLAY_NAMES.get(measurement, measurement)

    def _build_message(
        self,
        sensor_key: str,
        rule: str,
        messages: dict,
        sensor_map: dict,
        value: Optional[float] = None,
        threshold: Optional[float] = None,
        unit: str = "",
        validity_reason: Optional[str] = None,
    ) -> str:
        room, device = self._sensor_display(sensor_key, sensor_map)
        measurement = self._measurement_name(sensor_key)
        rule_text = messages.get(rule, rule)
        prefix = f"{room} / {device}" if room else device

        if rule in ("invalid", "stale"):
            reason = f" ({validity_reason})" if validity_reason else ""
            return f"{prefix} — {rule_text}{reason}"
        if rule in ("alarm", "battery_low", "door_open", "contact_open"):
            return f"{prefix} — {rule_text}"
        if rule == "rate_of_change":
            unit_label = UNIT_LABELS.get(unit, unit)
            return (
                f"{prefix} — {measurement} {rule_text}: "
                f"{value:.1f} {unit_label}/h > {threshold:.1f} {unit_label}/h"
            )
        if value is not None and threshold is not None:
            operator = ">" if rule.endswith("_max") else "<"
            unit_label = UNIT_LABELS.get(unit, unit)
            return (
                f"{prefix} — {measurement} {rule_text}: "
                f"{value:.1f} {unit_label} {operator} {threshold:.1f} {unit_label}"
            )
        return f"{prefix} — {measurement} {rule_text}"

    def _build_subject(self, sensor_key: str, rule: str, severity: str, sensor_map: dict) -> str:
        room, device = self._sensor_display(sensor_key, sensor_map)
        measurement = self._measurement_name(sensor_key)
        prefix = f"{room} / {device}" if room else device
        return f"[{severity.upper()}] {measurement} — {prefix}"

    def _check_gateway_heartbeat(
        self, system_config: dict, messages: Optional[dict] = None
    ) -> tuple[Optional[Alert], bool]:
        """Prüft den Gateway-Heartbeat.

        Liefert ``(alert, is_offline)``:

        - ``is_offline`` ist True, sobald die Warnschwelle erreicht ist.
          Dann werden Sensor-/State-Checks ausgesetzt.
        - ``alert`` ist nur dann gesetzt, wenn tatsächlich ein Alert
          versendet werden soll (Warnstufe optional, Kritischstufe immer).
        """
        messages = messages or {}
        warning_seconds, critical_seconds = load_offline_thresholds(system_config)
        warning_alert_enabled = system_config.get("gateway_offline_warning_alert_enabled", False)

        rule_text = messages.get("gateway_offline", "offline")
        measurement_name = MEASUREMENT_DISPLAY_NAMES.get("gateway_offline", "Gateway")

        last_received_at = self._store.latest_received_at()
        if last_received_at is None:
            return (None, False)

        try:
            last_dt = datetime.fromisoformat(last_received_at)
        except ValueError:
            return (None, False)

        age_seconds = (datetime.now(timezone.utc) - last_dt).total_seconds()
        minutes = int(age_seconds // 60)

        if age_seconds >= critical_seconds:
            return (
                Alert(
                    sensor="system.gateway",
                    severity="critical",
                    message=f"Gateway {rule_text} for {minutes} minutes.",
                    rule="gateway_offline",
                    dedup_key="system:gateway_offline:critical",
                    subject=f"[CRITICAL] {measurement_name}",
                ),
                True,
            )

        if age_seconds >= warning_seconds:
            if warning_alert_enabled:
                return (
                    Alert(
                        sensor="system.gateway",
                        severity="warning",
                        message=f"Gateway {rule_text} for {minutes} minutes.",
                        rule="gateway_offline",
                        dedup_key="system:gateway_offline:warning",
                        subject=f"[WARNING] {measurement_name}",
                    ),
                    True,
                )
            return (None, True)

        return (None, False)

    def _check_sensors(
        self,
        batch: dict,
        sensors: dict,
        messages: Optional[dict] = None,
        sensor_map: Optional[dict] = None,
        device_config: Optional[dict] = None,
        devices: Optional[list] = None,
    ) -> list:
        messages = messages or {}
        sensor_map = sensor_map or {}
        device_config = device_config or {}
        alerts = []
        measurements = batch.get("measurements", {})
        recent_batches = self._store.recent(hours=1)

        # 1) Stale/Invalid pro Gerät
        device_violations = check_stale_invalid(measurements, sensors, device_config)

        # Zusätzlich: Stale/Offline über Zeit seit letztem Paket
        system = _load_alarm_limits_cached().get("system", {})
        stale_after = system.get("stale_after_seconds", 1800)
        offline_after = system.get("offline_after_seconds", 43200)
        id10_stale_after = system.get("id10_stale_after_seconds")
        id10_offline_after = system.get("id10_offline_after_seconds")
        stale_batches = [b.to_dict() for b in self._store.recent(hours=24)]
        devices = devices or []
        device_violations.extend(
            check_devices_stale(
                stale_batches,
                devices,
                device_config,
                stale_after,
                offline_after,
                id10_stale_after,
                id10_offline_after,
            )
        )
        violated_devices = {v.device_key for v in device_violations}
        for v in device_violations:
            alerts.append(
                self._make_alert(
                    sensor=v.device_key,
                    rule=v.rule,
                    severity=v.severity,
                    message=self._build_message(
                        v.device_key,
                        v.rule,
                        messages,
                        sensor_map,
                        validity_reason=v.reason,
                    ),
                    subject=self._build_subject(v.device_key, v.rule, v.severity, sensor_map),
                )
            )
        # Geräte ohne Violation resolven
        for device in devices:
            device_key = device["key"]
            if device_key not in violated_devices:
                self._alert_store.resolve(f"{device_key}:stale:warning")
                self._alert_store.resolve(f"{device_key}:stale:critical")
                self._alert_store.resolve(f"{device_key}:invalid:critical")

        # 2) Limits + Rate-of-Change
        rate_batches = [b.to_dict() for b in recent_batches]
        limit_violations = check_device_limits(measurements, rate_batches, sensors, skip_stale=True)
        violated_limit_keys = {(v.key, v.rule) for v in limit_violations}
        for v in limit_violations:
            alerts.append(
                self._make_alert(
                    sensor=v.key,
                    rule=v.rule,
                    severity=v.severity,
                    message=self._build_message(
                        v.key,
                        v.rule,
                        messages,
                        sensor_map,
                        value=v.value,
                        threshold=v.threshold,
                        unit=v.unit,
                    ),
                    value=v.value,
                    threshold=v.threshold,
                    subject=self._build_subject(v.key, v.rule, v.severity, sensor_map),
                )
            )
        # Nicht-violierte Limits resolven (nur wenn Measurement valid und value nicht None)
        for sensor_key, limits in sensors.items():
            if not limits.get("enabled", True):
                continue
            measurement = measurements.get(sensor_key)
            if measurement is None:
                continue
            value = measurement.get("value")
            validity = measurement.get("validity")
            if validity in ("invalid", "stale"):
                continue
            if value is None:
                continue
            for rule, severity in (
                ("critical_min", "critical"),
                ("critical_max", "critical"),
                ("warning_min", "warning"),
                ("warning_max", "warning"),
            ):
                if limits.get(rule) is None:
                    continue
                if (sensor_key, rule) not in violated_limit_keys:
                    self._alert_store.resolve(f"{sensor_key}:{rule}:{severity}")
            if limits.get("rate_of_change_max_per_hour") is not None:
                if (sensor_key, "rate_of_change") not in violated_limit_keys:
                    self._alert_store.resolve(f"{sensor_key}:rate_of_change:warning")

        return alerts

    def _check_states(
        self,
        batch: dict,
        states: dict,
        messages: Optional[dict] = None,
        sensor_map: Optional[dict] = None,
        system: Optional[dict] = None,
    ) -> list:
        messages = messages or {}
        sensor_map = sensor_map or {}
        system = system or {}
        alerts = []
        batch_states = batch.get("states", {})

        # 1) Normal-States resolven
        for state_key, rule in states.items():
            if not rule.get("enabled", True):
                continue
            device_key, _, state_name = state_key.partition(".")
            device_states = batch_states.get(device_key, {})
            value = device_states.get(state_name)
            if state_name == "alarms" and isinstance(value, list) and not value:
                self._alert_store.resolve(f"{state_key}:alarm:critical")
            elif state_name == "battery_low" and value is False:
                self._alert_store.resolve(f"{state_key}:battery_low:warning")
            elif state_name == "door_open" and value is False:
                self._alert_store.resolve(f"{state_key}:door_open:warning")
            elif state_name == "contact_open" and value is False:
                self._alert_store.resolve(f"{state_key}:contact_open:critical")

        # 2) Violations → Alerts
        violations = check_states(batch_states, states)
        for v in violations:
            message = self._build_message(v.key, v.rule, messages, sensor_map)
            if v.rule == "alarm":
                message += f": {v.value}"
            alerts.append(
                self._make_alert(
                    sensor=v.key,
                    rule=v.rule,
                    severity=v.severity,
                    message=message,
                    subject=self._build_subject(v.key, v.rule, v.severity, sensor_map),
                )
            )

        # 3) ID10 alarm: contact open too long
        id10_armed = system.get("id10_armed", False)
        id10_max_open = system.get("id10_max_open_seconds")
        if id10_armed and id10_max_open is not None:
            for state_key, rule in states.items():
                if not rule.get("enabled", True):
                    continue
                device_key, _, state_name = state_key.partition(".")
                if state_name != "contact_open":
                    continue
                device_states = batch_states.get(device_key, {})
                if not device_states.get("contact_open"):
                    self._cancel_id10_recheck()
                    continue
                since = device_states.get("contact_since")
                if since is None:
                    continue
                duration = datetime.now(timezone.utc).timestamp() - since
                if duration >= id10_max_open:
                    self._cancel_id10_recheck()
                    alerts.append(
                        self._make_alert(
                            sensor=state_key,
                            rule="contact_open",
                            severity="critical",
                            message=self._build_message(
                                state_key, "contact_open", messages, sensor_map
                            ),
                            subject=self._build_subject(
                                state_key, "contact_open", "critical", sensor_map
                            ),
                        )
                    )
                else:
                    self._schedule_id10_recheck(id10_max_open - duration)

        return alerts

    def _make_alert(
        self,
        *,
        sensor: str,
        rule: str,
        severity: str,
        message: str,
        value: Optional[float] = None,
        threshold: Optional[float] = None,
        subject: Optional[str] = None,
    ) -> Alert:
        return Alert(
            sensor=sensor,
            severity=severity,
            message=message,
            value=value,
            threshold=threshold,
            rule=rule,
            dedup_key=f"{sensor}:{rule}:{severity}",
            subject=subject,
        )

    def _dispatch(self, alert: Alert, mail: dict, notifiers: list) -> None:
        if alert.dedup_key is None:
            return
        dedup_seconds = mail.get("dedup_seconds", 3600)
        since = (datetime.now(timezone.utc) - timedelta(seconds=dedup_seconds)).isoformat()
        if self._alert_store.recent_dedup_keys(alert.dedup_key, since):
            return
        if self._alert_store.is_acknowledged(alert.dedup_key):
            return

        self._alert_store.store(alert)

        if self._in_quiet_hours(mail, alert.severity):
            return

        for notifier in notifiers:
            try:
                if not notifier.send(alert):
                    LOGGER.warning(
                        "Notifier %s returned False for %s",
                        type(notifier).__name__,
                        alert.dedup_key,
                    )
            except Exception:
                LOGGER.exception("Notifier failed")

    def _in_quiet_hours(self, mail: dict, severity: str) -> bool:
        qh = mail.get("quiet_hours")
        if not qh:
            return False
        if severity == "critical" and qh.get("critical_always", True):
            return False
        now = datetime.now().time()
        start = datetime.strptime(qh["start"], "%H:%M").time()
        end = datetime.strptime(qh["end"], "%H:%M").time()
        if start <= end:
            return start <= now <= end
        return now >= start or now <= end
