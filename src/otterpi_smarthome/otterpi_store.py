import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from model.batch import Batch
from model.measurement import Measurement


def _device_key_from_batch(data: dict) -> str:
    """Leitet den Geräteschlüssel aus einem Batch-Dict ab.

    Erst ``measurements`` (Messgeräte), dann ``states`` (z. B. ID10).
    """
    measurements = data.get("measurements") or {}
    if measurements:
        return next(iter(measurements)).split(".")[0]
    states = data.get("states") or {}
    if states:
        return next(iter(states))
    return ""


class BatchStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Öffnet eine Verbindung; committet bei Erfolg, schließt immer.

        Der einzige Weg zur Datenbank — auch für Lesezugriffe aus
        ``dashboard_data`` und ``status``. So kann der Connection-Fix nicht
        an einer neuen Stelle vergessen werden.
        """
        connection = sqlite3.connect(self.path)
        connection.execute("PRAGMA synchronous=NORMAL")
        try:
            yield connection
        except Exception:
            connection.rollback()
            raise
        else:
            connection.commit()
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self.connection() as connection:
            # journal_mode ist persistent in der DB-Datei, nicht pro Verbindung.
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS batches (
                    batch_id TEXT PRIMARY KEY,
                    logger_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    received_at TEXT,
                    created_at TEXT,
                    device_key TEXT,
                    UNIQUE(logger_id, sequence)
                )
                """
            )
            columns = {row[1] for row in connection.execute("PRAGMA table_info(batches)")}
            if "received_at" not in columns:
                connection.execute("ALTER TABLE batches ADD COLUMN received_at TEXT")
            if "created_at" not in columns:
                connection.execute("ALTER TABLE batches ADD COLUMN created_at TEXT")
                # Migration: created_at aus dem Payload nachziehen
                rows = connection.execute("SELECT batch_id, payload FROM batches").fetchall()
                for batch_id, payload in rows:
                    try:
                        data = json.loads(payload)
                        created_at = data.get("created_at", "")
                    except (json.JSONDecodeError, TypeError):
                        created_at = ""
                    connection.execute(
                        "UPDATE batches SET created_at = ? WHERE batch_id = ?",
                        (created_at, batch_id),
                    )
            if "device_key" not in columns:
                connection.execute("ALTER TABLE batches ADD COLUMN device_key TEXT")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_batches_created_at ON batches(created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_batches_device_key_created_at "
                "ON batches(device_key, created_at)"
            )

    def store(self, batch: Batch) -> str:
        data = batch.to_dict()
        payload = json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
        )
        received_at = datetime.now(UTC).isoformat()

        with self.connection() as connection:
            existing = connection.execute(
                "SELECT payload FROM batches WHERE batch_id = ?",
                (batch.batch_id,),
            ).fetchone()

            if existing is not None:
                if existing[0] == payload:
                    return "duplicate"
                return "conflict"

            existing = connection.execute(
                """
                SELECT payload FROM batches
                WHERE logger_id = ? AND sequence = ?
                """,
                (batch.logger_id, batch.sequence),
            ).fetchone()

            if existing is not None:
                return "conflict"

            device_key = _device_key_from_batch(data)

            connection.execute(
                """
                INSERT INTO batches (
                    batch_id,
                    logger_id,
                    sequence,
                    payload,
                    received_at,
                    created_at,
                    device_key
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch.batch_id,
                    batch.logger_id,
                    batch.sequence,
                    payload,
                    received_at,
                    batch.created_at,
                    device_key,
                ),
            )

        return "stored"

    def max_sequence(self) -> int | None:
        """Höchste vergebene Sequence, oder ``None`` bei leerer Tabelle.

        Grundlage für den Seed des ``SequenceStore``: Der Zähler lebt im
        Speicher und ist nach einem Neustart weg, die Datenbank kennt die
        vergebenen Nummern aber noch.

        Bewusst global statt pro ``logger_id``: Eine zu hohe Sequence
        überspringt Nummern und ist harmlos, eine zu niedrige kollidiert.
        """
        with self.connection() as connection:
            row = connection.execute("SELECT MAX(sequence) FROM batches").fetchone()
        return row[0] if row else None

    def backfill_device_key(self, batch_size: int = 1000) -> tuple[int, int, int]:
        """Setzt ``device_key`` für bestehende Zeilen nach.

        Idempotent: Es werden nur Zeilen mit ``NULL`` oder leerem
        ``device_key`` angefasst. Arbeitet in Batches, damit der RAM-Verbrauch
        unabhängig von der Datenmenge bleibt.

        Gibt ``(gesehen, aktualisiert, ohne_schluessel)`` zurück.
        """
        seen = 0
        updated = 0
        skipped = 0
        last_rowid = 0

        with self.connection() as connection:
            while True:
                rows = connection.execute(
                    "SELECT rowid, batch_id, payload FROM batches "
                    "WHERE (device_key IS NULL OR device_key = '') AND rowid > ? "
                    "ORDER BY rowid LIMIT ?",
                    (last_rowid, batch_size),
                ).fetchall()
                if not rows:
                    break
                for rowid, batch_id, payload in rows:
                    last_rowid = rowid
                    seen += 1
                    try:
                        data = json.loads(payload)
                    except (json.JSONDecodeError, TypeError):
                        skipped += 1
                        continue
                    device_key = _device_key_from_batch(data)
                    if not device_key:
                        skipped += 1
                        continue
                    connection.execute(
                        "UPDATE batches SET device_key = ? WHERE batch_id = ?",
                        (device_key, batch_id),
                    )
                    updated += 1
                connection.commit()

        return seen, updated, skipped

    def get(self, batch_id: str) -> Batch | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()

        if row is None:
            return None

        data = json.loads(row[0])

        measurements = {
            name: Measurement(**measurement)
            for name, measurement in data.pop("measurements", {}).items()
        }

        return Batch(
            **data,
            measurements=measurements,
        )

    def latest(self) -> Batch | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT payload FROM batches ORDER BY rowid DESC LIMIT 1"
            ).fetchone()

        if row is None:
            return None

        data = json.loads(row[0])

        measurements = {
            name: Measurement(**measurement)
            for name, measurement in data.pop("measurements", {}).items()
        }

        return Batch(
            **data,
            measurements=measurements,
        )

    def latest_received_at(self) -> str | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT received_at, payload FROM batches ORDER BY rowid DESC LIMIT 1"
            ).fetchone()

        if row is None:
            return None

        received_at, payload = row
        if received_at:
            return received_at

        # Fallback für bestehende Zeilen ohne received_at
        data = json.loads(payload)
        return data.get("created_at")

    def recent(self, hours: int = 24) -> list:
        cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT payload FROM batches ORDER BY rowid DESC LIMIT 1000"
            ).fetchall()
        batches = []
        for (payload,) in rows:
            data = json.loads(payload)
            if data.get("created_at", "") >= cutoff:
                measurements = {
                    name: Measurement(**measurement)
                    for name, measurement in data.pop("measurements", {}).items()
                }
                batches.append(Batch(**data, measurements=measurements))
        batches.reverse()
        return batches
