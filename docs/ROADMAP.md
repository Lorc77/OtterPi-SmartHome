# OtterPi-SmartHome — Roadmap

Was bereits umgesetzt ist, steht im [CHANGELOG](../CHANGELOG.md).
Architekturentscheidungen stehen in [DECISIONS.md](development/DECISIONS.md).

---

## v0.3.1 — Stabilisierung (abgeschlossen, 2026-12-10)

Ziel: ein verlässliches Rollback-Ziel, bevor die Datenschicht in 0.4.x
ersetzt wird.

- [x] Reflected XSS im Datumsformular (`html.escape`)
- [x] Custom-Zeitraum begrenzen (`LIMIT` + `_batch_limit`)
- [x] SQLite-Verbindungen korrekt schließen (`_connect()` als Contextmanager)
- [x] `PRAGMA journal_mode=WAL` nach `_initialize()` verschieben
- [x] Doku konsolidieren (`ROADMAP.md`, `CHANGELOG.md`, `PROJECT-STATE.md`)
- [x] Release: Version bumpen, Tag `v0.3.1`, deployen

**Nicht Teil von v0.3.1:** Der RAM-Verbrauch bei langen Zeiträumen bleibt.
Das löst erst 0.4.x.

---

## 0.4.x — Datenschicht (geplant)

Ziel: RAM-Verbrauch unabhängig von der Datenmenge. Kein `_recent_batches` mehr.

### A — Branch

- [ ] `0.4.x` von `v0.3.1` anlegen
- [ ] `backup/v0.4.0` als Referenz behalten (Commits `6a26c36`, `69b437c`)

### B — Schema

- [ ] `device_key`-Spalte + Index (Migration)
- [ ] Einmaliger Backfill als Skript (`scripts/backfill.py`), **nicht** in
      `_initialize()`

### C — Datenschicht

- [ ] `_series(store, key, hours, interval)` — SQL-Aggregation, Bucket über
      `created_at`
- [ ] `_average_series(store, keys, hours, interval)` — erst pro Sensor, dann
      über Sensoren
- [ ] `_interval_for_hours(hours)` — 7 min / 30 min / 1 h / 2 h / 6 h / 1 Tag
- [ ] `_contact_timeline(store, key, hours)` — Zeitfilter + `LIMIT`
- [ ] `_limit_status(store, key, limits)` — `device_key`-Filter, Fenster ~50
- [ ] `_device_chips` nutzt `_limit_status` statt eigener 100-Batch-Abfrage
- [ ] `_recent_batches` entfernen
- [ ] Öffentliche `store.connection()` als einziger Weg zur Datenbank

### D — Aufrufstellen

- [ ] `dashboard.py`: `_render_overview`, `_render_room_detail`,
      `_render_climate_detail`, `_render_device_detail`

### E — Tests

- [ ] `_series` mit `interval_minutes=360` und `1440` (der fehlende Test)
- [ ] `_average_series` mit ungleich vielen Datenpunkten pro Sensor
- [ ] `_contact_timeline`-Limit
- [ ] Backfill-Skript

### F — Deploy & Messen

- [ ] Deployen
- [ ] FD/RSS-Test: `ls /proc/$PID/fd | wc -l` und `VmRSS` vor/nach 5 Refreshes
- [ ] 90-d-Seite prüfen
- [ ] Rollback-Ziel: `v0.3.1`

### G — Abschluss

- [ ] `0.4.x` → `main`, Tag `v0.4.1`
- [ ] `v0.4.0` bleibt als historischer Snapshot

---

## Backlog

Themen, die bewusst noch nicht eingeplant sind.

| Thema | Warum |
|---|---|
| **Messzeit vs. Empfangszeit** (DEC-042) | `created_at`, `measured_at` und `received_at` sind alle die Empfangszeit. Bei gespoolten Gateway-Paketen gehen die Originalzeiten verloren. Erst empirisch klären, was `gateway_timestamp` bedeutet. |
| **`HTTPServer` single-threaded** | Ein langsamer Render blockiert Dashboard *und* Admin. Entschärft sich durch 0.4.x, bleibt aber strukturell. |
| **Listener: Thread pro Cloud-Forward** | Unbegrenzt viele Threads bei langsamer Cloud. Besser: Queue + ein Worker. |
| **Listener: Busy-Loop bei `accept()`-Fehler** | `continue` ohne Backoff → CPU-Spin bei z. B. FD-Erschöpfung. |
| **`backup.py`: tmp+rename** | Abgebrochenes Backup sieht wie ein gültiges aus. |
| **Flächendeckendes `html.escape`** | `json.dumps` in `<textarea>`, `innerHTML`, `title="…"` — alles unescaped. Self-inflicted, aber billig zu fixen. |
| **`otterpi.py` / `otterpi_store.py` umbenennen** | Heißen noch nach dem alten Projekt. Nur Klarheit. |
| **`_render_climate_detail` zerlegen** | ~850 Zeilen in einer Funktion. |
| **`weatherhub_id07` im Dashboard** | Wird dekodiert, aber nicht dargestellt. |

---

## Ideen (nicht geplant)

Konzepte für den Fall, dass sie mal gebraucht werden. Bewusst nicht umgesetzt.

### Remote-Pi als zweiter Datenpfad

Ein zweiter Raspberry Pi an einem anderen Ort, der Sensordaten über das
Internet schickt. **Nicht geplant** (YAGNI), aber die Architektur verbaut
es nicht.

Falls nötig:

1. **HTTP-Endpunkt** für eingehende Batches (`POST /api/v1/batches` gab es
   bis v0.3.0, wurde als toter Code entfernt).
2. **Token-Authentifizierung** — der Listener ist per IP-Allowlist auf das
   LAN beschränkt; ein Remote-Pi kommt von außen. `otterpi.py` hat bereits
   ein ungenutztes `token`-Attribut.
3. **Invariante halten:** ein Paket pro Sensor, damit „ein Batch = ein Gerät"
   gilt und `device_key` unverändert funktioniert. Alternativ die
   `batch_devices`-Normalisierung (siehe
   [LESSONS-LEARNED](development/LESSONS-LEARNED.md)).