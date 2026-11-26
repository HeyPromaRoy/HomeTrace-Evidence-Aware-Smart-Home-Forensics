"""Print the tables, columns and row counts of a Home Assistant recorder DB.

Opens the database read-only. Run this first on any new evidence so you know
which schema version and columns you are dealing with.

Usage:
    python inspect_schema.py <path\\to\\home-assistant_v2.db>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from timeline import open_readonly  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    con = open_readonly(Path(sys.argv[1]))
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    try:
        ver = con.execute(
            "SELECT schema_version, changed FROM schema_changes "
            "ORDER BY change_id DESC LIMIT 1").fetchone()
        print(f"Recorder schema version: {ver[0]} (changed {ver[1]})\n")
    except Exception:
        print("Recorder schema version: unknown (no schema_changes table)\n")
    for t in tables:
        n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        cols = [f"{c[1]} {c[2]}".strip() for c in con.execute(f'PRAGMA table_info("{t}")')]
        print(f"{t}  ({n} rows)")
        for c in cols:
            print(f"    {c}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
