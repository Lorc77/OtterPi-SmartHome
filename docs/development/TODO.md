# OtterPi-SmartHome — TODO

Arbeitsliste aus der Code-Durchsicht vom 2026-12-12.

- Was umgesetzt ist: [CHANGELOG](../../CHANGELOG.md)
- Was geplant ist: [ROADMAP](../ROADMAP.md)
- Warum es so ist: [DECISIONS.md](DECISIONS.md)

> **Hinweis:** Die 1.1.0-Sektion in [ROADMAP.md](../ROADMAP.md) plant noch eine
> eigene Spalte `gateway_ts`. Das ist durch [DEC-042](DECISIONS.md) überholt —
> `created_at` bekommt die Messzeit. Beim Abarbeiten nachziehen.

---

## A — Sequence/Restore (kritisch)

Unabhängig von 1.1.0. Behebt den einzigen bekannten Fehler, der eine laufende
Installation **still** abschalten kann.

- [ ] **1. `SequenceStore` mit Seed aus der DB** — `sequence_store.py`, `smarthome_observer.py`
      Nach einem Restore startet der Zähler bei 0, die DB hat aber Sequences
      0…M. Jedes Paket kollidiert mit `UNIQUE(logger_id, sequence)` und wird
      verworfen. Der Zähler steigt 1 pro Paket, die Lücke ist die gesamte
      Historie — er holt nie auf.
      Fix: `SequenceStore(path, seed=...)`, `smarthome_observer` übergibt
      `store.max_sequence() + 1`. Braucht `max_sequence()` auf `BatchStore`.

- [ ] **2. Sequence-Datei mitsichern** — `backup.py`
      Gesichert werden `smarthome.sqlite3`, `alerts.sqlite3` und
      `archive/*.json.gz` — nicht `/var/lib/otterpi-smarthome/sequence`.
      Fix: mit auf den NAS, atomar (`.tmp` + `os.replace`) wie die DBs.
      Zusammen mit 1: der Seed rettet den Restore, das Backup rettet den Seed.

- [ ] **3. `store.store()`-Rückgabewert auswerten** — `smarthome_bridge.py`
      `self.store.store(batch)` verwirft die Rückgabe (`"stored"` /
      `"duplicate"` / `"conflict"`). Bei `"conflict"` wird der Batch nicht
      gespeichert und niemand erfährt es.
      Fix: `LOGGER.warning` bei `"conflict"`. `"duplicate"` ist normal.

---

## B — Zeitmodell (1.1.0)

Grundlage: [DEC-042](DECISIONS.md). Zwei Konzepte — Messzeit und Empfangszeit.
**Keine neue Spalte, kein Index, keine Migration.**

- [x] **4. DEC-042 überarbeiten** — erledigt 2026-12-12

- [ ] **5. Bridge: `created_at` aus dem Paket** — `smarthome_bridge.py`
      Heute `created_at=datetime.now(UTC).isoformat()`, neu aus
      `packet.gateway_timestamp`. `received_at` bleibt unangetastet (wird im
      Store gesetzt). Nebeneffekt: Sekundenauflösung statt Mikrosekunden.

- [ ] **6. Reader: `measured_at` aus dem Paket** — `weatherhub.py`,
      `measurements_from_packet`. Heute `measured_at=received_at`, neu aus
      `packet.gateway_timestamp`. Damit trägt jede Measurement die Messzeit,
      nicht nur der Batch.

- [ ] **7. Plausibilitäts-Guard** — `smarthome_bridge.py`
      Ein Gateway mit leerem RTC kann vor der ersten Synchronisation Unsinn
      senden → Charts bei 1970, falsche Stale-Alarme. Fenster prüfen
      (400 Tage zurück, 1 Tag voraus), bei Verletzung `now()` +
      `LOGGER.warning`. Betrifft nur den Kaltstart.

