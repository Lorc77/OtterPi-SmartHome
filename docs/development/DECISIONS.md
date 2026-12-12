# OtterPi-SmartHome — Architekturentscheidungen

Dieses Dokument hält wichtige Entscheidungen fest, die während der
Vorbereitung und Implementierung des Projekts OtterPi-SmartHome getroffen
wurden.

Entscheidungen sollen kurz begründet und bei einer Änderung ihres
Status aktualisiert werden.

---

## DEC-001 — Eigenständiges Projekt, parallel zu LoggerPi-OtterPi

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

OtterPi-SmartHome ist ein privates SmartHome-Monitoring. Es soll parallel
zum dienstlichen LoggerPi-OtterPi laufen.

### Entscheidung

OtterPi-SmartHome ist ein eigenständiges Projekt mit eigener Datenbank,
eigenem Service und eigenem Dashboard. Keine gemeinsame Datenbank, kein
gemeinsamer Service, kein gemeinsames Dashboard.

### Begründung

Dienstlich und privat sollen getrennt bleiben. Kein gemeinsames Deployment,
keine gemeinsame Datenbank, kein gemeinsames Dashboard.

### Konsequenz

Zwei getrennte Services auf dem OtterPi:

| Service | Port | Datenbank | Zweck |
|---|---:|---|---|
| `otterpi.observer.service` | 8090 | `batches.sqlite3` | Dienstlich (LoggerPi) |
| `smarthome.observer.service` | 8091 | `smarthome.sqlite3` | Privat (SmartHome) |

---

## DEC-002 — Gateway im selben Netz wie der OtterPi

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Das neue WeatherHub-Gateway ist auf `192.168.178.x` und kann direkt an den
OtterPi senden.

### Entscheidung

Das Gateway sendet direkt an `192.168.178.100:3779`. Kein Tunnel, kein
öffentlicher Endpoint nötig.

### Begründung

Das Gateway und der OtterPi sind im selben Netz. Ein Tunnel wäre unnötig.

### Konsequenz

- `SMARTHOME_WEATHERHUB_HOST=0.0.0.0`
- `SMARTHOME_WEATHERHUB_PORT=3779`
- `SMARTHOME_WEATHERHUB_ALLOWLIST=192.168.178.<gateway-ip>`

---

## DEC-003 — Cloud-Forward aktiv

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Das Gateway sendet normalerweise an `www.data199.com` (TFA-Cloud). Im
Proxymodus sendet es an den OtterPi.

### Entscheidung

Der `WeatherHubGatewayListener` sendet die Daten zusätzlich an
`www.data199.com` (Cloud-Forward). Der Cloud-Forward ist optional
(`SMARTHOME_CLOUD_FORWARD_ENABLED=1`).

### Begründung

Die TFA-Cloud soll weiterhin Daten bekommen (semi-redundanter Speicher).
Der Cloud-Forward ist im Listener schon eingebaut.

### Konsequenz

- `SMARTHOME_CLOUD_FORWARD_ENABLED=1`
- Cloud-Forward läuft asynchron (Thread), blockiert den lokalen Empfang nicht.

---

## DEC-004 — Kein Batch-Zirkus

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Im LoggerPi-OtterPi gibt es eine persistente Queue, Delivery, Retry,
Dead-Letter und einen LoggerPi-Runner. Die Daten kommen dort vom LoggerPi
über HTTP an.

### Entscheidung

Im SmartHome entfallen Queue, Delivery, Retry, Dead-Letter und
LoggerPi-Runner. Die Daten kommen direkt vom Gateway im OtterPi an. Der
`Batch` bleibt als Datencontainer, weil Dashboard/Admin/Alert-Engine darauf
aufbauen.

### Begründung

Die Daten kommen direkt im OtterPi an. Es gibt keinen LoggerPi, der die
Daten über HTTP sendet. Die `SmartHomeBridge` erzeugt den Batch direkt aus
dem Packet und speichert ihn.

### Konsequenz

- `batch_queue.py`, `delivery.py`, `runtime.py`, `loggerpi_runner.py`,
  `loggerpi_observer.py`, `composer.py`, `system_info.py` entfallen.
- `batch_factory.py` entfällt (teilweise — `SequenceStore` wird extrahiert).
- `SmartHomeBridge` (neu) erzeugt den Batch direkt aus dem Packet.

---

## DEC-005 — Package-Umbenennung `loggerpi_otterpi` → `otterpi_smarthome`

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Das Projekt heißt OtterPi-SmartHome, nicht LoggerPi-OtterPi.

### Entscheidung

Der Package-Ordner wird von `src/loggerpi_otterpi` in
`src/otterpi_smarthome` umbenannt.

### Begründung

Klarheit. Der Deploy ist flach (Imports ohne Package-Prefix), also ist die
Umbenennung nur:

- Ordner `src/loggerpi_otterpi` → `src/otterpi_smarthome`.
- `pyproject.toml` (Name, pythonpath).
- `__init__.py` (Docstring, Version).

Die Imports (`from batch_queue import ...`) bleiben unverändert.

### Konsequenz

- `pyproject.toml`: `name = "otterpi-smarthome"`, `pythonpath` angepasst.
- `__init__.py`: Docstring, Version `0.1.0`.
- `ruff`-`per-file-ignores` angepasst (`src/otterpi_smarthome/*.py`).

---

## DEC-006 — Persistente Sequence pro SmartHome-Logger

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Der `Batch` braucht eine `sequence`. Im LoggerPi-OtterPi wird sie über
`SequenceStore` in `batch_factory.py` verwaltet.

### Entscheidung

`SequenceStore` wird aus `batch_factory.py` extrahiert und in
`sequence_store.py` neu angelegt.

### Begründung

`batch_factory.py` entfällt (DEC-004), aber `SequenceStore` wird weiterhin
gebraucht.

### Konsequenz

- `sequence_store.py` (neu) mit `SequenceStore`.
- `smarthome_bridge.py` nutzt `SequenceStore`.

---

## DEC-007 — UI-Texte englisch

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Die UI-Texte im LoggerPi-OtterPi sind englisch.

### Entscheidung

Die UI-Texte im SmartHome bleiben englisch.

### Begründung

Konsistenz mit dem LoggerPi-OtterPi. Kein Übersetzungsaufwand.

### Konsequenz

- `heartbeat.py`: „No packet received yet", „Last packet X min ago",
  „Gateway offline for X min".
- `admin.py`: „Gateway offline detection", „Warning threshold (minutes)",
  „Critical threshold (minutes)", „Save System".
- `dashboard.py`: „Last packet", „Packets (48h)".

---

## DEC-008 — Deinstallation im `update.sh`

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Es soll ein Deinstallations-Skript geben.

### Entscheidung

Die Deinstallation ist im `update.sh` integriert (`uninstall` /
`uninstall --purge`), kein separates `uninstall.sh`.

### Begründung

