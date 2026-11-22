# WeatherHub-Gateway — Protokoll und Integration

## Zweck

Dieses Dokument beschreibt das WeatherHub-Gateway-Protokoll und die
Integration in OtterPi-SmartHome.

---

## 1. Überblick

Die WeatherHub-Sensoren senden per Funk an ein MOBILE-ALERTS-Gateway.
Normalerweise überträgt das Gateway die Daten an die TFA-Cloud
(`www.data199.com`).

Im SmartHome wird das Gateway in den **Proxymodus** versetzt. Es sendet
seine Daten per HTTP PUT an den OtterPi (Port 3779). Der
`WeatherHubGatewayListener` empfängt die Daten, dekodiert sie und übergibt
sie an die `SmartHomeBridge`.

```text
WeatherHub-Sensor
    ↓ (Funk)
WeatherHub-Gateway (192.168.178.x)
    ↓ (HTTP PUT, binär)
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
SmartHomeBridge
    ↓
BatchStore → smarthome.sqlite3
```

---

## 2. Gateway-Payload

Das Gateway sendet binäre Payloads per HTTP PUT. Ein Payload besteht aus
einem oder mehreren 64-Byte-Paketen.

### Boot-Paket (15 Byte)

Ein 15-Byte-Paket ist ein Boot-/Control-Paket. Es enthält keine
Sensordaten und wird von der `SmartHomeBridge` ignoriert.

### Sensor-Paket (64 Byte)

Ein 64-Byte-Paket enthält:

| Offset | Länge | Bedeutung |
|---:|---:|---|
| 0 | 1 | Package-Header (Sensor-Typ-spezifisch) |
| 1–4 | 4 | Gateway-Timestamp (Big-Endian) |
| 5 | 1 | Packet-Length |
| 6–11 | 6 | Sensor-ID (Hex) |
| 12–… | n | Payload (Sensor-Typ-spezifisch) |
| 63 | 1 | CRC (Summe der ersten 63 Bytes & 0x7F) |

### CRC

Der CRC ist die Summe der ersten 63 Bytes, maskiert mit `0x7F`. Bei
einem CRC-Fehler wird das Paket verworfen (mit Logging).

---

## 3. Sensor-Typen

Der Decoder unterstützt folgende Sensor-Familien:

| Typ | Name | Header | Packet-Length | Payload-Length |
|---|---:|---:|---:|---:|
| `0x01` | ID01 | `0xD2` | `0x16` | 10 |
| `0x02` | ID02 | `0xCE` | `0x12` | 6 |
| `0x03` | ID03 | `0xD2` | `0x16` | 10 |
| `0x04` | ID04 | `0xD4` | `0x18` | 12 |
| `0x07` | ID07 | `0xDA` | `0x1E` | 18 |
| `0x0E` | ID0E | `0xD8` | `0x1C` | 16 |
| `0x10` | ID10 | `0xD3` | `0x17` | 11 |

Andere Sensor-Typen werden dekodiert, aber nicht in die
Measurement-Pipeline übernommen.

---

## 4. Sensor-Familien im Detail

### ID01 — Temperatursensor (2 Kanäle)

- **Measurements:** `temperature_1`, `temperature_2` (celsius)
- **States:** `battery_low` (bool)
- **Payload:** Status (2 Byte), Temp1 (2 Byte), Temp2 (2 Byte)

### ID02 — Temperatursensor (1 Kanal)

- **Measurements:** `temperature` (celsius)
- **States:** `battery_low` (bool)
- **Payload:** Status (2 Byte), Temp (2 Byte)

### ID03 — Temperatur + Feuchte

- **Measurements:** `temperature` (celsius), `humidity` (percent)
- **States:** `battery_low` (bool)
- **Payload:** Status (2 Byte), Temp (2 Byte), Humidity (2 Byte)

### ID04 — Temperatur + Feuchte + Wasserkontakt

