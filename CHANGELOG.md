# Changelog

Alle nennenswerten Änderungen an diesem Projekt.

Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

Die Einträge bis v0.3.0 sind aus der früheren `PROJECT-STATE.md` und den
Git-Tags übernommen. Details zu einzelnen Commits: `git log`.

> **Hinweis zur Reihenfolge:** `v0.4.0` (2026-11-26) ist ein Branch-Snapshot
> und kein Release auf `main`. `v0.3.1` (2026-12-10) ist ein Patch auf `main`
> und erscheint daher zeitlich nach `v0.4.0`. Die Liste ist chronologisch.

## [Unreleased]

### Changed

- `SequenceStore` hält den Zähler im Speicher; der Startwert kommt aus
  `BatchStore.max_sequence()`. Die Sequence-Datei entfällt — sie kostete
  einen Schreibzugriff pro Paket auf die SD-Karte und war nach einem Restore
  die einzige Quelle für den Zähler. Ging sie verloren, kollidierte jedes
  Paket mit `UNIQUE(logger_id, sequence)` und wurde stillschweigend
  verworfen.
- `SMARTHOME_SEQUENCE_FILE` entfällt aus der Konfiguration.
- **Messzeit statt Empfangszeit** (DEC-042): `created_at` im Batch und
  `measured_at` in jeder Measurement kommen jetzt aus dem
  `gateway_timestamp` des Pakets. `received_at` bleibt die Empfangszeit.
  Gespoolte Pakete erscheinen damit an der richtigen Stelle im Chart.
  Zeilen von vor dem Umstellungstag tragen in `created_at` weiterhin die
  Empfangszeit.
- `calculate_rate_of_change()` sortiert die Eingabe nach Zeit. Bisher
  lieferte eine absteigend sortierte Liste — wie sie
  `_recent_batches_for_device()` zurückgibt — einen negativen Zeitabstand
  und damit immer `None`. Die Rate-of-Change-Prüfung im Dashboard feuerte
  deshalb nie.

### Added

- `BatchStore.max_sequence()`.
- `smarthome_bridge.py` loggt `"conflict"` von `store.store()` als Warning.
  Bisher wurde der Rückgabewert verworfen — ein nicht gespeicherter Batch
  blieb unbemerkt.
- `measured_datetime()` / `measured_at_from_packet()` in `weatherhub.py`:
  Messzeit aus dem Paket mit Plausibilitätsprüfung. Ein Gateway mit leerem
  RTC kann nach einem Kaltstart einen unsinnigen Timestamp senden — dann
  fällt die Messzeit auf die Empfangszeit zurück (Warning im Log).
- `Batch.sensor_type`: Der Sensortyp steht jetzt im Payload. Die Datenbank
  ist damit selbstbeschreibend, statt den Typ aus dem `device_key` zu raten.
- `read_state()` liefert `counter` für **alle** Sensortypen, nicht nur für
  ID10. Der Zähler ist die einzige Möglichkeit, Paketverlust zu erkennen —
  springt er, hat das Gateway eine Funkübertragung verpasst. Gespeichert,
  aber noch nicht ausgewertet.

### Removed

- Toter Code im `WeatherHubReader`: `read_measurements()`,
  `gateway_timestamps`, `read_device_info()`, `_reception_times` und
  `_gateway_ips`. `read_measurements()` war ein Duplikat von
  `measurements_from_packet()` — ein Fix in der einen erreichte die andere
  nicht. `gateway_timestamps` war für die Messzeit gebaut, aber nie
  angeschlossen; die kommt jetzt pro Paket aus `measured_at_from_packet()`.
- `client_ip` aus der Kette Listener → Bridge → Reader. Es wurde nur für
  `read_device_info()` gebraucht. Im Listener bleibt es für Allowlist und
  Logging.

## [1.0.0] — 2026-12-11

Erste stabile Version.

### Was 1.0.0 kann

- **Ingestion:** WeatherHub-Gateway → TCP-Listener → Decoder → Bridge → SQLite.
- **Speicherung:** `smarthome.sqlite3` mit WAL, `device_key`, atomare Backups.
- **Dashboard:** 24 h – 365 d, Custom-Zeiträume, SQL-Aggregation (200–410
  Punkte pro Chart, unabhängig von der Datenmenge).
