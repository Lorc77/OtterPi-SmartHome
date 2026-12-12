import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from model.batch import Batch
from model.measurement import Measurement
from otterpi_store import BatchStore
from sequence_store import SequenceStore


def test_batch_store_persists_batch(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore()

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
    sequence_store = SequenceStore()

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
    sequence_store = SequenceStore()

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
    sequence_store = SequenceStore()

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

    with store.connection() as connection:
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]

        synchronous = connection.execute("PRAGMA synchronous").fetchone()[0]

    assert journal_mode.lower() == "wal"
    assert synchronous == 1


def test_batch_store_latest_returns_newest(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore()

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
    sequence_store = SequenceStore()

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
    sequence_store = SequenceStore()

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
    sequence_store = SequenceStore()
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
    sequence_store = SequenceStore()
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


def test_connect_closes_connection(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    with store.connection() as connection:
        connection.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_connect_commits_writes(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    with store.connection() as connection:
        connection.execute("CREATE TABLE probe (value INTEGER)")
        connection.execute("INSERT INTO probe VALUES (42)")
    with store.connection() as connection:
        row = connection.execute("SELECT value FROM probe").fetchone()
    assert row[0] == 42


def test_store_sets_device_key_from_measurements(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    now = datetime.now(UTC).isoformat()
    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=1,
        created_at=now,
        measurements={
            "weatherhub_abc.temperature": Measurement(
                value=20.0,
                unit="celsius",
                measured_at=now,
                validity="valid",
                source="weatherhub",
            )
        },
    )
    store.store(batch)
    with sqlite3.connect(store.path) as conn:
        row = conn.execute(
            "SELECT device_key FROM batches WHERE batch_id = ?",
            (batch.batch_id,),
        ).fetchone()
    assert row[0] == "weatherhub_abc"


def test_store_sets_device_key_from_states(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=1,
        created_at=datetime.now(UTC).isoformat(),
        states={"weatherhub_id10": {"contact_open": True}},
    )
    store.store(batch)
    with sqlite3.connect(store.path) as conn:
        row = conn.execute(
            "SELECT device_key FROM batches WHERE batch_id = ?",
            (batch.batch_id,),
        ).fetchone()
    assert row[0] == "weatherhub_id10"


def test_migration_adds_device_key(tmp_path):
    path = tmp_path / "otter.db"
    with sqlite3.connect(path) as conn:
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
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("b1", "logger-001", 1, json.dumps({}), "2026-01-01T00:00:00+00:00"),
        )
    store = BatchStore(path)
    with sqlite3.connect(store.path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(batches)")}
    assert "device_key" in columns


def test_backfill_sets_device_key(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "b1",
                "logger-001",
                1,
                json.dumps({"measurements": {"weatherhub_abc.temperature": {"value": 20.0}}}),
                now,
            ),
        )
    assert store.backfill_device_key() == (1, 1, 0)
    with sqlite3.connect(store.path) as conn:
        row = conn.execute("SELECT device_key FROM batches WHERE batch_id = 'b1'").fetchone()
    assert row[0] == "weatherhub_abc"


def test_backfill_is_idempotent(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "b1",
                "logger-001",
                1,
                json.dumps({"states": {"weatherhub_id10": {"contact_open": True}}}),
                now,
            ),
        )
    assert store.backfill_device_key() == (1, 1, 0)
    assert store.backfill_device_key() == (0, 0, 0)


def test_backfill_skips_rows_without_key(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(store.path) as conn:
        conn.execute(
            "INSERT INTO batches (batch_id, logger_id, sequence, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("b1", "logger-001", 1, json.dumps({}), now),
        )
    assert store.backfill_device_key() == (1, 0, 1)


def test_max_sequence_empty(tmp_path):
    store = BatchStore(tmp_path / "otter.db")

    assert store.max_sequence() is None


def test_max_sequence_returns_highest(tmp_path):
    store = BatchStore(tmp_path / "otter.db")
    sequence_store = SequenceStore()

    for _ in range(3):
        store.store(
            Batch(
                batch_id=str(uuid4()),
                logger_id="logger-001",
                sequence=sequence_store.next(),
                created_at=datetime.now(UTC).isoformat(),
            )
        )

    assert store.max_sequence() == 2


def test_restore_continues_sequence_from_database(tmp_path):
    """Der eigentliche Fall: DB da, Zähler im Speicher weg."""
    db = tmp_path / "otter.db"

    store = BatchStore(db)
    sequence_store = SequenceStore()
    for _ in range(3):
        store.store(
            Batch(
                batch_id=str(uuid4()),
                logger_id="logger-001",
                sequence=sequence_store.next(),
                created_at=datetime.now(UTC).isoformat(),
            )
        )

    # Neustart: neuer Zähler, Seed aus der Datenbank.
    restored_store = BatchStore(db)
    restored_sequence = SequenceStore(seed=restored_store.max_sequence() + 1)
    batch = Batch(
        batch_id=str(uuid4()),
        logger_id="logger-001",
        sequence=restored_sequence.next(),
        created_at=datetime.now(UTC).isoformat(),
    )

    assert restored_store.store(batch) == "stored"