- **Measurements:** `temperature` (celsius), `humidity` (percent)
- **States:** `battery_low` (bool), `water_contact` (bool)
- **Payload:** Status (2 Byte), Temp (2 Byte), Humidity (2 Byte),
  Water-Contact (1 Byte)

**Hinweis:** `water_contact` wird als State verarbeitet (seit v0.1.4).

### ID07 — Innen-/Außensensor

- **Measurements:** `temperature_indoor`, `humidity_indoor`,
  `temperature_outdoor`, `humidity_outdoor`
- **States:** `battery_low` (bool)
- **Payload:** Status (2 Byte), Temp-Indoor (2 Byte), Humidity-Indoor
  (2 Byte), Temp-Outdoor (2 Byte), Humidity-Outdoor (2 Byte)

### ID0E — Temperatur + Feuchte (dezimal)

- **Measurements:** `temperature` (celsius), `humidity` (percent)
- **States:** `battery_low` (bool)
- **Payload:** Status (2 Byte), Temp (2 Byte), Humidity (2 Byte, dezimal)

### ID10 — Tür-/Fensterkontakt

- **Measurements:** keine
- **States:** `battery_low` (bool), `contact_open` (bool),
  `contact_previous*_open` (bool), `contact_*_since` (Unix-Timestamp)
- **Payload:** Status (2 Byte), Contact current (2 Byte),
  Contact previous (2 Byte), Contact previous 1 (2 Byte),
  Contact previous 2 (2 Byte), Contact previous 3 (1 Byte)

#### Payload-Struktur

| Byte | Feld | Bedeutung |
|---:|---|---|
| 0–1 | Status | Battery, Event/Heartbeat, Counter |
| 2–3 | Contact current | Zustand + Zeit seit letztem Ereignis |
| 4–5 | Contact previous | Zustand + Zeit seit vorherigem Ereignis |
| 6–7 | Contact previous 1 | dito |
| 8–9 | Contact previous 2 | dito |
| 10 | Contact previous 3 | nur `open` (kein `time`) |

#### Status (2 Byte)

| Bit | Bedeutung |
|---:|---|
| 7 | `battery_low` (True = Batterie schwach) |
| 6 | `event_transmission` (True = **Event**, False = **Heartbeat**) |
| 0–5 | `counter` (6 Bit, zählt Ereignisse) |

#### Contact (2 Byte)

| Bit | Bedeutung |
|---:|---|
| 7 | `open` (True = offen, False = geschlossen) |
| 5–6 | `time_unit` (0=Tage, 1=Stunden, 2=Minuten, 3=Sekunden) |
| 0–4 + Byte 1 | `elapsed_value` (13 Bit, Zeit seit letztem Ereignis) |

#### `time_unit` — automatisch gewählt

Der Sensor wählt die Einheit **automatisch**, je nach **Zeit seit dem
letzten Ereignis** — nicht abhängig vom Pakettyp (Event vs. Heartbeat):

| Zeit seit letztem Ereignis | `time_unit` | Beispiel |
|---|---|---|
| < 8191 s (~2,3 h) | 3 (Sekunden) | 28 s nach letztem Ereignis |
| < 8191 min (~5,7 Tage) | 2 (Minuten) | 360 min (6 h) nach letztem Ereignis |
| < 8191 h (~341 Tage) | 1 (Stunden) | > 5,7 Tage |
| < 8191 Tage (~22,4 Jahre) | 0 (Tage) | > 341 Tage |

**Verifiziert:** `time_unit=3` (Sekunden) bei Ereignissen, `time_unit=2`
(Minuten) bei Heartbeats.

**Vermutet (aus PHP-Doku abgeleitet, nicht verifiziert):** `time_unit=1`
(Stunden) und `time_unit=0` (Tage). Die `time_unit` kann sich **auch bei
Events** ändern, wenn zwischen zwei Events eine lange Zeit liegt. Nur bei
**Heartbeats** ist sie **immer 2 (Minuten)**, weil der Heartbeat-Abstand
immer 6 h = 360 min beträgt.

