"""Walk through a scenario's ground-truth sheet and stamp each step's time.

For each step with an empty local_time it shows what to do, then waits. Press
Enter the moment you click (or the moment a Kali command returns). The PC
clock time is written straight back into the CSV after every step, so a crash
loses nothing. Type a note before Enter to add it to the notes column; type
"skip" to leave a step blank (say why in the notes afterwards).

Automation rows (method = automation) are not prompted: they take the time of
the step that triggers them, as in case01.

Usage:
    python scenarios\\log_steps.py scenarios\\case02_shared_ground_truth.csv
"""
from __future__ import annotations

import csv
import sys
from datetime import datetime
from pathlib import Path


def save(path: Path, fields: list[str], rows: list[dict]):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    path = Path(sys.argv[1])
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields, rows = list(reader.fieldnames or []), list(reader)

    print(f"{path.name}: {len(rows)} steps. Ctrl+C stops; finished steps are already saved.\n")
    last_time = ""
    for r in rows:
        if r["local_time"].strip():
            last_time = r["local_time"]
            continue
        if r["method"].strip().lower() == "automation":
            r["local_time"] = last_time
            print(f"  step {r['step']}: automation, time taken from previous step ({last_time})")
            save(path, fields, rows)
            continue
        print(f"Step {r['step']}: {r['actual_person']} as {r['logged_in_account'] or '-'} "
              f"via {r['method']}")
        print(f"    {r['entity_id']} -> {r['action']}    ({r['notes']})")
        try:
            note = input("    Enter when done > ").strip()
        except KeyboardInterrupt:
            print("\nStopped.")
            return 1
        if note.lower() == "skip":
            print("    skipped\n")
            continue
        now = datetime.now()
        r["local_time"] = now.strftime("%Y-%m-%d %H:%M:%S.") + f"{now.microsecond // 1000:03d}"
        if note:
            r["notes"] = f"{r['notes']}; {note}" if r["notes"] else note
        last_time = r["local_time"]
        save(path, fields, rows)
        print(f"    logged {r['local_time']}\n")
    print("All steps logged.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