- **Admin:** Räume, Geräte, Limits, Notifier, Messages, Alert-Historie.
- **Alerts:** Dedup, Quiet Hours, ID10-Alarmanlage, Gateway-Heartbeat.
- **Betrieb:** systemd, nginx + TLS, Archiv- und Backup-Timer.
- **Tests:** 519, alle grün.

### Fixed

- `dashboard_data.py`: Der ID10-Kontakt-Chart filtert jetzt auf
  `contact_since` (Messzeit) statt `created_at` (Empfangszeit). Die X-Achse
  dehnte sich bisher über den gewählten Zeitraum hinaus — bei 24 h, 48 h und
  7 d wurde immer dieselbe Spanne angezeigt. Zusätzlich wird der Zustand am
  Anfang des Zeitraums geladen: Eine seit Tagen offene Tür zeigt jetzt eine
  durchgehende Linie statt eines leeren Charts.

### Bekannte Einschränkungen

- **Messzeit vs. Empfangszeit** (DEC-042): `created_at` ist die Empfangszeit.
  Bei gespoolten Gateway-Paketen erscheinen die Messwerte beim Reconnect statt
  zur Messzeit. Der Gateway-Timestamp ist die Messzeit (verifiziert am
  2026-12-11), wird aber nicht gespeichert. Lösung für 1.1.0.
- **Tages-Buckets sind UTC-Tage:** Bei 365 d und langen Custom-Zeiträumen
  läuft der „Tag" von 01:00 bis 00:59 (Winter).
- **`HTTPServer` single-threaded:** Ein langsamer Render blockiert Dashboard
  und Admin. Durch die Aggregation sind Renders ~100 ms.

## [0.4.8] — 2026-12-11

### Added

- `dashboard.py` / `dashboard_charts.py`: Der ID10-Kontakt-Chart hat zwei
  Ansichten. Bis 7 Tage: Step-Chart, zeitproportional. Ab 14 Tagen:
  Balken-Chart mit Öffnungen pro Tag. Bei langen Zeiträumen wäre der
  Step-Chart visuell unbrauchbar (tausende Punkte auf 1200 Pixel).

### Fixed

- `archive_batches.py`: Archiv-Dateien werden nach `.tmp` geschrieben und
  erst bei Erfolg umbenannt. Eine halbe `.gz` nach einem Abbruch blockiert
  nicht mehr den Monat.
- `backup.py`: Das Archiv-Verzeichnis wird auf den NAS kopiert. Bisher lag
  es nur auf der SD-Karte — nach der Archivierung die einzige Kopie.
- `dashboard_charts.py`: Der ID10-Tooltip nutzt dasselbe Format wie die
  anderen Charts (`📅 Date: today` / `⏰ Time: 14:32`), inklusive
  `usePointStyle`, `boxWidth`/`boxHeight` und `labelColor`.

### Changed

- `backup.py`: Kopiert nur neue Archiv-Dateien (Größenvergleich), keine
  Rotation. Das Archiv ist die Langzeitkopie.
- `deploy/smarthome/smarthome-archive-batches.timer`: 03:00 → 03:15
  (Abstand zum Backup um 03:35).

## [0.4.7] — 2026-12-11

### Fixed

- `dashboard.py`: Der ID10-Kontakt-Chart respektiert jetzt den gewählten
  Zeitraum. `_contact_timeline` hatte keinen Zeitfilter und zeigte immer
  die letzten 2000 Ereignisse.

### Changed

- `dashboard.py`: Der ID10-Kontakt-Chart nutzt eine zeitproportionale
  X-Achse. Die Breite einer Stufe entspricht der tatsächlichen
  Öffnungsdauer; ein offener Kontakt am Ende wird bis „jetzt" verlängert.
- `deploy/smarthome/smarthome-backup.timer`: 03:30 → 03:35, um Kollisionen
  mit dem LoggerPi-Backup zu vermeiden.

### Docs

- `ROADMAP.md`: `store.connection()` als erledigt markiert; Archiv-Backup
  und Archiv-tmp+rename in den Backlog.
- `PROJECT-STATE.md`: „Bekannte Einschränkungen" statt der veralteten
  0.4.x-Notiz.