**Maximalwerte:** `elapsed_value` max. 8191. Bei `time_unit=0` (Tage)
sind das ~22,4 Jahre. Die `time_unit` muss **pro Paket** ausgelesen
werden, nicht angenommen.

#### `elapsed_value` — Zeit seit letztem Ereignis

- Bei **Ereignissen**: Zeit seit dem letzten Ereignis (in Sekunden, weil klein).
- Bei **Heartbeats**: Zeit seit dem letzten Ereignis (in Minuten, weil groß).
- **Kumulative Berechnung** für `previous`-Ereignisse:
  `current_since = gateway_timestamp - current.elapsed`,
  `previous_since = current_since - previous.elapsed`, usw.

#### Heartbeat

- **Intervall: 6 Stunden** (verifiziert: 18:44 → 00:42, exakt 6 h).
- `event_transmission=False`.
- `counter` bleibt unverändert (letzter Ereignis-Counter).
- `elapsed_value` = Zeit seit dem letzten **Ereignis** (nicht seit dem
  letzten Heartbeat). Wächst mit jedem Heartbeat weiter, solange kein
  Ereignis dazwischen liegt.
- `time_unit` **variiert** je nach Zeit seit dem letzten Ereignis.
  **Nie 3 (Sekunden)**, weil der Heartbeat frühestens 6 h nach dem
  letzten Ereignis kommt (6 h = 21600 s > 8191 s). Verifiziert: 2
  (Minuten) bei 6 h und 12 h; vermutet: 1 (Stunden) nach > 5,7 Tagen,
  0 (Tage) nach > 341 Tagen.
- **Wenn regelmäßig Events kommen (< 6 h Abstand), wird kein Heartbeat
  ausgelöst.** Der Heartbeat-Timer wird durch jedes Ereignis
  zurückgesetzt.

#### Event

- `event_transmission=True`.
- `counter` erhöht sich (1, 2, 3, …).
- `elapsed_value` = Zeit seit dem letzten Ereignis.
- `time_unit` **vermutlich variabel** je nach Zeit seit dem letzten
  Ereignis (verifiziert: 3 = Sekunden bei kurzer Zeit; vermutet: 2 =
  Minuten, 1 = Stunden, 0 = Tage bei längeren Zeiten). **variiert** je nach Zeit seit dem letzten Ereignis:
  - 3 (Sekunden) bei < 2,3 h
  - 2 (Minuten) bei < 5,7 Tagen
  - 1 (Stunden) bei < 341 Tagen
  - 0 (Tage) bei > 341 Tagen

#### Retry

- Jedes Ereignis wird **3x gesendet** (Retry).
- `counter` bleibt gleich, Gateway-Timestamp ändert sich (3–4 s Abstand).
- Inhalt (Status, Contact, Previous) identisch.

#### Initial-Push

- Beim Einschalten (Batterien rein): `counter=0`,
  `event_transmission=True`, `contact_open=False`.

#### Stale-Logik

- ID10 sendet Heartbeats alle 6 h.
- **ID10 ist in `check_sensor_stale` aufgenommen** (seit v0.2.0).
- Schwellen: `stale_after_seconds` = 28800 s (8 h),
  `offline_after_seconds` = 86400 s (24 h).
- Definiert in `sensor_schemas.STALE_THRESHOLDS["weatherhub_id10"]`.
- In der Admin-UI unter System einstellbar (`system.id10_stale_after_seconds` /
  `system.id10_offline_after_seconds`).
- Pro Gerät überschreibbar (`device.<key>.stale_after_seconds`).

#### Dedup

- Jedes Ereignis wird 3x gesendet.
- **Dedup ist implementiert** (seit v0.2.0) in `smarthome_bridge.py`.
- Kriterium: `counter` + `contact_open` + `contact_previous_open` +
  `event_transmission=True` innerhalb 10 s.
- **`event_transmission` muss mit rein**, sonst würde der Heartbeat
  (gleicher `counter` wie letztes Event, aber `event_transmission=False`)
  als Retry verworfen.
