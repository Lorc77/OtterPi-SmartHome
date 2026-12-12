# OtterPi-SmartHome — Projektstatus

**Projekt:** OtterPi-SmartHome
**Rolle:** Privates, unabhängiges SmartHome-Monitoring auf dem OtterPi
**Abgrenzung:** Läuft parallel zu `loggerpi-otterpi` (dienstlich). Keine
gemeinsame Datenbank, kein gemeinsamer Service, kein gemeinsames Dashboard.

> Was sich geändert hat: [CHANGELOG](../CHANGELOG.md)
> Was als Nächstes kommt: [ROADMAP](ROADMAP.md)
> Warum es so ist: [DECISIONS](development/DECISIONS.md)

---

## 1. Ziel

Ein eigenständiger Service, der WeatherHub-Sensoren über ein eigenes Gateway
direkt empfängt, speichert, visualisiert und alarmiert — unabhängig vom
dienstlichen LoggerPi-OtterPi.

---

## 2. Architektur

```text
WeatherHub-Gateway (192.168.178.x)
    ↓
HTTP PUT (binär)
    ↓
OtterPi-SmartHome (192.168.178.100:3779)
    ↓
WeatherHubGatewayListener
    ├── Cloud-Forward → www.data199.com (optional)
    └── Callback → SmartHomeBridge
    ↓
WeatherHubGatewayDecoder
    ↓
WeatherHubReader
    ↓
SmartHomeBridge (Packet → Batch → Store)
    ↓
BatchStore → smarthome.sqlite3
    ↓
Dashboard + Admin (Port 8091)
```

**Zwei getrennte Services auf dem OtterPi:**

| Service | Port | Datenbank | Zweck |
|---|---:|---|---|
| `otterpi.observer.service` | 8090 | `batches.sqlite3` | Dienstlich (LoggerPi) |
| `smarthome.observer.service` | 8091 | `smarthome.sqlite3` | Privat (SmartHome) |

---

## 3. Entscheidungen

Die vollständige Liste steht in [DECISIONS.md](development/DECISIONS.md)
(DEC-001 bis DEC-041). Die tragenden Entscheidungen:

| Thema | Entscheidung |
|---|---|
| Trennung | Eigenes Projekt, parallel zu `loggerpi-otterpi` (DEC-001) |
| Netz | Gateway im selben LAN, direkt an `192.168.178.100:3779` (DEC-002) |
| Cloud | Cloud-Forward an `www.data199.com` aktiv (DEC-003) |
| Datenmodell | Kein Queue/Delivery/Retry — Paket → Batch → Store (DEC-004) |
| Package | `loggerpi_otterpi` → `otterpi_smarthome` (DEC-005) |
| Sequence | Persistente Sequence pro Logger (DEC-006) |
| UI | Texte englisch (DEC-007) |
| Deinstallation | Im `update.sh` integriert (DEC-008) |
| Ports | 8091 HTTP, 3779 WeatherHub-Listener |
| Verzeichnisse | `/opt/otterpi-smarthome`, `/var/lib/otterpi-smarthome` |

---

## 4. Aktueller Stand

**Tests:** 519, alle grün. Ruff/Format clean.
**Deployt:** `smarthome.observer.service` auf dem OtterPi.

Was läuft:

- WeatherHub-Gateway sendet an `192.168.178.100:3779`.
- Dashboard: `http://192.168.178.100:8091/`
- Admin: `http://192.168.178.100:8091/admin`
- Extern: `https://smarthome.makki.route64.de` (Basic Auth, TLS)
- Archivierung und NAS-Backup per systemd-Timer.

### Zeitstempel

| Zeit | Was sie ist | Wo | Verwendung |
|---|---|---|---|
| `gateway_ts` | **Messzeit** (aus dem Paket) | neue Spalte (1.1.0) | Bucketing, Filter |
| `created_at` | **Empfangszeit** (OtterPi) | Spalte `created_at` | Stale-Check, „Last Update" |
| `measured_at` | Empfangszeit — **irreführend benannt** | Payload | ungenutzt, deprecated |
| `received_at` | Empfangszeit — redundant | Spalte `received_at` | `latest_received_at()` |

