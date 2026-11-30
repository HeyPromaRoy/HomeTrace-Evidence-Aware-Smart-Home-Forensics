"""Tamper test: make labelled, edited copies of a recorder DB and run the tamper
checks on each one.

The source DB is never written. It is copied to a temp folder first (through
timeline.open_readonly), and every edit is made on a copy in <out folder>.
The copies hold real case data, so <out folder> must stay out of git
(tests/tamper/ is in .gitignore).

Rows to edit are found from the scenario's ground truth (entity + nearest time).

Usage:
    python tests\\tamper_test.py <home-assistant_v2.db> <ground_truth.csv> <out folder>

Writes <out folder>\\tNN_*.db, labels.csv and results.csv / results.md.
"""
from __future__ import annotations

import csv
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hometrace"))
from timeline import open_readonly   # noqa: E402
from tamper import check             # noqa: E402

TZ = "America/New_York"


def new_ulid(ts: float) -> bytes:
    return int(ts * 1000).to_bytes(6, "big") + os.urandom(10)


def retime_ulid(b: bytes, ts: float) -> bytes:
    return int(ts * 1000).to_bytes(6, "big") + b[6:]


def step_row(con, gt: dict, tz) -> dict:
    """The state row for a ground-truth step: same entity and value, nearest time."""
    t = datetime.fromisoformat(gt["local_time"]).replace(tzinfo=tz).timestamp()
    rows = con.execute(
        "SELECT s.*, m.entity_id AS ent FROM states s JOIN states_meta m USING(metadata_id) "
        "WHERE m.entity_id = ? ORDER BY ABS(s.last_updated_ts - ?) LIMIT 5", (gt["entity_id"], t)).fetchall()
    for r in rows:
        try:
            same = float(r["state"]) == float(gt["action"])
        except ValueError:
            same = r["state"] == gt["action"]
        if same and abs(r["last_updated_ts"] - t) < 15:
            return dict(r)
    raise SystemExit(f"No row for step {gt['step']} ({gt['entity_id']} → {gt['action']})")


def next_of(con, state_id: int):
    return con.execute("SELECT state_id FROM states WHERE old_state_id = ?", (state_id,)).fetchone()


def ctx_event(con, ctx: bytes):
    return con.execute("SELECT event_id FROM events WHERE context_id_bin = ?", (ctx,)).fetchone()


# Each edit: (name, what was done, what an analyst would expect, function(con, steps))

def delete_row(con, s):
    con.execute("DELETE FROM states WHERE state_id = ?", (s[4]["state_id"],))


def delete_relink(con, s):
    r = s[4]
    con.execute("UPDATE states SET old_state_id = ? WHERE old_state_id = ?", (r["old_state_id"], r["state_id"]))
    con.execute("DELETE FROM states WHERE state_id = ?", (r["state_id"],))


def delete_relink_event(con, s):
    delete_relink(con, s)
    con.execute("DELETE FROM events WHERE context_id_bin = ?", (s[4]["context_id_bin"],))


def delete_tail(con, s):
    # wipe everything written after the Night Lock fired
    cut = s[8]["last_updated_ts"] - 1
    con.execute("UPDATE states SET old_state_id = NULL WHERE old_state_id IN "
                "(SELECT state_id FROM states WHERE last_updated_ts >= ?)", (cut,))
    con.execute("DELETE FROM states WHERE last_updated_ts >= ?", (cut,))
    con.execute("DELETE FROM events WHERE time_fired_ts >= ?", (cut,))


def swap_user_state(con, s):
    con.execute("UPDATE states SET context_user_id_bin = ? WHERE state_id = ?",
                (s[2]["context_user_id_bin"], s[6]["state_id"]))


def swap_user_both(con, s):
    swap_user_state(con, s)
    con.execute("UPDATE events SET context_user_id_bin = ? WHERE context_id_bin = ?",
                (s[2]["context_user_id_bin"], s[6]["context_id_bin"]))


def shift_hour(con, s):
    con.execute("UPDATE states SET last_updated_ts = last_updated_ts - 3600 WHERE state_id = ?",
                (s[4]["state_id"],))


def shift_small_consistent(con, s):
    # move the unlock 5 s later, rewriting every place its time is stored
    r, d = s[4], 5.0
    old_ctx = r["context_id_bin"]
    new_ctx = retime_ulid(old_ctx, int.from_bytes(old_ctx[:6], "big") / 1000 + d)
    con.execute("UPDATE states SET last_updated_ts = last_updated_ts + ?, context_id_bin = ? WHERE state_id = ?",
                (d, new_ctx, r["state_id"]))
    con.execute("UPDATE events SET time_fired_ts = time_fired_ts + ?, context_id_bin = ? WHERE context_id_bin = ?",
                (d, new_ctx, old_ctx))
    for t in ("states", "events"):
        con.execute(f"UPDATE {t} SET context_parent_id_bin = ? WHERE context_parent_id_bin = ?", (new_ctx, old_ctx))


def edit_value(con, s):
    con.execute("UPDATE states SET state = '75.0' WHERE state_id = ?", (s[6]["state_id"],))


