# Lessons Learned — Datenschicht-Umbau (0.4.x)

Diese Notizen stammen aus dem Umbau von **OtterPi-SmartHome** (v0.3.1 → 0.4.x).
Sie sind als **Prüfliste** gedacht, nicht als Anleitung: Das LoggerPi-OtterPi
hat ein anderes Datenmodell (ein Batch = viele Sensoren), deshalb übertragen
sich nicht alle Punkte.

> **Wichtig für LoggerPi-OtterPi:** Der zentrale Punkt dieses Umbaus —
> `device_key` als Spalte — **funktioniert dort nicht**. Beim LoggerPi ist
> ein Batch eine Sammlung vieler Sensoren; eine einzelne Spalte würde nur
> den ersten Sensor erfassen, die übrigen wären für gerätegefilterte
> Abfragen unsichtbar. Die Lösung dort ist eine normalisierte Tabelle
> `batch_devices`. Details im Abschnitt „Was sich NICHT überträgt".

## Was sich überträgt

### 1. `with sqlite3.connect(...)` schließt nicht

Der Context-Manager von `sqlite3.Connection` macht nur `commit()`/`rollback()`,
er **schließt nicht**. Jede Seite hat dadurch ~15–20 Verbindungen mit eigenem
Page-Cache liegen gelassen; der RSS wuchs bei jedem Refresh.

Lösung: `_connect()` als `@contextmanager` mit `try/except/else/finally`
(`rollback` / `commit` / `close`). Bei reinen Lesezugriffen reicht
`contextlib.closing`.

**Symptom:** `ls /proc/$PID/fd | wc -l` wächst bei jedem Seitenaufruf.

**Merksatz:** Der Fix muss in **jeder neuen** Datenzugriffs-Funktion mit.
Beim Umbau der Datenschicht wurde er in `dashboard_data.py` übernommen,
aber in der neuen `_latest_batch_for_device` in `status.py` vergessen —
Ergebnis: 108 offene Verbindungen und 136 MB RSS nach einem Seitenaufruf.
Nach jedem neuen `sqlite3.connect(...)` prüfen: `closing` oder
`@contextmanager` mit `finally: close()`.

### 2. Bucket-Bildung über `%M` ist falsch

`strftime('%M', …) / interval * interval` gruppiert nur **innerhalb einer
Stunde** (`%M` ist 0–59). Bei 6 h oder 1 Tag landet alles im Stundenraster.

Lösung: `CAST(strftime('%s', created_at) AS INTEGER) / (interval*60) * (interval*60)`.

**Test:** je ein Fall für 7 min, 60 min, 360 min, 1440 min.

### 3. Mittelwert über Sensoren: erst pro Sensor, dann über Sensoren

`UNION ALL` über alle Sensoren und dann `AVG` gewichtet nach **Datenpunktzahl**.
Ein Sensor mit kürzerem Sendetakt dominiert den Mittelwert.

Lösung: pro Sensor und Bucket `AVG`, dann über die Sensor-Mittelwerte `AVG`.

**Test:** Sensor A mit zwei Werten, Sensor B mit einem — Erwartung
`(avg_A + avg_B) / 2`, nicht `(a1 + a2 + b1) / 3`.

### 4. Custom-Zeiträume brauchen ein explizites Zeitfenster

`now - hours` ist falsch, wenn der Nutzer einen Zeitraum in der Vergangenheit
wählt. Es braucht `(cutoff, until)` aus `start_date`/`end_date`.

### 5. „Alles laden" durch SQL-Aggregation ersetzen

`_recent_batches` lud bis zu 65.000 Payloads pro Request (gemessen: 136 MB
RSS-Peak, 108 offene FDs). Aggregation in SQL liefert 200–410 Punkte,
unabhängig von der Datenmenge.

**Messung:** `grep VmRSS /proc/$PID/status` und `ls /proc/$PID/fd | wc -l`
vor/nach dem Öffnen der 90-d-Seite. Ergebnis nach dem Umbau: **+76 kB,
FDs konstant bei 5**.

