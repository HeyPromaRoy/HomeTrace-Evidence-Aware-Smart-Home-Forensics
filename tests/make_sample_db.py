"""Build a fake Home Assistant recorder database for testing HomeTrace.

The tables and columns follow the current recorder layout (states_meta,
event_types, event_data, binary context IDs). It is NOT real evidence; use it
only to check that the tool runs. Always run inspect_schema.py on a real DB too.

Also writes fake .storage files next to the DB: auth, person, core.entity_registry.

Usage:
    python make_sample_db.py <output\\home-assistant_v2.db>
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE schema_changes (change_id INTEGER PRIMARY KEY, schema_version INTEGER, changed DATETIME);
CREATE TABLE recorder_runs (run_id INTEGER PRIMARY KEY, start DATETIME NOT NULL, "end" DATETIME,
    closed_incorrect BOOLEAN NOT NULL, created DATETIME NOT NULL);
CREATE TABLE event_types (event_type_id INTEGER PRIMARY KEY, event_type VARCHAR(64));
CREATE TABLE event_data (data_id INTEGER PRIMARY KEY, hash BIGINT, shared_data TEXT);
CREATE TABLE events (event_id INTEGER PRIMARY KEY, event_type CHAR(0), event_data CHAR(0),
    origin CHAR(0), origin_idx SMALLINT, time_fired CHAR(0), time_fired_ts FLOAT,
    context_id CHAR(0), context_user_id CHAR(0), context_parent_id CHAR(0),
    data_id INTEGER REFERENCES event_data(data_id),
    context_id_bin BLOB, context_user_id_bin BLOB, context_parent_id_bin BLOB,
    event_type_id INTEGER REFERENCES event_types(event_type_id));
CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id VARCHAR(255));
CREATE TABLE state_attributes (attributes_id INTEGER PRIMARY KEY, hash BIGINT, shared_attrs TEXT);
CREATE TABLE states (state_id INTEGER PRIMARY KEY, entity_id CHAR(0), state VARCHAR(255),
    attributes CHAR(0), event_id SMALLINT, last_changed CHAR(0), last_changed_ts FLOAT,
    last_reported_ts FLOAT, last_updated CHAR(0), last_updated_ts FLOAT,
    old_state_id INTEGER REFERENCES states(state_id),
    attributes_id INTEGER REFERENCES state_attributes(attributes_id),
    context_id CHAR(0), context_user_id CHAR(0), context_parent_id CHAR(0), origin_idx SMALLINT,
    context_id_bin BLOB, context_user_id_bin BLOB, context_parent_id_bin BLOB,
    metadata_id INTEGER REFERENCES states_meta(metadata_id));
"""

T0 = datetime(2026, 11, 25, 23, 50, tzinfo=timezone.utc)  # 18:50 New York