## [0.4.6] — 2026-12-11

### Fixed

- `admin.py`: Raum-Dropdown, Formularfelder (Raumname, Icon, Gerätename,
  Message-Werte, Notification-URL/Topic/Token) und das Rule-Label im
  Archiv escaped. Ein `"` im Wert beendete das `value`-Attribut vorzeitig.

## [0.4.5] — 2026-12-11

### Fixed

- `admin.py`: `renderAlertRow` escaped `deviceLabel`, `ruleLabel` und
  `alert.message`. Ein `<` in einem Raum- oder Gerätenamen ließ die
  Raum-/Sensor-Spalte der Alert-Tabelle leer — der Tooltip zeigte den
  Wert weiterhin, weil Attribute nicht als HTML geparst werden.
- `admin.py`: Raum-Dropdown, Formularfelder (Raumname, Icon, Gerätename,
  Message-Werte, Notification-URL/Topic/Token) und das Rule-Label im
  Archiv escaped.

## [0.4.4] — 2026-12-11

### Fixed

- `dashboard.py`: Raumname, Raumicon und Gerätename werden mit `html.escape`
  ausgegeben. Ein `<` in einem Namen zerlegte bisher die Kachel — der Name
  fehlte im Dashboard.
- `dashboard.py`: Gerätename für HTML (`name_html`) und Chart-JS (`name`)
  getrennt — Chart.js zeichnet auf Canvas und dekodiert keine Entities.

## [0.4.3] — 2026-12-11

### Fixed

- `backup.py`: Der SQL-Dump wird nach `.tmp` geschrieben und erst bei Erfolg
  umbenannt. Ein abgebrochener Lauf hinterlässt kein halbfertiges Backup
  mehr, das die Rotation für gültig hält.
- `admin.py`: `json.dumps` in `<textarea>` und `<script>` wird escaped
  (`html.escape` bzw. `</` → `<\/`). Ein `<` in einem Raum- oder Gerätenamen
  zerlegt die Admin-Seite nicht mehr.
- `admin.py`: `escapeHtml()` im JavaScript für `innerHTML` mit Werten aus
  der Config.

### Changed

- `BatchStore.connection()` ist öffentlich; `dashboard_data.py` und
  `status.py` nutzen sie statt eigener `closing(sqlite3.connect(...))`.
  Ein Weg zur Datenbank statt zwei.

### Docs

- `DECISIONS.md`: DEC-041 (serverseitige Aggregation) nachgezogen — lag nur
  auf dem Branch `backup/v0.4.0`.
- `LESSONS-LEARNED.md`: HTML-Escaping und atomare Backups ergänzt.
- `ROADMAP.md`: CSRF-Schutz, Datums-Validierung und das ungenutzte
  `token`-Attribut in den Backlog.

## [0.4.2] — 2026-12-11

### Added

- `device_key`-Spalte in `batches` (Migration + Index
  `(device_key, created_at)`). `BatchStore.store()` schreibt sie;
  `scripts/backfill_device_key.py` zieht bestehende Zeilen nach (idempotent,
  in Batches).
- `_interval_for_hours()`: Aggregations-Intervall je Zeitraum
  (7 min / 30 min / 1 h / 2 h / 6 h / 1 Tag).

### Changed

- `_series()` aggregiert in SQL statt in Python. Bucket über `created_at` in
  Epoch-Sekunden — damit funktionieren auch 6 h und 1 Tag (in 0.4.0 wurde
  über `%M` gruppiert und faktisch stündlich aggregiert).
- `_average_series()` (vormals `_calculate_average_series`) aggregiert in SQL:
  erst pro Sensor und Bucket, dann über die Sensoren. Verhindert, dass ein
  Sensor mit kürzerem Sendetakt den Mittelwert dominiert.
- Custom-Zeiträume laufen über ein explizites `(cutoff, until)` statt über
  `now - hours`.
- `_current_values`, `_room_climate`, `_device_current`, `_device_status`,
  `_device_chips`, `_limit_status`, `_contact_timeline` und `_heartbeat_events`
  arbeiten mit Einzelzeilen bzw. begrenzten Abfragen statt mit einer
  Batch-Liste.
- `status.py`: `check_sensor_stale` und `check_devices_stale` nehmen den
  `BatchStore` statt einer Batch-Liste.