**Verifiziert am 2026-12-11:** Bei einem Spooling-Ereignis kamen 21 Pakete in
einer Sekunde an, ihre `gateway_timestamp`-Werte lagen über 47 Minuten
verteilt. Der Gateway-Timestamp ist also die Messzeit, nicht die Sendezeit.

Bekannte Einschränkungen:

- **Messzeit vs. Empfangszeit** (DEC-042): `created_at` ist die Empfangszeit.
  Bei gespoolten Gateway-Paketen erscheinen die Messwerte beim Reconnect statt
  zur Messzeit. Der Gateway-Timestamp enthält die Messzeit, wird aber noch
  nicht gespeichert. Lösung in 1.1.0.
- **Tages-Buckets sind UTC-Tage**: Bei 365 d und langen Custom-Zeiträumen
  läuft der „Tag" von 01:00 bis 00:59 (Winter) bzw. 02:00 bis 01:59 (Sommer).
- **`HTTPServer` single-threaded**: Ein langsamer Render blockiert Dashboard
  und Admin. Durch die Aggregation sind Renders ~100 ms — das Risiko ist
  gering, aber strukturell vorhanden.

---

## 5. Konfiguration

| Frage | Antwort |
|---|---|
| Sensoren | ID01 produktiv; ID03/ID0E/ID10 vorbereitet |
| Räume | 3, konfiguriert über den Admin |
| Alarm-Regeln | Limits und States über den Admin |
| Notifier | ntfy + E-Mail (Gmail) |
| Gateway-Allowlist | `192.168.178.31` |
| Eigene Alert-Engine | Ja, für SmartHome-Sensoren |
| Eigene Archivierung | Ja, gleicher Timer-Mechanismus |
| LoggerPi-Daten im Dashboard | Nein, zwei getrennte Dashboards |

---

## 6. Sensor-Erkenntnisse (verifiziert)

### ID10 — Tür-/Fensterkontakt

**Verifiziert am 2026-11-20/21 per `tcpdump` (26 Stunden, 14 Pakete):**

- **ID10 sendet Heartbeats alle 6 Stunden.** Verifiziert: 18:44 → 00:42,
  exakt 6 h Abstand.
- **`event_transmission=True` = Event, `False` = Heartbeat.** Bit 6 im Status.
- **Jedes Ereignis wird 3x gesendet** (Retry). Der `counter` bleibt dabei
  gleich, der Gateway-Timestamp ändert sich (3–4 s Abstand).
- **`time_unit` wird automatisch gewählt** — abhängig von der Zeit seit dem
  letzten Ereignis, nicht vom Pakettyp: 3 (Sekunden) bei < 2,3 h (verifiziert
  bei Events), 2 (Minuten) bei < 5,7 Tagen (verifiziert bei 6 h und 12 h),
  1 (Stunden) bei < 341 Tagen (vermutet), 0 (Tage) bei > 341 Tagen (vermutet).
  Gilt für Events **und** Heartbeats.
- **`elapsed_value` im Heartbeat** = Zeit seit dem letzten **Ereignis** (nicht
  seit dem letzten Heartbeat). Wächst mit jedem Heartbeat weiter, solange kein
  Ereignis dazwischen liegt.
- **Heartbeat-Timer wird durch jedes Ereignis zurückgesetzt.** Wenn regelmäßig
  Events kommen (< 6 h Abstand), wird kein Heartbeat ausgelöst.
- **`time_unit=3` (Sekunden) ist bei Heartbeats unmöglich**, weil der Heartbeat
  frühestens 6 h nach dem letzten Ereignis kommt (6 h = 21600 s > 8191 s).
- **`elapsed_value` (13 Bit, max. 8191)** = Zeit seit dem letzten Ereignis.
  Bei Heartbeats in Minuten, bei Ereignissen in Sekunden.
- **`previous 3` hat kein `time`** (nur `open`), wird aber angezeigt.
- **Die Herstellerapp hat eine reine Zeit-Logik.** Da ID10 alle 6 h Heartbeats
  sendet, ist das sinnvoll.

**Konsequenz für die Stale-Logik:** ID10 ist in `check_sensor_stale`
aufgenommen. Schwellen: `stale_after_seconds` 8 h, `offline_after_seconds` 24 h.