- [ ] **8. `_recent_batches_for_device` sortieren** — `dashboard_data.py`
      Lädt `ORDER BY rowid DESC` (neueste zuerst), `calculate_rate_of_change`
      erwartet älteste zuerst → `dt` negativ → `None` → die
      Rate-of-Change-Prüfung im Dashboard feuert **nie**. Im Alert-Engine
      funktioniert sie, weil `recent()` reversed.
      Fix: nach dem Laden `batches.sort(key=lambda b: b.get("created_at", ""))`.
      **Nicht** `ORDER BY created_at ASC` — dann nimmt `LIMIT 100` die
      ältesten statt der neuesten. Aufrufer: Zeile 527 und 696.

- [ ] **9. `_reception_times` entfernen** — `weatherhub.py`
      Wird gesetzt in `update_from_packets`, gelesen in `read_measurements`
      (17) und `measurements_from_packet` (6). Nach beiden Änderungen
      ungenutzt → ein veränderlicher Zustand weniger.

- [ ] **10. `sensor_type` in den Batch** — `model/batch.py`, `smarthome_bridge.py`
      Macht die DB selbstbeschreibend, statt den Typ aus dem `device_key` zu
      raten. Offen: nur im Payload oder auch als Spalte (Spalte nur, wenn
      danach gefiltert wird).

- [ ] **11. `status.counter` in den Batch** — `weatherhub.py`, `model/batch.py`
      `read_state` legt ihn heute nur für ID10 in die States. Einzige
      Möglichkeit, Paketverlust zu erkennen — springt der Zähler, hat das
      Gateway eine Funkübertragung verpasst.
      **Nur speichern, keine Logik.** 14 Bit, Überlauf bei 16383 →
      Modulo-Arithmetik erst mit Punkt 24.

- [ ] **12. `gateway_timestamps` benutzen oder löschen** — `weatherhub.py`
      Property mit **null Aufrufen**; der Docstring sagt wörtlich, wofür sie
      gebaut wurde. Nach 5/6 redundant → löschen.

---

## C — Listener-Robustheit

- [ ] **13. `MAX_BODY_BYTES` prüfen** — `weatherhub_gateway_listener.py`
      Aktuell 2 MB = 32.768 Pakete. Schickt das Gateway nach langer
      Unterbrechung mehr als 2 MB in einem PUT, wirft `_parse_content_length`
      → keine 200-Antwort → das Gateway wiederholt denselben Request endlos.
      Der Puffer ist laut Betrieb mehrere MB groß. Kein Test deckt das ab.

- [ ] **14. `decode_payload`: gemischte Bodies** — `weatherhub_gateway_decoder.py`
      `len(body) == 15` → Boot, `len(body) % 64 != 0` → Fehler. Ein Body aus
      Boot (15) + Sensor (64) = 79 → `79 % 64 = 15` → der ganze Request fliegt
      raus. Fix: sequenziell parsen. Ob das Gateway das tut, ist unbekannt —
      der Code kann es jedenfalls nicht.

- [ ] **15. Hex-Bytes ins Warning-Log** — `weatherhub_gateway_decoder.py`
      Heute `LOGGER.warning("Skipped invalid 64-byte packet: %s", exc)` ohne
      die Bytes. `packet_bytes.hex()` ergänzen: sofortige Forensik, keine
      Speicherkosten.

- [ ] **16. `BootPacket` einmal loggen** — `weatherhub_gateway_decoder.py`
      Wird komplett verworfen, 15 Byte, Inhalt unbekannt. Eine Zeile
      `LOGGER.info("Boot packet: %s", body.hex())`, ein paar Tage laufen
      lassen, dann entscheiden.

---

## D — Toter Code

- [ ] **17. `read_measurements()` löschen** — `weatherhub.py`, ~92 Zeilen
      **0 Aufrufer in `src/`**, aber **4 Tests** in `test_weatherhub_stale.py`
      nutzen sie. Löschen heißt: Tests auf `measurements_from_packet`
      umschreiben (liefert ein Paket statt aller Sensoren).
      Grund: Duplikat von `measurements_from_packet` — ein Fix in der einen
      erreicht die andere nicht.

