#!/usr/bin/env python3
"""Einmaliger Backfill: setzt ``device_key`` für bestehende Batches.

Idempotent — es werden nur Zeilen mit ``NULL`` oder leerem ``device_key``
angefasst. Arbeitet in Batches, damit der RAM-Verbrauch unabhängig von der
Datenmenge bleibt.

Aufruf (aus dem Repo)::

    python3 scripts/backfill_device_key.py /var/lib/otterpi-smarthome/smarthome.sqlite3
"""

import sys
from pathlib import Path

_REPO_SRC = Path(__file__).resolve().parent.parent / "src" / "otterpi_smarthome"
sys.path.insert(0, str(_REPO_SRC))
sys.path.insert(0, str(_REPO_SRC / "model"))

from otterpi_store import BatchStore  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <path-to-smarthome.sqlite3>", file=sys.stderr)
        return 2

    path = Path(sys.argv[1])
    if not path.exists():
        print(f"Database not found: {path}", file=sys.stderr)
        return 1

    print(f"Backfilling device_key in {path}")
    store = BatchStore(path)
    seen, updated, skipped = store.backfill_device_key()
    print(f"Done: {seen} rows seen, {updated} updated, {skipped} without key")
    return 0

if __name__ == "__main__":
    sys.exit(main())