Ein Skript, ein Einstiegspunkt. Weniger Dateien.

### Konsequenz

- `update.sh` hat eine neue Rolle `uninstall`.
- `uninstall` entfernt Service, Install-Dir, Update-Wrapper.
- `uninstall --purge` entfernt zusätzlich State (DB, Sequence) und Config.

---

## DEC-009 — `_DEFAULT_ROOMS = {}`

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Im LoggerPi-OtterPi gibt es eine feste `_DEFAULT_ROOMS`-Konfiguration mit
8 Räumen und 17 Sensoren.

### Entscheidung

Im SmartHome ist `_DEFAULT_ROOMS = {}`. Die Räume und Sensoren werden über
den Admin (`/admin` → Rooms-Tab) angelegt.

### Begründung

Die SmartHome-Sensoren sind noch nicht bekannt. Der Admin ist generisch
genug, um Räume und Sensoren anzulegen.

### Konsequenz

- `dashboard_config.py`: `_DEFAULT_ROOMS = {}`.
- Beim ersten Start ist das Dashboard leer.
- Räume und Sensoren werden über den Admin angelegt.

---

## DEC-010 — Gateway-Heartbeat statt LoggerPi-Heartbeat

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Im LoggerPi-OtterPi gibt es eine LoggerPi-Offline-Erkennung
(`loggerpi_offline_*`). Im SmartHome gibt es keinen LoggerPi, aber ein
Gateway.

### Entscheidung

Die Offline-Erkennung wird auf das Gateway umgestellt:
`gateway_offline_*` statt `loggerpi_offline_*`. Die Texte werden angepasst
(„Gateway offline" statt „LoggerPi offline").

### Begründung

Es gibt keinen LoggerPi. Das Gateway ist die Datenquelle.

### Konsequenz

- `heartbeat.py`: `gateway_offline_warning_seconds`,
  `gateway_offline_critical_seconds`.
- `alert_engine.py`: `_check_gateway_heartbeat` statt
  `_check_loggerpi_heartbeat`.
- `config_store.py`: `gateway_offline_*` in `_validate_alarm_limits`.
- `admin.py`: „Gateway offline detection".

---

## DEC-011 — Queue/Dead-Letter entfernt

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Im LoggerPi-OtterPi gibt es `connectivity.queue` im Batch und eine
Queue-/Dead-Letter-Überwachung in der Alert-Engine.

### Entscheidung

Im SmartHome entfallen `connectivity.queue`, `_check_connectivity` und die
Queue-/Dead-Letter-Schwellenwerte in `alarm_limits.json`.

### Begründung

Es gibt keine Queue und keinen Dead-Letter. Die Daten kommen direkt an.

### Konsequenz

- `alert_engine.py`: `_check_connectivity` entfernt.
- `config_store.py`: `queue_depth_*`/`dead_letter_*` entfernt.
- `admin.py`: Queue/Dead-Letter aus Header und System-Karte entfernt.
- `dashboard.py`: Queue/Dead-Letter aus System-Karte entfernt.

---

## DEC-012 — `created_at`-Spalte in der `batches`-Tabelle

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

`created_at` steckt im JSON-Payload, nicht in einer Spalte. Ein SQL-Filter
nach `created_at` ist daher nicht möglich.

### Entscheidung

Die Tabelle `batches` bekommt eine Spalte `created_at` (TEXT) und einen
Index `idx_batches_created_at`. `store()` schreibt `created_at` beim
Insert mit. Beim Start wird eine Migration ausgeführt: Bestehende Zeilen
ohne `created_at` werden aus dem Payload nachgezogen.

`_recent_batches` filtert einheitlich per SQL nach `created_at` — für
Buttons, Default und Custom-Range.

### Begründung

- **Korrektheit:** `created_at` ist die Messzeit, `received_at` die
  Empfangszeit. Bei verspäteten Batches ist `created_at` die richtige
  Grundlage.
- **Performance:** SQL-Filter mit Index ist schneller als Python-Filter.
- **RAM:** Nur die relevanten Batches werden geladen, nicht alle `limit`.

### Konsequenz

- `otterpi_store.py`: Schema + Migration + Index + `store()` erweitert.
- `dashboard_data.py`: `_recent_batches` filtert nach `created_at`.
- Tests: `test_otterpi_store.py`, `test_dashboard_data.py` erweitert.

---

## DEC-013 — `measurements_from_packet` im WeatherHubReader

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Der `WeatherHubReader` hat `read_measurements()`, das alle bekannten
Sensoren zurückgibt. Die `SmartHomeBridge` braucht aber nur die
Measurements eines einzelnen Pakets.

> **Nachtrag (2026-12-12):** `read_measurements()` ist inzwischen entfernt.
> Es war ein Duplikat von `measurements_from_packet` und wurde nie mehr
> aufgerufen — ein Fix in der einen erreichte die andere nicht.
> `measurements_from_packet` ist der einzige Weg.

### Entscheidung

Der `WeatherHubReader` bekommt eine neue Methode
`measurements_from_packet(packet)`, die nur die Measurements eines
einzelnen Pakets liefert.

### Begründung

Die `SmartHomeBridge` verarbeitet ein Paket nach dem anderen. Sie braucht
nicht alle Sensoren, sondern nur das aktuelle Paket.

### Konsequenz

- `weatherhub.py`: `measurements_from_packet` (neu).
- `smarthome_bridge.py`: nutzt `measurements_from_packet`.
- `test_weatherhub.py`: 9 neue Tests.

---

## DEC-014 — `tzdata` als Dev-Dependency

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Windows hat keine Zeitzonen-Datenbank. `ZoneInfo("Europe/Berlin")` schlägt
fehl mit `ZoneInfoNotFoundError`.

### Entscheidung

`tzdata` wird als Dev-Dependency in `pyproject.toml` aufgenommen.

### Begründung

`tzdata` liefert die Zeitzonen-Datenbank für Windows. Ohne `tzdata`
schlagen die Tests fehl.

### Konsequenz

- `pyproject.toml`: `tzdata>=2024.1` in `[dependency-groups] dev`.
- `python -m pip install --group dev` installiert `tzdata`.

---

## DEC-015 — Pylance auf `off`

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Pylance meldet viele `reportOptionalMemberAccess`- und
`reportOptionalSubscript`-Fehler, die größtenteils False Positives sind
(z.B. `store.latest()` gibt `Optional[Batch]` zurück, aber der Test weiß,
dass es nicht `None` ist).

### Entscheidung

Pylance wird auf `off` gestellt (in `.vscode/settings.json`).

### Begründung

Ruff und pytest sind die echten Gates. Pylance ist strenger als nötig.
Die Typ-Prüfung ist ein Nice-to-have, kein Muss.

### Konsequenz

- `.vscode/settings.json`: `"python.analysis.typeCheckingMode": "off"`.
- `.vscode/settings.json`: `"python.analysis.extraPaths"` für die Imports.

---