### 6. Denormalisierung braucht eine dokumentierte Invariante

**Nur SmartHome** — beim LoggerPi gilt der umgekehrte Fall (siehe
„Was sich NICHT überträgt").

`device_key` als Spalte ist eine Denormalisierung: Sie nimmt an, dass ein
Batch zu **genau einem** Gerät gehört. Diese Annahme muss dort dokumentiert
sein, wo sie entsteht (in der Bridge, beim Anlegen des Batches) — sonst baut
jemand später Multi-Sensor-Batches, und die gerätegefilterten Abfragen
verlieren stillschweigend Daten.

**Test:** Ein Batch mit zwei Geräten in einem Test zeigt das sofort. Genau
dieser Fall ist beim Umbau zweimal aufgetreten (in `_average_series` und in
`_room_climate`) — beide Male war die Test-Fixture unrealistisch, nicht der
Code.

### 7. HTML-Escaping in Templates

`json.dumps` escaped kein HTML. Ein Config-Wert mit `</textarea>` beendet das
Textfeld vorzeitig — der Rest wird als HTML geparst. Ein Raumname mit `<`
zerlegt die Seite.

Lösung: `html.escape(json.dumps(...))` für Werte in `<textarea>`. Für
`<script>`-Blöcke funktioniert `html.escape` **nicht** (der Browser dekodiert
dort keine Entities) — stattdessen `</` → `<\/`.

Dasselbe Muster im JavaScript: `innerHTML` mit Werten aus der API. Dort
braucht es einen `escapeHtml()`-Helfer.

**Warum es zählt, obwohl „self-inflicted":** Ein `<` in einem Gerätenamen
bricht die Admin-Seite. Und sobald Config von außen kommt (Backup einspielen,
JSON importieren), ist die Grenze weg.

### 8. Backups atomar schreiben

Ein SQL-Dump, der direkt auf die Zieldatei schreibt, hinterlässt bei einem
Abbruch eine halbe Datei unter dem **endgültigen** Namen. Die Rotation
behandelt sie wie ein gültiges Backup.

Lösung: nach `dst.tmp` schreiben, dann `os.replace(tmp, dst)`. Bei Fehler
`tmp` löschen.

**Auf CIFS vorher testen:** `os.replace` mit existierendem Ziel ist ein
SMB-Rename mit `ReplaceIfExists`. Nicht jeder NAS-Server akzeptiert das.
Test:

```bash
python3 -c "
import os
from pathlib import Path
d = Path('/mnt/otterbox/OtterPi/backups_otterpi-smarthome')
a, b = d / '.t_a', d / '.t_b'
a.write_text('a'); b.write_text('b')
os.replace(a, b)
print('ok:', b.read_text())
a.unlink(missing_ok=True); b.unlink(missing_ok=True)
"
```

**Dasselbe Muster im Archiv — nur schlimmer:** `archive_batches.py` schreibt
direkt nach `*.json.gz` und bricht ab, wenn die Datei existiert. Eine halbe
`.gz` nach einem Abbruch blockiert den Monat **dauerhaft**: die Zeilen
bleiben in der DB, das Archiv fehlt, und jeder weitere Lauf scheitert am
`exists()`-Check. Auch dort: `.tmp` + `os.replace`.

### 9. Archiv muss mitgesichert werden

Wenn Daten aus der DB ins Archiv wandern, existieren sie danach **nur noch
dort**. Liegt das Archiv auf der SD-Karte und das Backup sichert nur die
DBs, ist das Archiv die einzige Kopie — ein SD-Ausfall löscht sie, und aus
der DB sind die Zeilen bereits entfernt.

**Prüffrage:** Sichert das Backup alle Verzeichnisse, in die Daten
verschoben werden? Wenn nicht: Archiv ins Backup aufnehmen oder direkt auf
den NAS schreiben.

## Was sich NICHT überträgt

### `device_key` als Spalte

Beim SmartHome gilt: **ein Batch = ein Gerät** (der Gateway sendet pro Sensor
ein Paket, die Bridge legt pro Paket einen Batch an). Deshalb reicht eine
einzelne `device_key`-Spalte.

Beim LoggerPi ist ein Batch eine **Sammlung vieler Sensoren**. Eine einzelne
Spalte würde nur den ersten Sensor erfassen — die übrigen wären für
gerätegefilterte Abfragen unsichtbar, ohne Fehlermeldung.

Lösung dort: normalisierte Tabelle

```sql
CREATE TABLE batch_devices (
    batch_id TEXT NOT NULL,
    device_key TEXT NOT NULL,
    PRIMARY KEY (batch_id, device_key)
);
CREATE INDEX idx_batch_devices_device ON batch_devices(device_key);
```

## Bekannte Einschränkungen

### Tages-Buckets sind UTC-Tage

Bei Intervallen ab 1 Tag (`interval_minutes >= 1440`) wird der Bucket über
`epoch / 86400 * 86400` gebildet — also **UTC-Mitternacht**. In Berlin läuft
der „Tag" damit von 01:00 bis 00:59 (Winter) bzw. 02:00 bis 01:59 (Sommer).

Für einen 365-d-Trend ist der Versatz irrelevant. Wer kalendertagesgenaue
Werte braucht, müsste die Zeitzone in die Bucket-Berechnung ziehen — mit
Sommerzeit wird das unschön.

**Kosmetischer Nebeneffekt:** Bei 6-h-Buckets (90 d) beginnen die Labels
bei 01:00, 07:00, 13:00, 19:00 statt 00:00, 06:00, 12:00, 18:00.

### Label bei Tages-Buckets

`_series` und `_average_series` setzen das Label auf `%d.%m.`, sobald
`interval_minutes >= 1440`. Ohne diese Unterscheidung hätten alle
Tagespunkte das Label `01:00` (UTC-Mitternacht in Berlin) — die X-Achse
wäre unbrauchbar.

## Noch offen (im SmartHome)

- **Öffentliche `store.connection()`** als einziger Weg zur Datenbank. Heute
  öffnen `dashboard_data.py` und `status.py` eigene Verbindungen mit
  `closing(sqlite3.connect(...))`. Funktioniert, aber der Connection-Fix muss
  an jeder neuen Stelle mitgedacht werden — genau das ist einmal schiefgegangen.
- **`alert_engine.py`** lädt für die Rate-of-Change-Prüfung noch
  `store.recent(hours=1)` — begrenzt (~30 Zeilen), aber ein Rest des alten
  Musters.

## Prüfliste für LoggerPi-OtterPi

- [ ] Verbindungen schließen (`_connect()` als Contextmanager)
- [ ] Bucket über Epoch-Sekunden, nicht über `%M`
- [ ] Mittelwert pro Sensor, dann über Sensoren
- [ ] Custom-Zeiträume mit explizitem `(cutoff, until)`
- [ ] `_recent_batches` durch SQL-Aggregation ersetzen
- [ ] `device_key` → `batch_devices` (wegen Multi-Sensor-Batches)
- [ ] Invariante „ein Batch = ein Gerät" dort dokumentieren, wo der Batch
      entsteht
- [ ] Tests für 360/1440 min und ungleiche Sensor-Gewichtung
- [ ] Test-Fixtures realistisch halten: ein Batch = ein Gerät
- [ ] `html.escape` für `<textarea>`, `</` → `<\/` für `<script>`
- [ ] `escapeHtml()` im JavaScript für `innerHTML`
- [ ] Backups nach `.tmp` schreiben, dann `os.replace`
- [ ] Archiv nach `.tmp` schreiben, dann `os.replace`
- [ ] Archiv ins Backup aufnehmen (sonst einzige Kopie auf der SD-Karte)