- [ ] **18. `read_device_info()` benutzen oder löschen** — `weatherhub.py`
      Nur von einem Test aufgerufen. Liefert `gateway_timestamp` pro Sensor —
      könnte für die Spooling-Kachel (19) nützlich sein. Entweder dort
      anschließen oder weg.

---

## E — Backlog

- [ ] **19. Spooling-Kachel**
      `MAX(strftime('%s', received_at) - strftime('%s', created_at))` über 1 h,
      pro Sensor. Nur über Schwelle anzeigen (60 s), z. B. `⏱ 47 min gepuffert`.
      **Falle:** die Verzögerung des *letzten* Pakets ist nach einem Dump ~0 —
      es braucht das Maximum, nicht den letzten Wert.

- [ ] **20. Spooling-Alert**
      Eigenes Regelwerk im Alert-Engine, baut auf 19 auf.

- [ ] **21. `undecoded_packets`-Tabelle**
      Nur verworfene Pakete (CRC, unbekannter Typ, Decode-Fehler). Kostet
      null, solange alles dekodierbar ist — und die Bytes sind da, wenn ein
      unbekannter Sensor auftaucht. Braucht: `decode_payload` gibt die
      verworfenen Pakete samt Grund zurück.

      ```sql
      CREATE TABLE undecoded_packets (
          id INTEGER PRIMARY KEY,
          received_at TEXT NOT NULL,
          client_ip TEXT,
          reason TEXT NOT NULL,
          raw BLOB NOT NULL
      );
      ```

      Retention 30 Tage + Größen-Deckel.

- [ ] **22. `recent()` in `alert_engine` durch SQL ersetzen**
      `otterpi_store.py` lädt 1000 Payloads und filtert in Python. Bekannter
      Rest aus 0.4.x, siehe [LESSONS-LEARNED](LESSONS-LEARNED.md) „Noch offen".

- [ ] **23. `_is_duplicate` persistent machen** — `smarthome_bridge.py`
      `self._last_events` liegt im RAM → nach Neustart leer → Duplikate landen
      in der DB. Verwirft außerdem legitim aufeinanderfolgende Events mit
      gleichem Counter innerhalb 10 s stillschweigend.

- [ ] **24. Chip „Reichweite/Störungen"**
      Auf Basis von `status.counter` (11): Lücken im Zähler = verlorene
      Funkübertragungen. Modulo-Arithmetik über 14 Bit. Auf der Sensor-Kachel,
      analog zu 19.

---

## Reihenfolge

1. **A** (1–3) — klein, unabhängig, behebt den stillen Ausfall
2. **B 5–9** als ein Block — die Zeitumstellung, danach ist 1.1.0 im Kern fertig
3. **B 10–12**, dann **C**, dann **D**
4. **E** nach Bedarf

---

## Bewusst nicht geplant

Damit es nicht wieder aufkommt:

| Idee | Warum nicht |
|---|---|
| **Raw-Payload für *alle* Pakete speichern** | ~33 MB/Jahr roh, mit SQLite-Overhead eher 100 MB — für Daten, die vollständig dekodiert werden. Nur verworfene Pakete (21). |
| **`gateway_ts` als eigene Spalte** | Durch [DEC-042](DECISIONS.md) überholt: `created_at` bekommt die Messzeit. Keine dritte Zeit. |
| **Langlebige DB-Verbindung** | `sqlite3`-Connections sind nicht threadübergreifend teilbar. Bei ~1 Paket/Minute kein messbarer Gewinn. |
| **`up05` / `down05` / `humidity.average` speichern** | Aus zwei aufeinanderfolgenden Werten selbst berechenbar bzw. ohne Aussage für uns. |
| **`-wal` / `-shm` dauerhaft halten** | WAL ist aktiv; die Dateien sind bei Connection-per-Operation by design transient. |