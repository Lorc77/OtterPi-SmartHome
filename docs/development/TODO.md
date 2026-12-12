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

- [x] **1. `SequenceStore` mit Seed aus der DB** — erledigt
      Der Zähler lebt im Speicher, der Startwert kommt aus
      `BatchStore.max_sequence()`. Die Sequence-Datei ist entfallen — sie war
      nach einem Restore die einzige Quelle für den Zähler. Ging sie verloren,
      kollidierte jedes Paket mit `UNIQUE(logger_id, sequence)` und wurde
      stillschweigend verworfen.

- [x] **2. Sequence-Datei mitsichern** — entfällt
      Es gibt keine Datei mehr. Der Seed aus der Datenbank löst den Fall
      vollständig, und die Datenbank wird ohnehin gesichert.

- [x] **3. `store.store()`-Rückgabewert auswerten** — erledigt
      `smarthome_bridge.py` loggt `"conflict"` jetzt als Warning.
      `"duplicate"` bleibt still (normaler Retry).

---

## B — Zeitmodell (1.1.0)

Grundlage: [DEC-042](DECISIONS.md). Zwei Konzepte — Messzeit und Empfangszeit.
**Keine neue Spalte, kein Index, keine Migration.**

- [x] **4. DEC-042 überarbeiten** — erledigt 2026-12-12

- [x] **5. Bridge: `created_at` aus dem Paket** — erledigt
      `created_at=measured_at_from_packet(packet)`. `received_at` bleibt die
      Empfangszeit. Nebeneffekt: Sekundenauflösung statt Mikrosekunden.

- [x] **6. Reader: `measured_at` aus dem Paket** — erledigt
      `measurements_from_packet` nutzt `measured_at_from_packet(packet)`.
      Jede Measurement trägt damit die Messzeit, nicht nur der Batch.

- [x] **7. Plausibilitäts-Guard** — erledigt
      `measured_datetime()` in `weatherhub.py`: Fenster 400 Tage zurück,
      1 Tag voraus, bei Verletzung `now()` + `LOGGER.warning`. Gilt für
      `created_at`, `measured_at` **und** `contact_since` — ohne den letzten
      Punkt hätte ein Paket mit kaputter Uhr einen falschen Tür-Alarm
      ausgelöst.

- [x] **8. Rate-of-Change-Sortierung** — erledigt, anders als geplant
      Der Fix sitzt in `calculate_rate_of_change()` statt in
      `_recent_batches_for_device()`: Die Funktion sortiert ihre Eingabe
      selbst. Damit ist die Reihenfolge für **alle** Aufrufer egal — auch für
      den Alert-Engine, der bisher nur zufällig richtig lag, weil `recent()`
      reversed.

- [x] **9. `_reception_times` entfernen** — erledigt
      Zusammen mit `read_measurements` (17) entfernt.

- [x] **10. `sensor_type` in den Batch** — erledigt
      Nur im Payload, nicht als Spalte: Es wird nirgends danach gefiltert.
      Eine Spalte bräuchte Migration und Index, um nützlich zu sein.

- [x] **11. `status.counter` in den Batch** — erledigt
      `read_state()` liefert ihn jetzt für alle Sensortypen, nicht nur für
      ID10. **Nur gespeichert, keine Logik.** 14 Bit, Überlauf bei 16383 →
      Modulo-Arithmetik erst mit Punkt 24.

- [x] **12. `gateway_timestamps` löschen** — erledigt
      Property mit null Aufrufen. Die Messzeit kommt jetzt pro Paket aus
      `measured_at_from_packet()`.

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

- [x] **17. `read_measurements()` löschen** — erledigt
      ~92 Zeilen entfernt. Die vier Tests waren durch `test_weatherhub.py`
      bereits abgedeckt; `test_stale_within_threshold_is_valid` testete
      nichts (der Reader hatte keine Stale-Logik).

- [x] **18. `read_device_info()` löschen** — erledigt
      Kaskadierte weiter als gedacht: `_gateway_ips` und `client_ip` in der
      Kette Listener → Bridge → Reader hingen daran. Alles entfernt; im
      Listener bleibt `client_ip` für Allowlist und Logging.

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

- [ ] **25. Dashboard: doppelte Berechnung pro Gerät** — `dashboard.py`
      `_device_current` (Zeile 518) und `_device_chips` (Zeile 564) rufen
      beide `_recent_batches_for_device` **und** `check_device_limits` mit
      denselben Argumenten auf. Pro Gerät und Render: 2× die Query mit
      `LIMIT 100`, 2× `json.loads` über bis zu 100 Payloads, 2× die
      Rate-Berechnung. Bei 10 Geräten bis zu 2.000 JSON-Parses für ein
      identisches Ergebnis. Fix: einmal berechnen, zweimal verwenden.

- [ ] **26. Label „Letzte Aktualisierung" → „Letzte Messung"**
      Drei Stellen zeigen `created_at` (Messzeit) unter dem Label
      „Aktualisierung": `dashboard.py:1085`, `dashboard_data.py:205`,
      `admin.py:31`. Der Wert ist richtig, das Wort irreführend — bei einem
      2-Stunden-Spooling steht dort „14:00", obwohl es 16:00 ist.

- [ ] **27. `_count_recent_batches`: Messzeit kommentieren**
      Zählt Batches mit `created_at >= now-48h`, also Messzeit. Bewusst:
      „ist Datenfluss da?" beantwortet der Gateway-Heartbeat (Empfangszeit),
      diese Zahl beantwortet „habe ich aktuelle Daten?". Gehört als Kommentar
      in den Code, sonst ändert es jemand zurück.

- [ ] **28. Listener hat keine Tests**
      `weatherhub_gateway_listener.py` wird von keinem Test abgedeckt. Die
      Callback-Signaturänderung in B3b war damit nur durch die Typannotation
      und zur Laufzeit geprüft. Socket + Thread, nicht trivial.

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