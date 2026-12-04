"""HomeTrace tamper checks: look inside a recorder database for signs that rows
were deleted, edited or inserted after Home Assistant wrote them.

These are consistency checks, not proof. A clean result means none of the
checks below found anything, not that the DB is untouched. Each check was
calibrated on the clean case00 and case01 databases (see thresholds).

FLAG = should not happen in a DB that only Home Assistant wrote.
WARN = happens with tampering, but also has an innocent cause.
Checks:
    integrity       PRAGMA integrity_check
    id gaps         missing state_id / event_id values inside the range
    state chain     old_state_id points to a missing row, another entity, or a later row;
                    two rows claim the same previous state
    time order      record time runs backwards against row order beyond a threshold
    context time    record time doesn't fit the time inside its context ULID
    user context    a state carries a user ID but no event in that context has the same user
    last_changed    value and last_changed disagree (changed but not marked, or marked but same)
    heartbeat (WARN) a cleanly closed recorder run is missing its 5-minute statistics events
Info only (normal in clean data, so never flagged):
    freelist pages, purged low IDs, user service calls with no state change

Usage:
    python tamper.py <home-assistant_v2.db> [--out findings.json]
Exit code: 0 no flags, 3 flags found.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from timeline import open_readonly, has_table, columns, sha256, ulid_from_bytes

# clean case00/case01: states ran back by at most 4.8 s (restored states at startup),
# events never; state time minus context ULID time was 0 to 4.9 s, events under 0.06 s
STATE_BACKWARDS_S = 10.0
EVENT_BACKWARDS_S = 1.0
STATE_AFTER_CTX_S = 60.0
EVENT_AFTER_CTX_S = 5.0
BEFORE_CTX_S = 1.0          # a record can't be older than the context that caused it
HEARTBEAT_GAP_S = 11 * 60   # beats every 5 min; allow one late beat plus start/stop slack
MAX_LISTED = 10


def ulid_time(b: bytes | None) -> float | None:
    if not b or len(b) != 16:
        return None
    return int.from_bytes(b[:6], "big") / 1000


def iso(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="milliseconds") if ts else ""


class Report:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, level: str, check: str, detail: str, rows: list | None = None):
        rows = rows or []
        self.items.append({"level": level, "check": check, "detail": detail,
                           "count": len(rows), "examples": rows[:MAX_LISTED]})

    @property
    def flags(self):
        return [i for i in self.items if i["level"] == "FLAG"]

    @property
    def warnings(self):
        return [i for i in self.items if i["level"] == "WARN"]


def id_gaps(con, rep: Report, table: str, key: str):
    ids = [r[0] for r in con.execute(f"SELECT {key} FROM {table} ORDER BY {key}")]
    if not ids:
        return
    gaps = [f"{a + 1}" if b - a == 2 else f"{a + 1}–{b - 1}" for a, b in zip(ids, ids[1:]) if b - a > 1]
    missing = sum(b - a - 1 for a, b in zip(ids, ids[1:]) if b - a > 1)
    if gaps:
        rep.add("FLAG", "id gaps", f"{table}: {missing} {key} value(s) missing inside "
                f"{ids[0]}–{ids[-1]}. Home Assistant's purge removes the oldest rows, not rows in "
                "the middle, so these rows were most likely deleted.", gaps)
    if ids[0] > 1:
        rep.add("info", "purged ids", f"{table}: lowest {key} is {ids[0]}. Rows before it were "
                "removed, usually by the recorder's normal purge (keep_days).")


def heartbeat(con, rep: Report, events: list[dict]):
    """The recorder logs recorder_5min_statistics_generated every 5 min while it runs.
    Inside a run that closed cleanly, a missing beat means records were cut out."""
    beats = sorted(e["time_fired_ts"] for e in events
                   if e["etype"] == "recorder_5min_statistics_generated" and e["time_fired_ts"])
    if not beats or not has_table(con, "recorder_runs"):
        return
    has_ci = "closed_incorrect" in columns(con, "recorder_runs")
    from timeline import to_utc
    bad = []
    for r in con.execute("SELECT * FROM recorder_runs ORDER BY start"):
        st, en = to_utc(None, r["start"]), to_utc(None, r["end"])
        if en is None or (has_ci and r["closed_incorrect"]):
            continue    # crashed or open run: its end is not a real shutdown time
        st, en = st.timestamp(), en.timestamp()
        inside = [b for b in beats if st <= b <= en]
        # first beat can take up to 5 min after start, last up to 5 min before stop
        points = [st] + inside + [en]
        for a, b in zip(points, points[1:]):
            if b - a > HEARTBEAT_GAP_S:
                bad.append(f"run {r['run_id']}: no 5-min statistics event from {iso(a)} to {iso(b)} "
                           f"({(b - a) / 60:.0f} min)")
    if bad:
        # case00 run 5 does this with no tampering (the VM was paused while the host slept)
        rep.add("WARN", "heartbeat", "Within a recorder run that shut down cleanly, the 5-minute "
                "statistics events stop for longer than expected. Either the host was asleep or the "
                "VM paused (Home Assistant froze and resumed), or records from this window were "
                "deleted. The database alone cannot tell which; check host logs.", bad)


def check(con) -> Report:
    rep = Report()
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    if ok != "ok":
        rep.add("FLAG", "integrity", f"SQLite integrity_check: {ok}")
    free = con.execute("PRAGMA freelist_count").fetchone()[0]
    if free:
        rep.add("info", "freelist", f"{free} free page(s). Deleted data can leave free pages; "
                "the recorder's own purge does this too, so this alone means little. Free pages "
                "may still hold deleted records (carving is out of scope).")

    id_gaps(con, rep, "states", "state_id")
    id_gaps(con, rep, "events", "event_id")

    scols = columns(con, "states")
    meta = {}
    if has_table(con, "states_meta"):
        meta = {r[0]: r[1] for r in con.execute("SELECT metadata_id, entity_id FROM states_meta")}
    states = [dict(r) for r in con.execute(
        "SELECT state_id, metadata_id, state, last_updated_ts, last_changed_ts, old_state_id, "
        "context_id_bin, context_user_id_bin FROM states ORDER BY state_id")] \
        if {"last_updated_ts", "context_id_bin", "metadata_id"} <= scols else []
    if not states:
        rep.add("info", "skipped", "states table is not in the current recorder layout; "
                "row-level checks skipped.")
        return rep
    by_id = {s["state_id"]: s for s in states}
    ent = lambda s: meta.get(s["metadata_id"], f"metadata_id={s['metadata_id']}")

    # ---- state chain ----
    missing, other, later, lc = [], [], [], []
    pointed = Counter(s["old_state_id"] for s in states if s["old_state_id"] is not None)
    for s in states:
        o = s["old_state_id"]
        if o is None:
            continue
        old = by_id.get(o)
        if old is None:
            missing.append(f"state_id={s['state_id']} ({ent(s)}) → missing {o}")
            continue
        if old["metadata_id"] != s["metadata_id"]:
            other.append(f"state_id={s['state_id']} ({ent(s)}) → {o} ({ent(old)})")
        if old["last_updated_ts"] > s["last_updated_ts"] + 0.001:
            later.append(f"state_id={s['state_id']} ({ent(s)}) at {iso(s['last_updated_ts'])} → "
                         f"{o} at {iso(old['last_updated_ts'])}")
        # NULL last_changed_ts means "same as last_updated"
        if (old["state"] != s["state"] and s["last_changed_ts"] is not None
                and abs(s["last_changed_ts"] - s["last_updated_ts"]) > 0.001):
            lc.append(f"state_id={s['state_id']} ({ent(s)}) {old['state']} → {s['state']}")
        # NULL also says "the value changed now", which can't be true if the value is the same;
        # skip rows within 1 s of the previous one (an entity re-created at startup does this)
        if (old["state"] == s["state"] and s["last_changed_ts"] is None
                and s["last_updated_ts"] - old["last_updated_ts"] > 1.0):
            lc.append(f"state_id={s['state_id']} ({ent(s)}) {old['state']} → {s['state']} "
                      "marked as a change")
    shared = [f"old_state_id={o} claimed by {n} rows" for o, n in pointed.items() if n > 1]
    if missing:
        rep.add("FLAG", "state chain", "Rows point to a previous state that no longer exists "
                "(that row was deleted).", missing)
    if other:
        rep.add("FLAG", "state chain", "Rows point to a previous state of a different entity.", other)
    if later:
        rep.add("FLAG", "state chain", "Rows point to a previous state with a later time "
                "(one of the two times was edited).", later)
    if shared:
        rep.add("FLAG", "state chain", "Two rows claim the same previous state (a row was "
                "inserted, or one was deleted and the chain re-linked).", shared)
    if lc:
        rep.add("FLAG", "last_changed", "The value and last_changed disagree: either the value "
                "differs from the previous state but last_changed is older, or the value is the "
                "same but the row is marked as a change. Home Assistant sets them together, so the "
                "value or a time was edited.", lc)

    # ---- time order ----
    back, mx, mx_id = [], 0.0, None
    for s in states:
        t = s["last_updated_ts"]
        if t < mx - STATE_BACKWARDS_S:
            back.append(f"state_id={s['state_id']} ({ent(s)}) at {iso(t)} is {mx - t:.0f} s "
                        f"before state_id={mx_id}")
        if t > mx:
            mx, mx_id = t, s["state_id"]
    if back:
        rep.add("FLAG", "time order", f"State rows whose time is more than {STATE_BACKWARDS_S:.0f} s "
                "earlier than a row written before them. Home Assistant writes rows in time order.", back)

    ecols = columns(con, "events")
    events = []
    if {"time_fired_ts", "context_id_bin"} <= ecols:
        tj = ("LEFT JOIN event_types t ON t.event_type_id = e.event_type_id"
              if "event_type_id" in ecols and has_table(con, "event_types") else "")
        texpr = "t.event_type" if tj else "e.event_type"
        events = [dict(r) for r in con.execute(
            f"SELECT e.event_id, e.time_fired_ts, e.context_id_bin, e.context_user_id_bin, "
            f"{texpr} AS etype FROM events e {tj} ORDER BY e.event_id")]
    back, mx, mx_id = [], 0.0, None
    for e in events:
        t = e["time_fired_ts"] or 0
        if t < mx - EVENT_BACKWARDS_S:
            back.append(f"event_id={e['event_id']} ({e['etype']}) at {iso(t)} is {mx - t:.0f} s "
                        f"before event_id={mx_id}")
        if t > mx:
            mx, mx_id = t, e["event_id"]
    if back:
        rep.add("FLAG", "time order", f"Events more than {EVENT_BACKWARDS_S:.0f} s earlier than an "
                "event written before them.", back)

    # ---- context time ----
    bad = []
    for s in states:
        ct = ulid_time(s["context_id_bin"])
        if ct is None:
            continue
        d = s["last_updated_ts"] - ct
        if d < -BEFORE_CTX_S or d > STATE_AFTER_CTX_S:
            bad.append(f"state_id={s['state_id']} ({ent(s)}) at {iso(s['last_updated_ts'])}, "
                       f"context {ulid_from_bytes(s['context_id_bin'])} made at {iso(ct)} ({d:+.0f} s)")
    for e in events:
        ct = ulid_time(e["context_id_bin"])
        if ct is None or e["time_fired_ts"] is None:
            continue
        d = e["time_fired_ts"] - ct
        if d < -BEFORE_CTX_S or d > EVENT_AFTER_CTX_S:
            bad.append(f"event_id={e['event_id']} ({e['etype']}) at {iso(e['time_fired_ts'])}, "
                       f"context made at {iso(ct)} ({d:+.0f} s)")
    if bad:
        rep.add("FLAG", "context time", "A context ID holds the time it was created. These records' "
                "times don't fit their context, so the record time was most likely edited.", bad)

    # ---- user context ----
    ev_ctx: dict[bytes, list[dict]] = {}
    for e in events:
        if e["context_id_bin"]:
            ev_ctx.setdefault(e["context_id_bin"], []).append(e)
    no_ev, wrong, assist = [], [], []
    for s in states:
        uid = s["context_user_id_bin"]
        if not uid:
            continue
        evs = ev_ctx.get(s["context_id_bin"])
        label = f"state_id={s['state_id']} ({ent(s)}) {s['state']} by user {uid.hex()[:8]}…"
        if not evs:
            # Assist goes through the conversation API, not call_service (case02, 00:07:01)
            (assist if ent(s).startswith("conversation.") else no_ev).append(label)
        elif all(e["context_user_id_bin"] != uid for e in evs):
            others = {e["context_user_id_bin"].hex()[:8] + "…" for e in evs if e["context_user_id_bin"]}
            wrong.append(label + f", event says {', '.join(sorted(others)) or 'no user'}")
    if no_ev:
        rep.add("FLAG", "user context", "States carry a user ID, but no event shares their context. "
                "A user action in Home Assistant always logs a call_service event first, so the "
                "row or its user ID was likely inserted.", no_ev)
    if assist:
        rep.add("info", "user context", "Assist was used: conversation entities record the user "
                "but no call_service event, which is normal.", assist)
    if wrong:
        rep.add("FLAG", "user context", "The state's user ID differs from the user on the event in "
                "the same context: the user ID on one of them was changed.", wrong)

    heartbeat(con, rep, events)

    state_ctx = {s["context_id_bin"] for s in states}
    calls = [e for e in events if e["etype"] == "call_service" and e["context_user_id_bin"]]
    lonely = [e for e in calls if e["context_id_bin"] not in state_ctx]
    if calls:
        rep.add("info", "service calls", f"{len(lonely)} of {len(calls)} user service calls have no "
                "state change in their context. Normal for calls that change nothing (e.g. turning "
                "on something already on, media pause), but a deleted state also looks like this.",
                [f"event_id={e['event_id']} at {iso(e['time_fired_ts'])}" for e in lonely])
    return rep


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("db", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--quiet", action="store_true", help="one summary line only")
    a = ap.parse_args()
    h = sha256(a.db)
    rep = check(open_readonly(a.db))
    sys.stdout.reconfigure(encoding="utf-8")
    if a.quiet:
        print(f"{a.db}: {len(rep.flags)} flag(s): "
              + (", ".join(sorted({f['check'] for f in rep.flags})) or "none")
              + f"; {len(rep.warnings)} warning(s): "
              + (", ".join(sorted({f['check'] for f in rep.warnings})) or "none"))
    else:
        print(f"Evidence SHA-256: {h}")
        for i in rep.items:
            print(f"[{i['level']}] {i['check']}: {i['detail']}" + (f" ({i['count']})" if i["count"] else ""))
            for x in i["examples"][:3]:
                print(f"        {x}")
        print(f"\n{len(rep.flags)} flag(s), {len(rep.warnings)} warning(s).")
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps({"evidence": str(a.db), "sha256": h, "items": rep.items},
                                    indent=2), encoding="utf-8")
    return 3 if rep.flags else 0


if __name__ == "__main__":
    sys.exit(main())