## DEC-016 — Pfade, Config-Dir und Messages-Keys auf SmartHome umgestellt

**Status:** Accepted
**Datum:** 2026-11-17

### Kontext

Nach dem Kopieren aus LoggerPi-OtterPi waren noch mehrere Pfade und
Config-Keys auf LoggerPi-OtterPi ausgerichtet:

- `archive_batches.py` und `backup.py` verwendeten
  `/var/lib/loggerpi-otterpi/` statt `/var/lib/otterpi-smarthome/`.
- `otterpi.py` lud das Bild von `/opt/loggerpi-otterpi/otter2.png`.
- `config_store.py`, `dashboard_config.py`, `dashboard_data.py` lasen
  `OTTERPI_CONFIG_DIR` statt `SMARTHOME_CONFIG_DIR`.
- `admin.py` Messages-Tab zeigte `loggerpi_offline`, `queue_depth`,
  `dead_letter` statt `gateway_offline`.

### Entscheidung

Alle Pfade und Config-Keys werden auf SmartHome umgestellt:

- `archive_batches.py`: `DEFAULT_DATABASE`, `DEFAULT_ALERT_DATABASE`,
  `DEFAULT_ARCHIVE_DIR` → `/var/lib/otterpi-smarthome/`.
- `archive_batches.py`: Dateinamen `loggerpi-otterpi_*` →
  `otterpi-smarthome_*`.
- `backup.py`: `BACKUP_DIR` → `backups_otterpi-smarthome`, `DB_DIR` →
  `/var/lib/otterpi-smarthome`.
- `otterpi.py`: Bildpfad → `/opt/otterpi-smarthome/otter2.png`.
- `config_store.py`, `dashboard_config.py`, `dashboard_data.py`:
  `OTTERPI_CONFIG_DIR` → `SMARTHOME_CONFIG_DIR`.
- `admin.py`: Messages-Tab `loggerpi_offline`/`queue_depth`/`dead_letter`
  → `gateway_offline`.

### Begründung

Die Pfade und Keys waren Überbleibsel aus LoggerPi-OtterPi. Im SmartHome
gibt es keinen LoggerPi, keine Queue und keinen Dead-Letter. Die
Config-Keys müssen zu den Env-Variablen in `smarthome.env` passen.

### Konsequenz

- `archive_batches.py`, `backup.py`, `otterpi.py`, `config_store.py`,
  `dashboard_config.py`, `dashboard_data.py`, `admin.py` angepasst.
- Tests angepasst.
- **424 Tests grün.**

---

## DEC-017 — `install.sh` legt `config/`-Verzeichnis an

**Status:** Accepted
**Datum:** 2026-11-18

### Kontext

Beim ersten Deploy fehlte `/var/lib/otterpi-smarthome/config/`. Es wurde
erst beim ersten `save_*` durch `path.parent.mkdir(parents=True,
exist_ok=True)` in `_write_json_atomic` angelegt. Wenn das Verzeichnis
aber bereits existierte (z.B. von einem manuellen Test mit `sudo`) und
`root` gehörte, schlug `tempfile.mkstemp` mit `PermissionError` fehl.

### Entscheidung

`install.sh` legt `/var/lib/otterpi-smarthome/config/` explizit an:

```bash
install -d -o makki -g makki -m 0750 \
    /var/lib/otterpi-smarthome/config
```

### Begründung

- Das Verzeichnis gehört dann garantiert `makki:makki` mit 0750.
- Kein `PermissionError` beim ersten `save_*`.
- Kein manueller `chown` nach dem Deploy nötig.

### Konsequenz

- `deploy/smarthome/install.sh` erweitert.
- `docs/deployment/DEPLOYMENT.md` dokumentiert das Verzeichnis.

---

## DEC-018 — `_validate_rooms` erlaubt leere `rooms`

**Status:** Accepted
**Datum:** 2026-11-18

### Kontext

`_validate_rooms` in `config_store.py` verlangte ein nicht-leeres
`rooms`-Objekt:

```python
if not isinstance(rooms, dict) or not rooms:
    raise ConfigValidationError("rooms.json must contain a non-empty 'rooms' object.")
```

Da `_DEFAULT_ROOMS = {}` ist (DEC-009), schlug das erste Raum-Anlegen
über das Formular fehl (`rooms.json must contain a non-empty 'rooms'
object`).

### Entscheidung

`_validate_rooms` erlaubt leere `rooms`:

```python
if not isinstance(rooms, dict):
    raise ConfigValidationError("rooms.json must contain a 'rooms' object.")
```

### Begründung

- `_DEFAULT_ROOMS = {}` ist bewusst leer (DEC-009).
- Der erste Raum muss über das Formular angelegt werden können.
- Ein leeres `rooms`-Objekt ist ein valider Zustand (frischer Deploy).

### Konsequenz

- `config_store.py::_validate_rooms` angepasst.
- `tests/test_config_store.py` ggf. anpassen (Test für leeres `rooms`).

---

## DEC-019 — System-Metriken direkt aus `/proc` und `/sys`

**Status:** Accepted
**Datum:** 2026-11-18

### Kontext

CPU-Temperatur und Memory wurden aus dem Batch gelesen (`system`/`memory`), existieren im SmartHome-Batch aber nicht. Die Anzeige zeigte immer `0.0 °C` / `0%`.

### Entscheidung

`_system_metrics()` in `dashboard_data.py` liest die Werte direkt vom Host:
- CPU-Temperatur: `/sys/class/thermal/thermal_zone*/temp` (Milligrad)
- Memory: `/proc/meminfo` (`MemTotal`, `MemAvailable`)

Unter Windows (Tests) gibt die Funktion `None` zurück, die Anzeige zeigt „–".

### Konsequenz

- `dashboard_data.py`: `_system_metrics()` (neu).
- `dashboard.py`: `_render_overview` nutzt `_system_metrics()`.
- `_current_values` bereinigt (`cpu_temp`/`memory_used` raus).

---

## DEC-020 — `_latest_batch_for_device` für die Übersicht

**Status:** Accepted
**Datum:** 2026-11-18

### Kontext

Im SmartHome kommt jeder Sensor als eigener Batch. `_device_current`, `_device_status`, `_device_chips`, `_led_value` schauten in `batches[-1]` und fanden nur den zuletzt sendenden Sensor.

### Entscheidung

Neue Funktion `_latest_batch_for_device(batches, key)` findet den letzten Batch, der Measurements für `key` enthält. Die vier Funktionen nutzen sie statt `batches[-1]`.

### Konsequenz

- `dashboard_data.py`: `_latest_batch_for_device()` (neu).
- `_device_current`, `_device_status`, `_device_chips`, `_led_value` angepasst.
- Übersicht zeigt jetzt alle Sensoren.

---

## DEC-021 — Batch-Limits als Workaround hochgesetzt

**Status:** Accepted (Workaround)
**Datum:** 2026-11-18

### Kontext

