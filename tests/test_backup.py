"""Tests für das NAS-Backup."""

import sqlite3

import backup
from backup import _backup_database


def _make_db(path):
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE t (value INTEGER)")
        conn.execute("INSERT INTO t VALUES (42)")


def test_backup_writes_dump(tmp_path):
    src = tmp_path / "src.sqlite3"
    _make_db(src)
    dst = tmp_path / "backup.sql"

    _backup_database(src, dst)

    assert dst.exists()
    content = dst.read_text(encoding="utf-8")
    assert "CREATE TABLE" in content
    assert "42" in content
    assert not (tmp_path / "backup.sql.tmp").exists()


def test_backup_leaves_no_partial_file_on_error(tmp_path, monkeypatch):
    src = tmp_path / "src.sqlite3"
    _make_db(src)
    dst = tmp_path / "backup.sql"

    def _boom(*args, **kwargs):
        raise OSError("replace failed")

    monkeypatch.setattr(backup.os, "replace", _boom)

    try:
        _backup_database(src, dst)
    except OSError:
        pass

    assert not dst.exists()
    assert not (tmp_path / "backup.sql.tmp").exists()


def test_backup_archive_copies_files(tmp_path):
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    (archive_dir / "otterpi-smarthome_batches_2025-10.json.gz").write_bytes(b"dummy")

    dst_dir = tmp_path / "backup_archive"
    copied = backup._backup_archive(archive_dir, dst_dir)

    assert copied == 1
    assert (dst_dir / "otterpi-smarthome_batches_2025-10.json.gz").exists()
    assert not (dst_dir / "otterpi-smarthome_batches_2025-10.json.gz.tmp").exists()


def test_backup_archive_skips_unchanged(tmp_path):
    archive_dir = tmp_path / "archive"
    archive_dir.mkdir()
    (archive_dir / "a.json.gz").write_bytes(b"dummy")

    dst_dir = tmp_path / "backup_archive"
    assert backup._backup_archive(archive_dir, dst_dir) == 1
    assert backup._backup_archive(archive_dir, dst_dir) == 0


def test_backup_archive_skips_missing_dir(tmp_path):
    dst_dir = tmp_path / "backup_archive"
    assert backup._backup_archive(tmp_path / "does-not-exist", dst_dir) == 0
    assert not dst_dir.exists()
