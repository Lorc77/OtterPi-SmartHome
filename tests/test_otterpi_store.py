import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

from model.batch import Batch
from model.measurement import Measurement
from otterpi_store import BatchStore
from sequence_store import SequenceStore


def test_batch_store_persists_batch(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")

    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    assert store.store(batch) == "stored"
    assert store.get(batch.batch_id).to_dict() == batch.to_dict()


def test_batch_store_accepts_identical_duplicate(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")

    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    assert store.store(batch) == "stored"
    assert store.store(batch) == "duplicate"


def test_batch_store_rejects_same_batch_id_with_different_content(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")

    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    assert store.store(batch) == "stored"

    conflicting_batch = batch.__class__(
        batch_id=batch.batch_id,
        logger_id=batch.logger_id,
        sequence=batch.sequence,
        created_at=batch.created_at,
        schema_version=batch.schema_version,
        system={"test": "conflict"},
        memory=batch.memory,
        measurements=batch.measurements,
    )

    assert conflicting_batch.to_dict() != batch.to_dict()
    assert store.store(conflicting_batch) == "conflict"


def test_batch_store_rejects_same_sequence_with_different_batch_id(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")

    first = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    assert store.store(first) == "stored"

    conflicting_batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )
    conflicting_batch = conflicting_batch.__class__(
        batch_id=conflicting_batch.batch_id,
        logger_id=first.logger_id,
        sequence=first.sequence,
        created_at=conflicting_batch.created_at,
        schema_version=conflicting_batch.schema_version,
        measurements=conflicting_batch.measurements,
        system=conflicting_batch.system,
        memory=conflicting_batch.memory,
    )

    assert store.store(conflicting_batch) == "conflict"


def test_batch_store_uses_wal(tmp_path):
    store = BatchStore(tmp_path / "otter.db")

    with store._connect() as connection:
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]

        synchronous = connection.execute("PRAGMA synchronous").fetchone()[0]

    assert journal_mode.lower() == "wal"
    assert synchronous == 1


def test_batch_store_latest_returns_newest(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")

    first = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )
    second = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    store.store(first)
    store.store(second)

    assert store.latest().to_dict() == second.to_dict()


def test_batch_store_latest_empty(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    assert store.latest() is None


def test_batch_store_recent_returns_batches_in_window(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")

    first = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )
    second = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    store.store(first)
    store.store(second)

    recent = store.recent(hours=24)
    assert len(recent) == 2
    assert recent[0].to_dict() == first.to_dict()
    assert recent[1].to_dict() == second.to_dict()


def test_batch_store_recent_empty(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    assert store.recent(hours=24) == []


def test_batch_store_sets_received_at(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")

    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )
    store.store(batch)

    received_at = store.latest_received_at()
    assert received_at is not None
    datetime.fromisoformat(received_at)


def test_batch_store_latest_received_at_empty(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    assert store.latest_received_at() is None


def test_batch_store_latest_received_at_fallback_to_created_at(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")
    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    # Simuliere eine alte Zeile ohne received_at
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload) VALUES (?, ?, ?, ?)",
            (
                batch.batch_id,
                batch.logger_id,
                batch.sequence,
                json.dumps(batch.to_dict()),
            ),
        )

    assert store.latest_received_at() == batch.created_at


def test_store_sets_created_at(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")
    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    store.store(batch)

    with sqlite3.connect(store.path) as conn:
        row = conn.execute(
            "SELECT created_at FROM batches WHERE batch_id = ?",
            (batch.batch_id,),
        ).fetchone()
    assert row is not None
    assert row[0] == batch.created_at


def test_migration_adds_created_at(tmp_path):
    """Bestehende Zeilen ohne created_at werden beim Start nachgezogen."""
    db_path = tmp_path / "otter.db"
    # Alte DB ohne created_at-Spalte simulieren
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE batches (
                batch_id TEXT PRIMARY KEY,
                logger_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                payload TEXT NOT NULL,
                received_at TEXT,
                UNIQUE(logger_id, sequence)
            )
            """
        )
        payload = json.dumps(
            {
                "schema_version": "1.0",
                "batch_id": "old-batch",
                "logger_id": "logger-001",
                "sequence": 0,
                "created_at": "2026-11-01T12:00:00+00:00",
            }
        )
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload) VALUES (?, ?, ?, ?)",
            ("old-batch", "logger-001", 0, payload),
        )

    # BatchStore initialisieren → Migration läuft
    store = BatchStore(db_path)

    with sqlite3.connect(store.path) as conn:
        row = conn.execute(
            "SELECT created_at FROM batches WHERE batch_id = ?",
            ("old-batch",),
        ).fetchone()
    assert row is not None
    assert row[0] == "2026-11-01T12:00:00+00:00"


def test_created_at_index_exists(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    with sqlite3.connect(store.path) as conn:
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(batches)").fetchall()}
    assert "idx_batches_created_at" in indexes


def test_store_sets_device_key(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore(tmp_path / "sequence")
    measurement = Measurement(
        value=23.5,
        unit="celsius",
        measured_at=datetime.now(UTC).isoformat(),
        validity="valid",
        source="test",
    )
    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=sequence_store.next(),
        created_at=datetime.now(UTC).isoformat(),
        measurements={"weatherhub_test01.temperature_1": measurement},
    )

    store.store(batch)

    with sqlite3.connect(store.path) as conn:
        row = conn.execute(
            "SELECT device_key FROM batches WHERE batch_id = ?",
            (batch.batch_id,),
        ).fetchone()
    assert row is not None
    assert row[0] == "weatherhub_test01"


def test_migration_adds_device_key(tmp_path):
    """Bestehende Zeilen ohne device_key werden beim Start nachgezogen."""
    db_path = tmp_path / "otter.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE batches (
                batch_id TEXT PRIMARY KEY,
                logger_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                payload TEXT NOT NULL,
                received_at TEXT,
                created_at TEXT,
                UNIQUE(logger_id, sequence)
            )
            """
        )
        payload = json.dumps(
            {
                "schema_version": "1.0",
                "batch_id": "old-batch",
                "logger_id": "logger-001",
                "sequence": 0,
                "created_at": "2026-11-01T12:00:00+00:00",
                "measurements": {
                    "weatherhub_test01.temperature_1": {
                        "value": 23.5,
                        "unit": "celsius",
                        "measured_at": "2026-11-01T12:00:00+00:00",
                        "validity": "valid",
                        "source": "test",
                    }
                },
            }
        )
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload) VALUES (?, ?, ?, ?)",
            ("old-batch", "logger-001", 0, payload),
        )

    store = BatchStore(db_path)

    with sqlite3.connect(store.path) as conn:
        row = conn.execute(
            "SELECT device_key FROM batches WHERE batch_id = ?",
            ("old-batch",),
        ).fetchone()
    assert row is not None
    assert row[0] == "weatherhub_test01"