- `alert_engine.py` lädt keine 24-h-Batches mehr für die Stale-Prüfung.

### Removed

- `_recent_batches`, `_latest_batch`, `_batch_limit` und `_MAX_BATCHES`.
  Kein Seitenaufruf lädt mehr eine Batch-Liste; der RAM-Peak ist damit
  unabhängig von der Datenmenge.

### Fixed

- `status.py`: `_latest_batch_for_device` nutzt jetzt `contextlib.closing`.
  `with sqlite3.connect(...)` schließt die Verbindung nicht — bei jedem
  Seitenaufruf blieben Verbindungen mit eigenem Page-Cache liegen
  (gemessen: 108 FDs, 136 MB RSS nach der 90-d-Seite).

### Docs

- `v0.3.1` in der ROADMAP als abgeschlossen markiert.
- „Stand"-Datumszeilen aus `PROJECT-STATE.md`, `ROADMAP.md`, `DEPLOYMENT.md`
  und `TEMPERATURE-GRADIENT.md` entfernt — sie veralten still. Die Zeitleiste
  steht im CHANGELOG und in `git log`.
- `docs/development/LESSONS-LEARNED.md` angelegt (Prüfliste für den
  LoggerPi-OtterPi-Umbau).
- `docs/ROADMAP.md`: Abschnitt „Ideen (nicht geplant)" mit dem
  Remote-Pi-Konzept.

## [0.3.1] — 2026-12-10

### Fixed

- Reflected XSS im Custom-Datumsformular der Raumklima-Seite: `start_date`
  und `end_date` werden jetzt mit `html.escape()` ausgegeben.
- Custom-Zeitraum lud ohne Obergrenze. Jetzt `LIMIT` im SQL plus Deckel über
  `_batch_limit()` (90-d-Preset).
- SQLite-Verbindungen wurden nicht geschlossen: `with sqlite3.connect(...)`
  committet nur, es schließt nicht. `_connect()` ist jetzt ein Contextmanager
  mit `commit`/`rollback`/`close`.

### Changed

- `PRAGMA journal_mode=WAL` nur noch einmal in `_initialize()` — der Modus ist
  persistent in der DB-Datei. `PRAGMA synchronous=NORMAL` bleibt pro Verbindung.
- Version wird nur noch in `pyproject.toml` gepflegt. `dashboard_constants.VERSION`
  liest die vom Deploy geschriebene Datei `/opt/otterpi-smarthome/VERSION`
  (leer, wenn die Datei fehlt). `__version__` in `__init__.py` entfernt
  (ungenutzt).
- `install.sh` bricht ab, wenn die Version nicht aus `pyproject.toml` gelesen
  werden kann.

### Docs

- `docs/ROADMAP.md` und `CHANGELOG.md` angelegt.
- `docs/PROJECT-STATE.md` auf aktuellen Stand gebracht (Historie → CHANGELOG,
  Fahrplan → ROADMAP).
- Testzahlen aus `README.md`, `DEVELOPMENT.md` und `TEMPERATURE-GRADIENT.md`
  entfernt; sie stehen nur noch in `PROJECT-STATE.md`.
- Versionsnummern aus der Doku entfernt.
- `DECISIONS.md`: „Offene Entscheidungen" auf den tatsächlichen Stand gebracht
  (DEC-042 statt beantworteter Fragen).

## [0.4.0] — 2026-11-26 (Branch `backup/v0.4.0`, nicht auf `main`)

### Added

- Serverseitige Aggregation der Dashboard-Charts (SQL statt Python-Liste).
- `device_key`-Spalte in `batches` (Migration + Index).

### Fixed

- ID10: `device_key` wird auch für Pakete ohne Measurements gesetzt.
- `contact_timeline` aggregiert in SQL.

**Status:** Branch-Snapshot. Wird durch die 0.4.x-Planung in
[ROADMAP.md](docs/ROADMAP.md) ersetzt.

## [0.3.0] — 2026-11-25

### Changed

- Python 3.13 als Minimum (`requires-python = ">=3.13"`,
  `target-version = "py313"`).
- `Optional`/`Union` → `str | None`/`str | Path`.

### Removed