`_recent_batches` lud max. 192 Batches (Annahme: 4/Stunde). Im SmartHome sendet jeder Sensor unabhängig (~24 Batches/Stunde bei 3 Sensoren). Die Charts waren lückenhaft.

### Entscheidung

- `_recent_batches`: `limit = 192` → `5000`.
- Detailseiten: `limit = hours * 4 + 100` → `hours * 30 + 100`.

### Konsequenz

- Charts zeigen mehr Daten.
- **Offen:** Serverseitige Aggregation (SQL `GROUP BY` Zeitfenster) für 30d+, um nicht ~20000 Pakete laden zu müssen.

---

## DEC-022 — ID04 und ID10 unterstützt

**Status:** Accepted
**Datum:** 2026-11-18

### Kontext

ID04 (Temperatur + Feuchte + Wasserkontakt) und ID10 (Tür-/Fensterkontakt) waren im Decoder vorbereitet, aber nicht im Dashboard. `read_state()` gab nur `battery_low` zurück.

### Entscheidung

- `read_state()` liefert jetzt auch `water_contact` (ID04) und `contact_open` (ID10).
- `_device_measurement_keys`, `_device_current`, `_device_status`, `_primary_measurement` behandeln ID04 wie ID03/ID0E.
- ID10 hat keine Measurements; `_device_measurement_keys` gibt `(None, None)` zurück, `_device_status` prüft nur States.
- `_latest_batch_for_device` berücksichtigt jetzt auch States (für ID10).

### Konsequenz

- ID04 zeigt Temperatur + Feuchte + Wasserkontakt-Chip.
- ID10 zeigt „–" für Temperatur (Anzeige kommt später), aber Status + Contact-Chip.
- ID07 bleibt vorerst außen vor (4 Measurements, eigene Karten-Logik nötig).

---

## DEC-023 — `DASHBOARD_DEVICE_TYPES` für Admin-Dropdown

**Status:** Accepted
**Datum:** 2026-11-18

### Kontext

Die „Add Device"-Dropdown im Admin zeigte alle Typen aus `SENSOR_SCHEMAS` — auch `weatherhub_id07`, das im Dashboard nicht funktioniert.

### Entscheidung

Neue Konstante `DASHBOARD_DEVICE_TYPES` in `sensor_schemas.py` mit den im Dashboard unterstützten Typen. `admin.py` verwendet sie für die Dropdown-Liste.

### Konsequenz

- `sensor_schemas.py`: `DASHBOARD_DEVICE_TYPES` (neu).
- `admin.py`: Dropdown nutzt `DASHBOARD_DEVICE_TYPES` statt `Object.keys(SENSOR_SCHEMAS)`.
- ID07 ist ausgeblendet, bis es im Dashboard unterstützt wird.

---

## DEC-024 — ID10 previous events, counter, heartbeat

**Status:** Accepted
**Datum:** 2026-11-18

### Kontext

ID10 liefert mehr als nur den aktuellen Kontakt-Zustand: die letzten 4 Zustandswechsel (`previous`, `previous 1`, `previous 2`, `previous 3`), `counter` und `event_transmission` (Heartbeat/Event).

### Entscheidung

- Decoder liest alle `previous`-Ereignisse.
- Reader gibt sie als States weiter (`contact_previous*_open`, `contact_previous*_since`).
- `counter` und `event_transmission` werden als States weitergegeben.
- Dashboard zeigt die Ereignisse als Tabelle (statt Chart) auf Raum- und Detailseite.
- `counter` und `event_transmission` werden als Chips angezeigt.

### Konsequenz

- ID10 zeigt jetzt: aktuellen Zustand, letzte 4 Ereignisse, Counter, Event/Heartbeat.
- **Verifiziert am 2026-11-19:** `event_transmission` ist immer `True` (auch bei Retries). Kein Heartbeat-Erkennungsmerkmal. Chip „Event" liefert keine Information.
- `previous 3` hat kein `time` (nur `sensor`), wird aber trotzdem angezeigt.

---

## DEC-025 — Gemeinsame Stale/Offline-Logik in `status.py`

**Status:** Accepted
**Datum:** 2026-11-19

### Kontext

Die Stale-Logik war in `dashboard_data.py` (`_device_status`) und `alert_engine.py` (über `validity`) doppelt und inkonsistent. Im SmartHome wird `validity="stale"` nie gesetzt (weil `measurements_from_packet` nur den aktuellen Sensor prüft).

### Entscheidung

Neue gemeinsame Funktion `check_sensor_stale()` in `status.py`. Sie prüft die Zeit seit dem letzten Paket (über `_latest_batch_for_device`). `dashboard_data.py` und `alert_engine.py` verwenden sie.

### Konsequenz

- `status.py`: `check_sensor_stale()` und `_latest_batch_for_device()` (neu).
- `dashboard_data.py`: `_device_status` verwendet `check_sensor_stale`.
- `alert_engine.py`: `_check_sensors` verwendet `check_sensor_stale`.
- ID10 ist ausgenommen (sendet nur bei Ereignissen, keine Heartbeats).

---

## DEC-026 — `stale_after_seconds` und `offline_after_seconds` in `alarm_limits.json`

**Status:** Accepted
**Datum:** 2026-11-19

### Kontext

`SMARTHOME_STALE_AFTER_SECONDS` war eine Env-Variable. Im Admin nicht konfigurierbar.

### Entscheidung

`stale_after_seconds` und `offline_after_seconds` in `alarm_limits.json` unter `system`. Im Admin unter „Alarm Limits" → „System" konfigurierbar.

### Konsequenz

- `config_store.py`: `_validate_alarm_limits` erweitert.
- `admin.py`: System-Karte um „Stale after" / „Offline after" erweitert.
- `dashboard_data.py` / `alert_engine.py`: Werte aus `alarm_limits.json` (statt Env).
- `SMARTHOME_STALE_AFTER_SECONDS` in der `.env` ist obsolet (kann entfernt werden).

---

## DEC-027 — Stale-Logik aus `weatherhub.py` entfernt

**Status:** Accepted
**Datum:** 2026-11-19

### Kontext

`weatherhub.py` hatte noch `_is_stale` und `stale_after_seconds`. Im
Produktivbetrieb wurde `validity="stale"` nie gesetzt, weil
`measurements_from_packet` nur den aktuellen Sensor prüft.

### Entscheidung

`_is_stale` und `stale_after_seconds` aus `weatherhub.py` entfernt.
`SMARTHOME_STALE_AFTER_SECONDS` aus `smarthome_observer.py` und
`smarthome.env.example` entfernt.

### Konsequenz

- `weatherhub.py` ist nur noch Adapter (keine Stale-Logik).
- Stale/Offline wird ausschließlich in `status.py` (`check_sensor_stale`)
  berechnet.
- `SMARTHOME_STALE_AFTER_SECONDS` ist obsolet.

---

## DEC-028 — ID10 sendet keine Heartbeats