def hide_unlock(con, s):
    con.execute("UPDATE states SET state = 'on' WHERE state_id = ?", (s[4]["state_id"],))


def _garage(con):
    m = con.execute("SELECT metadata_id FROM states_meta WHERE entity_id = 'input_boolean.garage_door'").fetchone()
    last = con.execute("SELECT state_id, state FROM states WHERE metadata_id = ? ORDER BY state_id DESC LIMIT 1",
                       (m[0],)).fetchone()
    return m[0], last


def insert_state(con, s, with_event=False):
    meta, last = _garage(con)
    t = s[6]["last_updated_ts"] + 30
    ctx = new_ulid(t)
    user = s[6]["context_user_id_bin"]
    if with_event:
        et = con.execute("SELECT event_type_id FROM event_types WHERE event_type = 'call_service'").fetchone()[0]
        con.execute("INSERT INTO events (origin_idx, time_fired_ts, context_id_bin, context_user_id_bin, "
                    "event_type_id) VALUES (0, ?, ?, ?, ?)", (t, ctx, user, et))
    con.execute("INSERT INTO states (state, last_updated_ts, old_state_id, origin_idx, context_id_bin, "
                "context_user_id_bin, metadata_id) VALUES (?, ?, ?, 0, ?, ?, ?)",
                ("off" if last["state"] == "on" else "on", t, last["state_id"], ctx, user, meta))


EDITS = [
    ("t00_clean", "No edit (clean copy)", "no flags", None),
    ("t01_delete_row", "Delete resident_a's unlock (step 4)", "caught", delete_row),
    ("t02_delete_relink", "Delete step 4 and re-link the next row's old_state_id", "caught", delete_relink),
    ("t03_delete_relink_event", "Delete step 4, re-link, and delete its call_service event", "caught",
     delete_relink_event),
    ("t04_delete_tail", "Delete every state and event from the Night Lock (step 8) onward", "caught",
     delete_tail),
    ("t05_swap_user_state", "Change step 6's user from resident_b to analyst on the state only", "caught",
     swap_user_state),
    ("t06_swap_user_both", "Change step 6's user on the state and its call_service event", "caught",
     swap_user_both),
    ("t07_shift_hour", "Move step 4 one hour earlier (last_updated_ts only)", "caught", shift_hour),
    ("t08_shift_small", "Move step 4 five seconds later, rewriting the time in every field and context ID",
     "caught", shift_small_consistent),
    ("t09_edit_value", "Change step 6's thermostat value 72 → 75", "caught", edit_value),
    ("t10_hide_unlock", "Change step 4's value off → on (hides the unlock)", "caught", hide_unlock),
    ("t11_insert_state", "Append a fake resident_b garage-door change (state row only)", "caught",
     lambda c, s: insert_state(c, s, False)),
    ("t12_insert_state_event", "Append a fake garage-door change with a matching call_service event",
     "caught", lambda c, s: insert_state(c, s, True)),
]


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 1
    src, gt_path, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(TZ)
    out.mkdir(parents=True, exist_ok=True)

    base = out / "_base.db"
    if base.exists():
        base.unlink()
    ro = open_readonly(src)
    dst = sqlite3.connect(base)
    ro.backup(dst)
    dst.execute("PRAGMA journal_mode=DELETE")
    dst.close()
    ro.close()

    with gt_path.open(encoding="utf-8-sig", newline="") as f:
        gt = {int(r["step"]): r for r in csv.DictReader(f)}

    results = []
    clean_warns: set[str] = set()
    for name, what, expect, fn in EDITS:
        db = out / f"{name}.db"
        shutil.copy(base, db)
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        steps = {n: step_row(con, g, tz) for n, g in gt.items()}
        if fn:
            fn(con, steps)
        con.commit()
        con.close()
        rep = check(open_readonly(db))
        checks = sorted({f["check"] for f in rep.flags})
        warns = {f"{w['check']}: {x}" for w in rep.warnings for x in w["examples"]}
        if fn is None:
            clean_warns = warns   # warnings already in the untouched DB are not caused by the edit
        new_warns = sorted({w.split(":")[0] for w in warns - clean_warns})
        if fn is None:
            result = "FALSE ALARM" if checks else "clean (correct)"
        else:
            result = "caught" if checks else "warned" if new_warns else "NOT caught"
        results.append({"copy": name, "edit": what, "flags": len(rep.flags),
                        "checks_fired": ", ".join(checks + [f"{w} (warn)" for w in new_warns]) or "-",
                        "result": result})
    base.unlink()

    with (out / "results.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    md = ["| Copy | Edit | Result | Checks that fired |", "|---|---|---|---|"]
    md += [f"| {r['copy']} | {r['edit']} | {r['result']} | {r['checks_fired']} |" for r in results]
    (out / "results.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(md))
    caught = sum(1 for r in results[1:] if r["result"] == "caught")
    warned = sum(1 for r in results[1:] if r["result"] == "warned")
    print(f"\n{caught} of {len(results) - 1} edits caught, {warned} warned only; "
          f"clean copy: {results[0]['result']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