- **Counter-Reset nach Batteriewechsel:** Der Counter fängt nach
  Batteriewechsel wieder bei 0 an. Das Zeitfenster von 10 s verhindert
  die Kollision (Batteriewechsel passiert nie innerhalb von 10 s nach
  einem Event).
- **Durchspiel (14 Pakete → 7 Pakete):** Initial-Push (1x), Event 1
  auf (3x → 1x), Event 1 zu (2x → 1x), Heartbeat 1 (1x), Heartbeat 2
  (1x), Event 2 auf (3x → 1x), Event 2 zu (3x → 1x).

#### Alarmanlage

- `system.id10_armed` (bool) + `system.id10_max_open_seconds` (int).
- Wenn `armed=true` und `now - contact_since > max_open_seconds`:
  `critical`-Alert + roter „Alert"-Chip im Dashboard.
- Der gelbe „Contact open"-Chip bleibt (Info, kein Alert).
- In der Admin-UI unter System einstellbar.

#### Chip „Event"

- `event_transmission=True` = Event.
- `event_transmission=False` = Heartbeat.
- Der Chip ist sinnvoll (zeigt Event oder Heartbeat).

#### „Last heartbeat"

- Sollte in der Detailkachel angezeigt werden (Zeitstempel + relative Zeit).

---

## 5. Decoder

Der `WeatherHubGatewayDecoder` (`weatherhub_gateway_decoder.py`) dekodiert
die binären Payloads.

### Funktionen

- `decode_payload(body)` — dekodiert einen HTTP-PUT-Body (15 Byte oder
  Vielfaches von 64 Byte).
- `decode_packet(packet)` — dekodiert ein einzelnes 64-Byte-Paket.
- `decode_temperature(data)` — dekodiert einen Temperaturwert.
- `decode_humidity(data)` — dekodiert einen Feuchtewert.
- `decode_humidity_decimal(data)` — dekodiert einen dezimalen
  Feuchtewert (ID0E).
- `decode_sensor_status(data)` — dekodiert den Status (Battery, Counter).
- `decode_door_window(data)` — dekodiert den Tür-/Fensterkontakt (ID10):
  `open`, `time_unit`, `elapsed_value`.

### Fehlerbehandlung

- CRC-Fehler → Paket wird verworfen (mit Logging).
- Header-Mismatch → `WeatherHubDecoderError`.
- Length-Mismatch → `WeatherHubDecoderError`.
- Unbekannter Sensor-Typ → Paket wird ohne `decoded_values` zurückgegeben.

---

## 6. Listener

Der `WeatherHubGatewayListener` (`weatherhub_gateway_listener.py`) ist ein
TCP-Server, der auf HTTP-PUT-Requests vom Gateway wartet.

### Konfiguration

- `SMARTHOME_WEATHERHUB_HOST` — Bind-Adresse (Default: `0.0.0.0`)
- `SMARTHOME_WEATHERHUB_PORT` — Port (Default: `3779`)
- `SMARTHOME_WEATHERHUB_ALLOWLIST` — Erlaubte Gateway-IPs
  (Komma-getrennt)
- `SMARTHOME_CLOUD_FORWARD_ENABLED` — Cloud-Forward an
  `www.data199.com` (Default: `0`)

### Ablauf

1. Verbindung akzeptieren.
2. IP-Allowlist prüfen.
3. HTTP-Header lesen (max. 16 KB).
4. `PUT`-Methode prüfen.
5. `Content-Length` parsen (max. 2 MB).
6. Body lesen.
7. Cloud-Forward (optional, asynchron).
8. Payload dekodieren.
9. Callback (`SmartHomeBridge.on_packets_received`).
10. Gateway-Response senden (24 Byte, binär).

### Gateway-Response

Das Gateway erwartet eine spezifische 24-Byte-Binärantwort mit
HTTP 200. Ohne diese Antwort sendet das Gateway die Daten erneut.

---

## 7. Reader