**Status:** Accepted
**Datum:** 2026-11-19

### Kontext

Es war unklar, ob ID10 regelmäßig Heartbeats sendet. Die Herstellerapp
zeigt den Sensor als „stale", wenn er offline ist — was vermuten ließ,
dass der Sensor Heartbeats sendet.

### Entscheidung

Verifiziert per `tcpdump` (2 Stunden, 13 Pakete): **ID10 sendet keine
Heartbeats.** Nur bei Ereignissen (Tür auf/zu). Die Herstellerapp hat
eine reine Zeit-Logik.

### Konsequenz

- ID10 ist von `check_sensor_stale` ausgenommen (in `_device_status`),
  weil er sonst nach `stale_after_seconds` fälschlich als stale markiert
  würde.
- Die Herstellerapp markiert ID10 nach X Minuten ohne Paket als „stale",
  auch wenn die Tür zu ist. Für einen Türkontakt ist das streng genommen
  „nutzlos", aber so ist das Verhalten.

---

## DEC-029 — ID10 sendet jedes Ereignis 3x (Retry)

**Status:** Accepted
**Datum:** 2026-11-19

### Kontext

Beim `tcpdump`-Mitschnitt (2 Stunden) zeigte sich: Jedes ID10-Ereignis
wird 3x gesendet. Der `counter` bleibt gleich, der Gateway-Timestamp
ändert sich (3–4 s Abstand).

### Entscheidung

Das 3x-Retry wird **nicht** dedupliziert (noch offen). Jedes Paket
bekommt eine neue `batch_id` und `sequence`, also werden 3x dieselben
Daten gespeichert.

### Konsequenz

- 3x dasselbe Ereignis in der DB (redundant).
- Dedup ist offen (siehe Phase 7.5 in PROJECT-STATE.md).
- Dedup-Kriterium: `sensor_id` + `counter` + `contact` + `previous`
  innerhalb eines kurzen Zeitfensters (z.B. 10 s).

---

## DEC-030 — `stale_enabled` in der Alert-Engine auswerten (offen)

**Status:** Proposed
**Datum:** 2026-11-19

### Kontext

Die Checkbox „Stale alerts" in den Alarm-Limits setzt
`alarm_limits["device"][device_key]["stale_enabled"]`, wird aber in
`_check_sensors` nicht ausgewertet. Sie bewirkt derzeit nichts für die
Alarmierung.

### Entscheidung

In der Stale/Offline-Schleife in `_check_sensors`
`device_config.get(device_key, {}).get("stale_enabled", True)` prüfen
und den Stale-Alert bei `False` unterdrücken.

### Konsequenz

- `alert_engine.py`: `_check_sensors` erweitert.
- `stale_enabled: false` unterdrückt Stale-Alerts (nicht Offline-Alerts).

---

## DEC-031 — `offline` als `critical`-Variante von `stale` (offen)

**Status:** Proposed
**Datum:** 2026-11-19

### Kontext

Aktuell wird `offline` als `stale`-Alert mit `severity="warning"` und
`reason="offline"` erzeugt. `offline` ist aber kritischer als `stale`.

### Entscheidung

In der Stale/Offline-Schleife:
`severity = "critical" if sensor_state == "offline" else "warning"`.

### Konsequenz

- `alert_engine.py`: `_check_sensors` erweitert.
- `offline` → `critical`, `stale` → `warning`.
- `stale_enabled` unterdrückt nur `stale` (warning), nicht `offline`
  (critical).

---

## DEC-032 — `max_open_seconds` entfernen (offen)

**Status:** Proposed
**Datum:** 2026-11-19

### Kontext

`max_open_seconds` wird in `config_store.py` validiert (erlaubt), aber
nirgends ausgewertet — weder in `alert_engine.py` noch in `status.py`.
Es ist ein Überbleibsel aus LoggerPi-Zeiten (dort gab es `door_open` mit
`max_open_seconds`). Im SmartHome gibt es keine `door_open`-Dauer-Logik.

### Entscheidung

`max_open_seconds` aus `_validate_alarm_limits` und
`_ALLOWED_LIMIT_KEYS` entfernen.

### Konsequenz

- `config_store.py`: `_validate_alarm_limits` bereinigt.
- `_ALLOWED_LIMIT_KEYS`: `max_open_seconds` raus.

---

## DEC-033 — Per-Typ-Schwellen für Stale/Offline

**Status:** Accepted
**Datum:** 2026-11-21

### Kontext

ID10 sendet Heartbeats nur alle 6 h. Die globalen Schwellen (30 min / 12 h)
sind für ID10 zu kurz — er würde ständig als „stale" gelten. Andere Sensoren
(ID01, ID03, …) senden häufiger und brauchen die globalen Schwellen.

### Entscheidung

Neue Konstante `STALE_THRESHOLDS` in `sensor_schemas.py` mit Pro-Typ-Schwellen.
ID10: 28800 s (8 h) / 86400 s (24 h). Andere Typen: kein Eintrag → global.

Priorität in `check_devices_stale`:
1. `device.<key>.stale_after_seconds` (pro Gerät, JSON-Editor).
2. `system.id10_stale_after_seconds` (nur ID10, Admin-System-Karte).
3. `STALE_THRESHOLDS[type]` (Pro-Typ-Default).
4. `system.stale_after_seconds` (global).

### Begründung

Die Schwellen hängen vom Sendeverhalten des Typs ab, nicht vom einzelnen
Gerät. Alle ID10 teilen dieselben Schwellen — per-Gerät wäre redundant.

### Konsequenz

- `sensor_schemas.py`: `STALE_THRESHOLDS`.
- `status.py`: `check_devices_stale` nutzt die Priorität.
- `config_store.py`: `id10_stale_after_seconds` / `id10_offline_after_seconds` in `system`.
- `admin.py`: ID10-Felder in der System-Karte.

---

## DEC-034 — ID10-Alarmanlage (armed + max open)

**Status:** Accepted
**Datum:** 2026-11-21

### Kontext

`contact_open=True` löste bisher sofort einen `warning`-Alert aus. Für eine
„Alarmanlage" ist das zu laut: kurzes Durchgehen soll keinen Alert auslösen,
nur eine zu lange offene Tür.

### Entscheidung

- `contact_open`-Warning aus der Alert-Engine entfernt.
- Neue globale Config: `system.id10_armed` (bool) und
  `system.id10_max_open_seconds` (int).
- Wenn `armed=true` und `now - contact_since > max_open_seconds`:
  `critical`-Alert + roter „Alert"-Chip im Dashboard.
- Dashboard zeigt weiterhin den gelben „Contact open"-Chip (Info, kein Alert),
  gesteuert über `contact_open.enabled` in `alarm_limits.json`.

### Begründung

Eine Alarmanlage soll nur bei echten „Tür zu lange offen"-Situationen
alarmieren, nicht bei jedem Öffnen. Der gelbe Chip zeigt den Zustand
trotzdem an.