def ulid(dt: datetime) -> bytes:
    ms = int(dt.timestamp() * 1000)
    return ms.to_bytes(6, "big") + os.urandom(10)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    db = Path(sys.argv[1])
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    con.execute("INSERT INTO schema_changes VALUES (1, 48, ?)", (T0.isoformat(),))

    users = {n: uuid.uuid4().hex for n in ("analyst", "resident_a", "resident_b")}
    entities = ["input_boolean.front_door_lock", "input_boolean.living_room_light",
                "input_number.thermostat_setpoint", "automation.arrival_light",
                "automation.night_lock"]
    meta = {}
    for i, e in enumerate(entities, 1):
        con.execute("INSERT INTO states_meta VALUES (?, ?)", (i, e))
        meta[e] = i
    etypes = {}
    for i, t in enumerate(["automation_triggered", "call_service", "homeassistant_start"], 1):
        con.execute("INSERT INTO event_types VALUES (?, ?)", (i, t))
        etypes[t] = i

    last_state: dict[str, int] = {}

    def state(entity, value, dt, ctx, user=None, parent=None):
        cur = con.execute(
            "INSERT INTO states (state, last_changed_ts, last_updated_ts, old_state_id, origin_idx,"
            " context_id_bin, context_user_id_bin, context_parent_id_bin, metadata_id)"
            " VALUES (?,?,?,?,0,?,?,?,?)",
            (value, dt.timestamp(), dt.timestamp(), last_state.get(entity), ctx,
             bytes.fromhex(users[user]) if user else None, parent, meta[entity]))
        last_state[entity] = cur.lastrowid

    def event(etype, dt, ctx, data=None, user=None, parent=None):
        data_id = None
        if data:
            data_id = con.execute("INSERT INTO event_data (shared_data) VALUES (?)",
                                  (json.dumps(data),)).lastrowid
        con.execute(
            "INSERT INTO events (origin_idx, time_fired_ts, data_id, context_id_bin,"
            " context_user_id_bin, context_parent_id_bin, event_type_id) VALUES (0,?,?,?,?,?,?)",
            (dt.timestamp(), data_id, ctx, bytes.fromhex(users[user]) if user else None,
             parent, etypes[etype]))

    t = lambda m: T0 + timedelta(minutes=m)

    # Run 1: start, initial states restored (no user context)
    con.execute("INSERT INTO recorder_runs VALUES (1, ?, ?, 0, ?)",
                (t(0).isoformat(), t(40).isoformat(), t(0).isoformat()))
    boot = ulid(t(0))
    event("homeassistant_start", t(0), boot)
    for e, v in [("input_boolean.front_door_lock", "on"), ("input_boolean.living_room_light", "off"),
                 ("input_number.thermostat_setpoint", "68.0")]:
        state(e, v, t(0) + timedelta(seconds=2), ulid(t(0)))

    # resident_a unlocks the door from the dashboard
    c1 = ulid(t(10))
    event("call_service", t(10), c1, {"domain": "input_boolean", "service": "turn_off"}, user="resident_a")
    state("input_boolean.front_door_lock", "off", t(10), c1, user="resident_a")
    # Arrival light automation fires (parent = resident_a's context)
    c2 = ulid(t(10) + timedelta(seconds=1))
    event("automation_triggered", t(10) + timedelta(seconds=1), c2,
          {"name": "Arrival light", "entity_id": "automation.arrival_light"}, parent=c1)
    state("input_boolean.living_room_light", "on", t(10) + timedelta(seconds=1), c2, parent=c1)
    # resident_b changes thermostat
    c3 = ulid(t(20))
    event("call_service", t(20), c3, {"domain": "input_number", "service": "set_value"}, user="resident_b")
    state("input_number.thermostat_setpoint", "72.0", t(20), c3, user="resident_b")
    # attribute-only update (should be hidden by default)
    state("input_number.thermostat_setpoint", "72.0", t(21), ulid(t(21)))
    # unattributed change (e.g. physical switch)
    state("input_boolean.living_room_light", "off", t(30), ulid(t(30)))

    # Recorder gap: stopped 40 → 55
    con.execute("INSERT INTO recorder_runs VALUES (2, ?, NULL, 0, ?)",
                (t(55).isoformat(), t(55).isoformat()))
    event("homeassistant_start", t(55), ulid(t(55)))
    # Night lock automation (no parent: time trigger)
    c4 = ulid(t(60))
    event("automation_triggered", t(60), c4, {"name": "Night lock", "entity_id": "automation.night_lock"})
    state("input_boolean.front_door_lock", "on", t(60), c4)
    # state with a parent but no automation event
    state("input_boolean.living_room_light", "on", t(65), ulid(t(65)), parent=c3)

    con.commit()
    con.close()

    store = db.parent
    (store / "auth").write_text(json.dumps({"version": 1, "key": "auth", "data": {"users": [
        {"id": uid, "name": n, "is_owner": n == "analyst", "system_generated": False}
        for n, uid in users.items()]}}, indent=2), encoding="utf-8")
    (store / "person").write_text(json.dumps({"version": 2, "key": "person", "data": {"items": [
        {"id": n, "name": n.replace("_", " ").title(), "user_id": uid} for n, uid in users.items()]}},
        indent=2), encoding="utf-8")
    (store / "core.entity_registry").write_text(json.dumps({"version": 1, "key": "core.entity_registry",
        "data": {"entities": [{"entity_id": e} for e in entities + ["input_boolean.garage_door"]]}},
        indent=2), encoding="utf-8")
    print(f"Sample database written: {db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