**Konsequenz für die DB:** 3x dasselbe Ereignis wird 3x gespeichert
(verschiedene `batch_id`/`sequence`). Dedup erfolgt in `smarthome_bridge.py`.

### ID01, ID02, ID03, ID04, ID0E

- Senden regelmäßig (Heartbeats), verifiziert.
- `battery_low` und `counter` werden als States geliefert.
- ID04: `water_contact` wird als State geliefert (seit v0.1.4).

### ID07

- Wird dekodiert, aber im Dashboard nicht unterstützt (4 Measurements, eigene
  Karten-Logik nötig). Siehe [ROADMAP](ROADMAP.md).

---

## 7. Dateien

| Datei | Zweck |
|---|---|
| `smarthome_observer.py` | Prozess-Einstiegspunkt |
| `weatherhub_gateway_listener.py` | TCP-Listener (Port 3779) |
| `weatherhub_gateway_decoder.py` | Binär-Payload → Pakete |
| `weatherhub.py` | Paket → Measurements/States |
| `smarthome_bridge.py` | Paket → Batch → Store |
| `sequence_store.py` | Sequence-Zähler (im Speicher, Seed aus der DB) |
| `otterpi_store.py` | BatchStore (SQLite) |
| `otterpi.py` | HTTP-Server (Dashboard + Admin) |
| `dashboard.py` | Dashboard-Rendering |
| `dashboard_data.py` | Datenfunktionen |
| `dashboard_charts.py` | Chart-JS |
| `dashboard_config.py` | Raum-/Gerätekonfiguration |
| `dashboard_constants.py` | Konstanten, Version |
| `admin.py` | Admin-UI |
| `config_store.py` | JSON-Config-Verwaltung |
| `alert_engine.py` | Alert-Engine |
| `alert_store.py` | Alert-SQLite |
| `notifier.py` | E-Mail, ntfy, Webhook |
| `status.py` | Stale/Offline/Limits |
| `heartbeat.py` | Gateway-Heartbeat |
| `sensor_schemas.py` | Schema pro Sensor-Typ |
| `archive_batches.py` | Archivierung |
| `backup.py` | NAS-Backup |
| `model/batch.py`, `model/measurement.py` | Datenmodelle |

---

## 8. Testing

### Unit-Tests

- `test_smarthome_bridge.py`: Packet → Batch → Store.
- `test_sequence_store.py`: Sequence-Zähler (Seed, Inkrement).
- `test_weatherhub.py`: `measurements_from_packet`.
- `test_otterpi_store.py`: Store, Migration, Verbindungs-Handling.

### Integration

- Gateway → Listener → Bridge → Store.
- Dashboard zeigt SmartHome-Sensoren.
- Admin speichert Config.

### Manuell

- Gateway sendet an `192.168.178.100:3779`.
- Dashboard zeigt Daten.
- Cloud-Forward funktioniert.

---

## 9. Deployment

Kurzfassung. Details: [DEPLOYMENT.md](deployment/DEPLOYMENT.md).

```bash
sudo /usr/local/sbin/otterpi-smarthome-update smarthome
```

Verifikation:

```bash
systemctl status smarthome.observer.service --no-pager
journalctl -u smarthome.observer.service -n 50 --no-pager
cat /opt/otterpi-smarthome/DEPLOYED_VERSION
ls -la /var/lib/otterpi-smarthome/
```

---

## 10. Dokumentationslandkarte

| Datei | Beantwortet |
|---|---|
| [README](../README.md) | Was ist das, wie starte ich es? |
| [CHANGELOG](../CHANGELOG.md) | Was hat sich wann geändert? |
| [ROADMAP](ROADMAP.md) | Was kommt als Nächstes? |
| [PROJECT-STATE](PROJECT-STATE.md) | Wo steht es jetzt? |
| [DECISIONS](development/DECISIONS.md) | Warum ist es so? |
| [DEVELOPMENT](development/DEVELOPMENT.md) | Wie entwickle ich? |
| [DEPLOYMENT](deployment/DEPLOYMENT.md) | Wie deploye ich? |
| [weatherhub](weatherhub.md) | Wie funktioniert das Protokoll? |
| [TEMPERATURE-GRADIENT](development/TEMPERATURE-GRADIENT.md) | Wie funktioniert die Farbgebung? |