### Konsequenz

- `config_store.py`: `id10_armed` / `id10_max_open_seconds` in `system`.
- `status.py`: `check_contact_open_duration`.
- `alert_engine.py`: `contact_open`-Warning raus, Critical bei armed + Dauer.
- `dashboard_data.py`: roter Alert-Chip.
- `admin.py`: Armed-Toggle + Max-Open-Feld in der System-Karte.

---

## DEC-035 — ID10-Dedup (3× Retry → 1×)

**Status:** Accepted
**Datum:** 2026-11-21

### Kontext

ID10 sendet jedes Ereignis 3× (Retry, gleicher `counter`, 3–4 s Abstand).
Bisher wurde jedes Paket als eigener Batch gespeichert — 3× dasselbe
Ereignis in der DB.

### Entscheidung

In `smarthome_bridge.py` vor `store.store(batch)` prüfen, ob das Ereignis
ein Retry des letzten ist. Kriterium: gleicher `counter` + `contact_open` +
`contact_previous_open` + `event_transmission=True` innerhalb 10 s.
Bei Retry: Batch verwerfen.

### Begründung

Reduziert DB-Größe und Ladezeit. Der Graph (`_contact_timeline`) dedupliziert
zwar schon nach `contact_since`, aber die DB wächst trotzdem unnötig.

### Konsequenz

- `weatherhub.py`: `counter` als State (für Dedup-Kriterium).
- `smarthome_bridge.py`: `_is_duplicate` + `_last_events`-Cache.
- Nur ID10-Events, keine Heartbeats, keine anderen Sensoren.

---

## DEC-036 — `devices` als Parameter an `_check_sensors`

**Status:** Accepted
**Datum:** 2026-11-21

### Kontext

`_check_sensors` rief `get_rooms()` intern auf, um die Geräteliste zu
bekommen. In Tests lieferte `get_rooms()` gecachte Geräte aus anderen
Tests — die hatten keine Batches und wurden als „offline" markiert
(Extra-Alerts).

### Entscheidung

`_check_sensors` bekommt `devices` als Parameter. `_check` baut die Liste
aus `get_rooms()` und übergibt sie. Tests übergeben `devices` direkt.

### Begründung

Explizite Abhängigkeit statt verstecktem `get_rooms()`-Aufruf. Tests
brauchen keine `get_rooms()`-Mockerei mehr.

### Konsequenz

- `alert_engine.py`: `_check_sensors(..., devices=None)`, `_check` übergibt `devices`.
- `tests/test_alert_engine.py`: Fixture `_empty_rooms` mockt `get_rooms` auf `{}`.

---

## DEC-037 — ID10-Alarm: Nachprüfung per Timer

**Status:** Accepted
**Datum:** 2026-11-22

### Kontext

Die Alert-Engine prüft nur bei neuen Batches (via `on_id10_packet`) oder im
300-s-Intervall. Ein kurzer Tür-Zyklus (z. B. 2 s offen, 10 s zu) wird
verpasst: Bei Tür-Öffnung ist die Dauer ~0 (< `max_open`), bei
Tür-Schließen ist die Tür zu.

### Entscheidung

Wenn die Engine eine offene Tür mit Dauer < `max_open` sieht, plant sie
eine Nachprüfung nach `max_open - Dauer` Sekunden (`threading.Timer`). Der
Timer setzt `_wake`, die Engine prüft erneut. Bei geschlossener Tür oder
Dauer >= `max_open` wird der Timer abgebrochen.

Zusätzlich: Die Bridge ruft `alert_engine.notify_batch()` nur für
ID10-Pakete auf (`on_id10_packet`), nicht für alle Batches. So bleibt die
Engine bei anderen Sensoren im 300-s-Takt (Limits/States sind nicht
zeitkritisch).

### Begründung

- Der Alarm feuert exakt nach `max_open` Sekunden, unabhängig vom Intervall.
- Kurze Tür-Zyklen werden erkannt.
- Kein Overhead für andere Sensoren (kein `recent(hours=24)`-Query bei
  jedem Batch).

### Konsequenz

- `alert_engine.py`: `_schedule_id10_recheck`, `_cancel_id10_recheck`,
  `_id10_timer`.
- `smarthome_bridge.py`: `on_id10_packet`-Callback.
- `smarthome_observer.py`: `on_id10_packet=alert_engine.notify_batch`.
- Tests: `TestOnId10Packet` (2), `TestId10Recheck` (4).

---

## DEC-038 — nginx + Extern-Anbindung (smarthome.makki.route64.de)

**Status:** Accepted
**Datum:** 2026-11-23

### Kontext

OtterPi-SmartHome war bisher nur im LAN erreichbar (`http://192.168.178.100:8091/`).
Der Server lauschte auf `0.0.0.0:8091` – also auf allen Interfaces, am nginx
vorbei. Es gab keine Authentifizierung, kein TLS, keine externe Erreichbarkeit.

Der Nutzer wollte von außen auf Dashboard und Admin zugreifen können, mit
derselben Absicherung wie bei LoggerPi-OtterPi (LAN ohne Login, extern mit
Basic Auth).

### Entscheidung

1. **nginx als Reverse Proxy:** `smarthome.makki.route64.de` → `127.0.0.1:8091`.
2. **TLS-Zertifikat:** Neues Zertifikat via certbot (`webroot`-Methode, wie
   die anderen Domains). Auto-Renewal über `certbot.timer`.
3. **Basic Auth:** Separate `.htpasswd-smarthome` (nicht die gemeinsame
   `.htpasswd` von observer/blast). Eigene Credentials für Smarthome.
4. **Rate Limiting:** Drei Zonen (`zoology_smarthome_login` 3r/m,
   `zoology_smarthome_api` 60r/m, `zoology_smarthome_dashboard` 120r/m).
5. **Option C:** Dashboard **und** Admin sind extern mit Basic Auth geschützt
   (nicht nur der Admin). LAN bleibt ohne Login.
6. **`SMARTHOME_HOST=127.0.0.1`:** Der Server lauscht nur noch lokal. nginx
   ist der einzige Weg.
7. **Pi-hole DNS-Override:** `smarthome.makki.route64.de` → `192.168.178.100`
   (LAN direkt, kein CDN-Umweg).

### Begründung

- **Externer Zugriff:** Der Nutzer will seine Werte von unterwegs sehen.
- **Getrennte Credentials:** Smarthome ist privat, observer/blast sind
  dienstlich. Getrennte `.htpasswd`-Dateien verhindern, dass ein
  Credential-Leak die anderen Dienste kompromittiert.
- **Option C (alles geschützt):** Smarthome ist privat, also auch das
  Dashboard. Bei LoggerPi-OtterPi ist das Dashboard öffentlich (für
  Kollegen), beim Smarthome nicht.
- **`127.0.0.1`:** Verhindert, dass der Server am nginx vorbei erreichbar ist
  (Defense in Depth).