Der `WeatherHubReader` (`weatherhub.py`) ist der Adapter zwischen
Gateway-Paketen und Core Measurements.

### Funktionen

- `update_from_packets(packets, client_ip)` — verarbeitet neue Pakete
  und aktualisiert den internen Zustand.
- `read_measurements()` — liefert alle aktuellen Measurements aller
  bekannten Sensoren.
- `measurements_from_packet(packet)` — liefert die Measurements eines
  einzelnen Pakets (für die `SmartHomeBridge`).
- `read_state()` — liefert die States:
  - `battery_low` (alle Sensoren)
  - `water_contact` (ID04)
  - `contact_open`, `contact_previous*_open`, `contact_*_since` (ID10)
- `read_device_info()` — liefert Geräte-Infos (Sensor-ID, Typ,
  Gateway-IP, Gateway-Timestamp).

### Validity

- `valid` — Wert ist gültig.
- `invalid` — Wert ist ungültig (`sensor_error` oder `overflow`).

**Hinweis:** Stale/Offline wird nicht mehr im Reader berechnet, sondern
in `status.py` (`check_sensor_stale`). Der Reader ist nur noch Adapter.

---

## 8. Bridge

Die `SmartHomeBridge` (`smarthome_bridge.py`) ist die Brücke zwischen
Gateway-Paketen und dem `BatchStore`.

### Ablauf

1. Paket empfangen.
2. `BootPacket` ignorieren.
3. Paket ohne `decoded_values` ignorieren.
4. `reader.update_from_packets([packet], client_ip)` — Zustand
   aktualisieren.
5. `reader.measurements_from_packet(packet)` — Measurements extrahieren.
6. `Batch` erzeugen (mit `batch_id`, `logger_id`, `sequence`,
   `created_at`, `measurements`).
7. `store.store(batch)` — Batch speichern.

### Sequence

Die `SmartHomeBridge` verwendet einen `SequenceStore`, um eine persistente
Sequence pro SmartHome-Logger zu vergeben.

---

## 9. Cloud-Forward

Der Cloud-Forward ist optional (`SMARTHOME_CLOUD_FORWARD_ENABLED=1`).

Wenn aktiviert, sendet der Listener die Rohdaten zusätzlich an
`www.data199.com` (TFA-Cloud). Der Cloud-Forward läuft asynchron (Thread),
blockiert den lokalen Empfang nicht.

### Fehlerbehandlung

- Cloud-Forward-Fehler werden geloggt, aber nicht an den lokalen Empfang
  weitergegeben.
- Timeout: 10 s.

---

## 10. Tests

- `tests/test_weatherhub_decoder.py` — Decoder-Tests (mit Fixtures).
- `tests/test_weatherhub_stale.py` — Stale-Logik, `read_state` (ID04, ID10).
- `tests/test_weatherhub.py` — `measurements_from_packet` (ID01, ID02,
  ID03, ID04, ID0E, ID10).
- `tests/test_smarthome_bridge.py` — Packet → Batch → Store.

---

## 11. Bekannte Einschränkungen

- **ID07:** Wird dekodiert, aber im Dashboard noch nicht unterstützt
  (4 Measurements, eigene Karten-Logik nötig).
- **ID10 `event_transmission`:** `True` = Event, `False` = Heartbeat.
  Verifiziert am 2026-11-21 (Heartbeats alle 6 h).
- **ID10 `previous 3`:** Hat kein `time` (nur `sensor`), wird aber
  angezeigt.
- **ID10-Retries:** Jedes Ereignis wird 3x gesendet. **Dedup ist implementiert**
  (seit v0.2.0, `smarthome_bridge.py`).
- **ID10-Stale:** **ID10 ist in `check_sensor_stale` aufgenommen** (seit v0.2.0,
  Schwellen 8 h / 24 h).
- **Gateway-Deduplizierung:** Wenn mehrere Gateways dieselben Sensordaten
  empfangen, werden die Daten doppelt verarbeitet. Eine Deduplizierung
  ist nicht implementiert.