- Toter LoggerPi-Code: `POST /api/v1/batches`, `_USB_NAMES`, `_render_led_svg`,
  `_led_value`, `_ALARM_LABELS`, `connectivity`, `temperature_3`/`temperature_4`.

## [0.2.2] — 2026-11-24

### Added

- Temperatur-Gradient in den Charts (-30 °C bis +50 °C), DEC-039. Betroffen:
  Device-Tiles, Device-Detail, Average Temperature.
- `docs/development/TEMPERATURE-GRADIENT.md`.

## [0.2.1] — 2026-11-23

### Added

- nginx-Reverse-Proxy für `smarthome.makki.route64.de` mit TLS (certbot) und
  Basic Auth, Rate Limiting, Pi-hole-DNS-Override.

### Fixed

- ID10-Alarmanlage feuert zuverlässig: Die Engine wird bei ID10-Paketen sofort
  geweckt (`on_id10_packet`), bei offener Tür mit Dauer < `max_open` wird eine
  Nachprüfung per `threading.Timer` geplant.

## [0.2.0] — 2026-11-22

### Added

- ID10: eigene Karte, Heartbeat-Tabelle, Step-Chart, Alarmanlage
  (`id10_armed` + `id10_max_open_seconds`).
- `stale_enabled` pro Sensor, `offline` als `critical`-Variante von `stale`.
- Per-Typ-Schwellen für Stale/Offline (`STALE_THRESHOLDS`).

### Fixed

- ID10-Dedup: Retries (gleicher `counter` + Kontakt + `event_transmission`
  innerhalb 10 s) werden verworfen.
- `contact_open`-Warning entfernt — nur die Alarmanlage eskaliert.

## [0.1.7] — 2026-11-19

### Changed

- Stale-Logik aus `weatherhub.py` entfernt; der Reader ist nur noch Adapter.
- `SMARTHOME_STALE_AFTER_SECONDS` entfernt.

## [0.1.6] — 2026-11-19

### Added

- `status.py`: gemeinsame Stale/Offline-Logik (`check_sensor_stale`).
- `stale_after_seconds` und `offline_after_seconds` in `alarm_limits.json`,
  einstellbar im Admin.

## [0.1.5] — 2026-11-18

### Fixed

- ID10: kumulative `elapsed`-Berechnung für `previous`-Ereignisse.

## [0.1.4] — 2026-11-18

### Added

- ID04 (Temperatur, Feuchte, Wasserkontakt) und ID10 (Tür-/Fensterkontakt).
- `DASHBOARD_DEVICE_TYPES` für das Admin-Dropdown.

### Fixed

- `weatherhub_id02` zeigt eine reine Temperatur-Karte.

## [0.1.3] — 2026-11-18

### Fixed

- `backup.py`: DB-Name `smarthome.sqlite3`, Env-Variable angepasst.
- System-Metriken direkt aus `/sys` und `/proc`.
- `_latest_batch_for_device()`: Übersicht und Raumklima zeigen alle Sensoren.
- `notifier.py`: Fallback auf `recipients`, wenn `routing.<severity>` leer ist.

## [0.1.2] — 2026-11-18

### Added

- Deploy auf dem OtterPi, Gateway zeigt auf `192.168.178.100:3779`.

### Fixed

- `config/`-Verzeichnis wird von `install.sh` angelegt (sonst `PermissionError`).
- `smarthome_bridge.py` schreibt auch `states` (z. B. `battery_low`).
- `otterpi_store.py`: `created_at`-Spalte + Migration + Index.

## [0.1.1] — 2026-11-18

### Fixed

- Pfade von `loggerpi-otterpi` auf `otterpi-smarthome` umgestellt
  (`archive_batches.py`, `backup.py`, `otterpi.py`, `config_store.py`,
  `dashboard_config.py`, `dashboard_data.py`, `admin.py`).

### Docs

- Roadmap in `PROJECT-STATE.md` ergänzt.
- CI-Runner auf `ubuntu-22.04` festgelegt.

## [0.1.0] — 2026-11-18

### Added

- Erstes eigenständiges Release: eigenes Repo, Package `otterpi_smarthome`,
  `sequence_store.py`, `smarthome_bridge.py`, `smarthome_observer.py`,
  Deploy-Skripte, `README.md`.