- **Pi-hole-Override:** LAN-Traffic geht direkt zum OtterPi, nicht über den
  CDN. Schneller und weniger fehleranfällig.

### Konsequenz

- **nginx-Config:** `/etc/nginx/sites-available/smarthome` (HTTP → HTTPS,
  Certbot-Challenge, `/admin` + `/api/admin/` + `/` mit Auth).
- **Rate-Limiting-Zonen:** `/etc/nginx/conf.d/ratelimit.conf` erweitert.
- **`.htpasswd-smarthome`:** `/etc/nginx/.htpasswd-smarthome` (SHA-512,
  eigener User).
- **`SMARTHOME_HOST=127.0.0.1`:** In `/etc/otterpi-smarthome/smarthome.env`.
- **TLS-Zertifikat:** `/etc/letsencrypt/live/smarthome.makki.route64.de/`.
- **Renewal:** `/etc/letsencrypt/renewal/smarthome.makki.route64.de.conf`
  (`authenticator = webroot`).
- **Pi-hole:** Local DNS Record `smarthome.makki.route64.de` → `192.168.178.100`.
- **Doku:** `DEPLOYMENT.md`, `PROJECT-STATE.md`, `README.md` aktualisiert.
- **Nicht im Repo:** nginx-Config, `.htpasswd-smarthome`, Pi-hole-Eintrag
  (Host-Infrastruktur, separater Deployment-Schritt).

---

## DEC-039 — Temperatur-Gradient in Smarthome-Charts

**Status:** Accepted
**Datum:** 2026-11-23

### Kontext

Die Temperatur-Charts zeigten bisher eine feste Farbe (`#fb923c`). Bei
einem Freezer, der auftaut, war der Verlauf nicht sichtbar. Der Nutzer
wollte eine temperaturabhängige Einfärbung.

### Entscheidung

1. **Farb-Skala:** -30 °C bis +50 °C, 10 Stops, linear im RGB-Raum
   interpoliert. Clamping unter -30 °C und über +50 °C.
2. **Segment-Farben:** Durchschnitt aus Start- und Endpunkt
   (`(p0 + p1) / 2`).
3. **Punkt-Farben:** Tatsächliche Temperatur am Punkt.
4. **Tooltip:** Temperatur-Farbe für das Temperature-Dataset,
   Standardfarbe für Humidity.
5. **Betroffene Charts:** Device-Tiles, Device-Detail, Average
   Temperature. Nicht: Individual Sensors, Humidity.
6. **ID10-Contact-Chart:** Slate (`#64748b`) statt Orange (`#fb923c`).

### Begründung

- **Farb-Skala:** Kompakt genug für Smarthome (kein -80 °C-Freezer),
  mit Headroom für Extremwerte (Sonne, Sommer).
- **Segment-Durchschnitt:** Glatter Übergang, keine harten Sprünge.
- **Punkt-Farbe:** Zeigt die tatsächliche Temperatur am Punkt.
- **Tooltip:** Konsistent mit der Linie.
- **Individual Sensors:** Bewusst nicht eingefärbt, weil die Sensoren
  unterschiedliche Temperaturen haben — ein Gradient würde verwirren.
- **ID10 Slate:** Neutral, kollidiert nicht mit Temperatur- oder
  Feuchte-Farben.

### Konsequenz

- `dashboard_charts.py`: `TEMPERATURE_COLOR_STOPS`,
  `_temperature_color_js()`, `segment`/`pointBackgroundColor` im
  Temperature-Dataset, `labelColor` im Tooltip.
- `dashboard.py`: `_render_climate_detail` (Average Temperature),
  `_render_contact_chart` (Slate).
- Tests: `test_dashboard_charts.py` (neu), `test_dashboard.py`
  (erweitert).
- Doku: `docs/development/TEMPERATURE-GRADIENT.md` (neu).

---

## DEC-040 — Python 3.13-Modernisierung + Refactoring

**Status:** Accepted
**Datum:** 2026-11-23

### Kontext

Das Projekt deklarierte `requires-python = ">=3.9"`, entwickelte aber auf
Python 3.13. Die 3.9-Kompatibilität war ein Workaround, der Code und Tests
aufblähte (`Optional`, `Union`, `FA102`, `per-file-ignores`). Zusätzlich
enthielt der Code noch toten LoggerPi-Code (Freezer/MEMMERT/AtmoWEB-Branches,
`POST /api/v1/batches`, `_USB_NAMES`, `_render_led_svg`, `_ALARM_LABELS`,
`connectivity`, `temperature_3`/`temperature_4`, `stale_after_seconds`).

### Entscheidung

1. **Python 3.13 als Minimum:** `requires-python = ">=3.13"`,
   `target-version = "py313"`, `FA102` und `per-file-ignores` entfernt.
2. **CI:** nur Python 3.13, `runs-on: ubuntu-latest`.
3. **Type-Annotationen:** `Optional[str]` → `str | None`,
   `Union[str, Path]` → `str | Path`.
4. **Toter Code entfernt:** `POST /api/v1/batches`, `_USB_NAMES`,
   `_render_led_svg`, `_led_value`, `_ALARM_LABELS`, `connectivity`,
   `temperature_3`/`temperature_4`, `stale_after_seconds`.
5. **WeatherHub-only:** `_device_measurement_keys`, `_current_values`,
   `_device_current`, `_device_status`, `_primary_measurement` auf
   WeatherHub-Typen reduziert.
6. **Umbenennung `otterpi.py` → `smarthome.py`:** übersprungen (nur
   Klarheit, kein funktionaler Nutzen).

### Begründung

- **Python 3.13:** Der OtterPi hat Python 3.13.5 (`/usr/bin/python3`).
  Die 3.9-Kompatibilität war ein Workaround ohne Nutzen.
- **Toter Code:** Freezer/MEMMERT/AtmoWEB gibt es im Smarthome nicht.
  Der Code war verwirrend und blähte die Tests auf.
- **WeatherHub-only:** Klarere Logik, weniger Branches.

### Konsequenz

- `pyproject.toml`, `.github/workflows/ci.yml`, `docs/development/DEVELOPMENT.md` angepasst.
- 18 Dateien: `Optional`/`Union` → `str | None`/`str | Path`.
- `otterpi.py`, `dashboard.py`, `dashboard_data.py`, `sensor_schemas.py`,
  `admin.py`, `config_store.py` bereinigt.
- Tests: 503 → 491 (12 Tests für entfernten Code gelöscht).
- **491 Tests grün.** Ruff/Format clean.

---

## DEC-041 — Serverseitige Aggregation der Dashboard-Charts

**Status:** Accepted
**Datum:** 2026-12-11

### Kontext

Die Detailseiten luden alle Batches eines Zeitraums in den RAM und
aggregierten in Python. Bei 90 d und fünf Geräten waren das bis zu 65.000
Payloads pro Request — gemessen 136 MB RSS-Peak und 108 offene
Dateideskriptoren. Bei 1 GB RAM und zwei Services war das nicht tragbar.

