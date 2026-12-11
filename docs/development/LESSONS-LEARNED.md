# Lessons Learned — Datenschicht-Umbau (0.4.x)

Diese Notizen stammen aus dem Umbau von **OtterPi-SmartHome** (v0.3.1 → 0.4.x).
Sie sind als **Prüfliste** gedacht, nicht als Anleitung: Das LoggerPi-OtterPi
hat ein anderes Datenmodell (ein Batch = viele Sensoren), deshalb übertragen
sich nicht alle Punkte.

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

`_recent_batches` lud bis zu 65.000 Payloads pro Request (~140 MB Peak).
Aggregation in SQL liefert ~500 Punkte (~1–2 MB), unabhängig von der Datenmenge.

**Messung:** `grep VmRSS /proc/$PID/status` vor/nach dem Öffnen der 90-d-Seite.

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

## Prüfliste für LoggerPi-OtterPi

- [ ] Verbindungen schließen (`_connect()` als Contextmanager)
- [ ] Bucket über Epoch-Sekunden, nicht über `%M`
- [ ] Mittelwert pro Sensor, dann über Sensoren
- [ ] Custom-Zeiträume mit explizitem `(cutoff, until)`
- [ ] `_recent_batches` durch SQL-Aggregation ersetzen
- [ ] `device_key` → `batch_devices` (wegen Multi-Sensor-Batches)
- [ ] Tests für 360/1440 min und ungleiche Sensor-Gewichtung