Ein erster Versuch auf dem Branch `backup/v0.4.0` (Tag `v0.4.0`) scheiterte
an drei Stellen: Bucket-Bildung über `%M` (gruppierte faktisch stündlich),
Mittelwert über alle Datenpunkte statt pro Sensor, und ein Connection-Leak.
Der Branch bleibt als Referenz, ist aber nicht in `main`.

### Entscheidung

1. **`device_key`-Spalte** in `batches` (Migration + Index
   `(device_key, created_at)`). Ein Batch gehört zu genau einem Gerät.
2. **Alle Datenzugriffe über `store`** — kein Render-Pfad lädt mehr eine
   Batch-Liste.
3. **`_series` und `_average_series` aggregieren in SQL.** Bucket über
   `CAST(strftime('%s', created_at) AS INTEGER) / (interval*60) * (interval*60)`.
4. **`_interval_for_hours`**: 7 min / 30 min / 1 h / 2 h / 6 h / 1 Tag.
5. **Mittelwert erst pro Sensor, dann über Sensoren.**
6. **Custom-Zeiträume** über ein explizites `(cutoff, until)`.
7. **`_recent_batches` entfernt.**
8. **`store.connection()`** als einziger Weg zur Datenbank.

### Begründung

- **RAM:** 200–410 Punkte statt bis zu 65.000 Batches. Gemessen: +76 kB pro
  90-d-Seite statt +100 MB.
- **FDs:** konstant bei 5 statt 108.
- **Skalierung:** 90 d und 365 d werden nutzbar, unabhängig von der
  Datenmenge.

### Konsequenz

- `otterpi_store.py`: `device_key`, Index, `store()` schreibt sie,
  `backfill_device_key()`, `connection()`.
- `dashboard_data.py`: `_series`, `_average_series`, `_interval_for_hours`,
  `_time_window`, `_recent_batches_for_device`, `_limit_status`,
  `_contact_timeline`, `_heartbeat_events` auf `store` umgestellt.
- `status.py`: `_latest_batch_for_device`, `check_sensor_stale`,
  `check_devices_stale` auf `store` umgestellt.
- `alert_engine.py`: kein 24-h-Batch-Laden mehr.
- `scripts/backfill_device_key.py`: einmaliger Backfill.
- Tests: 509 grün.

---

## DEC-042 — Messzeit vs. Empfangszeit

**Status:** Accepted
**Datum:** 2026-12-11, überarbeitet 2026-12-12

### Kontext

`created_at`, `measured_at` und `received_at` waren alle die Empfangszeit auf
dem OtterPi. Bei gespoolten Gateway-Paketen (Verbindungsausfall) erschienen
die Messwerte beim Reconnect statt zur Messzeit.

Der `gateway_timestamp` im Paket ist die **Messzeit** — verifiziert am
2026-12-11 durch ein Spooling-Ereignis: 21 Pakete kamen in einer Sekunde an,
ihre `gateway_timestamp`-Werte lagen über 47 Minuten verteilt. Wäre der
Zeitstempel beim Senden gesetzt worden, hätten alle 21 denselben Wert gehabt.

Die Gateway-Uhr wird vom Listener synchronisiert: `_build_gateway_response`
schickt in jeder Antwort den aktuellen OtterPi-Timestamp mit. Der
`gateway_timestamp` liegt damit in unserer Zeitbasis.

### Entscheidung

**Zwei Zeitkonzepte, keine dritte Spalte.**

| Feld | Bedeutung | Quelle |
|---|---|---|
| `created_at` (Spalte + Payload) | **Messzeit** | `packet.gateway_timestamp` |
| `measured_at` (je Measurement) | **Messzeit** | derselbe Wert |
| `received_at` (Spalte) | **Empfangszeit** | `datetime.now(UTC)` im Store |

`created_at` bekommt die Messzeit, `received_at` bleibt die Empfangszeit.
Beide Spalten existieren bereits und werden bereits getrennt geschrieben —
es braucht **keine neue Spalte, keinen Index, keine Migration**.

`measured_at` und `created_at` tragen denselben Wert, haben aber verschiedene
Zuständigkeiten: `created_at` beschreibt den Batch, `measured_at` die einzelne
Messung. Bei einem Paket pro Batch (SmartHome-Invariante) sind sie identisch.

### Zuordnung nach Zweck

| Frage | Zeitstempel |
|---|---|
| „Hat dieser **Sensor** zuletzt Daten produziert?" | Messzeit |
| „Hat das **Gateway** sich zuletzt gemeldet?" | Empfangszeit |
| Chart-Buckets, Rate-of-Change, Archivierung | Messzeit |
| Gateway-Heartbeat (`latest_received_at`) | Empfangszeit |

Sensor-Staleness gehört auf die Messzeit: Ein Sensor, der stirbt, während das
Gateway spoolt, liefert beim Reconnect nur Altbestand. Mit der Empfangszeit
wäre er maskiert („alles frisch"), mit der Messzeit fällt er auf.

### Kompromiss: Altzeilen

Zeilen von **vor dem Umstellungstag** tragen in `created_at` die Empfangszeit.
Eine Spalte, zwei Bedeutungen — bewusst akzeptiert, weil der Unterschied bei
nicht gespoolten Paketen im Millisekundenbereich liegt.

Sichtbar wird er nur bei gespoolten Paketen vor dem Umstellungstag: die stehen
dann um die Spooling-Dauer zu spät im Chart. Kein Backfill, kein Flag.

### Guard: unplausible Gateway-Zeit

Ein Gateway mit leerem RTC kann vor der ersten Synchronisation einen unsinnigen
`gateway_timestamp` senden. Die Bridge prüft gegen ein Fenster (400 Tage
zurück, 1 Tag voraus) und fällt bei Verletzung auf `now()` zurück, mit
`LOGGER.warning`.

### Konsequenz

- `smarthome_bridge.py`: `created_at` aus `packet.gateway_timestamp`.
- `weatherhub.py`: `measured_at` aus `packet.gateway_timestamp`;
  `_reception_times` entfällt.
- `dashboard_data.py`: `_recent_batches_for_device` sortiert nach
  `created_at`. Vorher lieferte es neueste zuerst, `calculate_rate_of_change`
  erwartet älteste zuerst — die Rate-of-Change-Prüfung im Dashboard feuerte
  deshalb nie.
- **Keine Änderung** an `_series`, `_average_series`, `check_sensor_stale`,
  `_heartbeat_events`, `_device_chips`, `archive_batches`: sie lesen
  `created_at` und werden durch die Bedeutungsänderung korrekt.
- `received_at` bleibt für Gateway-Heartbeat und Forensik —
  `received_at - created_at` ist die Spooling-Dauer.

---

## Offene Entscheidungen

*(derzeit keine)*