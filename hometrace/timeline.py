"""HomeTrace timeline: reconstruct smart-home activity from a Home Assistant
recorder database and state what the evidence can and cannot show.

The evidence file is never opened directly. The DB (and its -wal/-shm files, if
present) is copied to a temporary working folder and analysed there, so the
acquired evidence and its hashes stay unchanged.

Usage:
    python timeline.py <home-assistant_v2.db> --out <folder>
        [--auth <.storage/auth>] [--person <.storage/person>]
        [--registry <.storage/core.entity_registry>] [--config <configuration.yaml>]
        [--tz America/New_York] [--gap-seconds 60] [--include-attribute-updates]
        [--exclude-domain sensor] [--exclude-entity 'sensor.verizon_*']
        [--since '2026-11-27 16:00'] [--until '2026-11-27 17:00']

Filters only hide timeline rows. Attribution still uses every record, and the
report lists the filters and how many rows they hid.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import fnmatch
import hashlib
import html
import json
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone, timedelta
from pathlib import Path

# --------------------------------------------------------------------------
# Database access
# --------------------------------------------------------------------------

def open_readonly(db_path: Path) -> sqlite3.Connection:
    """Copy the DB (+ WAL/SHM) to a temp folder and open the copy read-only."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise SystemExit(f"Database not found: {db_path}")
    work = Path(tempfile.mkdtemp(prefix="hometrace_"))
    for suffix in ("", "-wal", "-shm"):
        src = Path(str(db_path) + suffix)
        if src.exists():
            shutil.copy2(src, work / (db_path.name + suffix))
    copy = work / db_path.name
    # Open read-write on the *copy* so SQLite can apply the WAL, then use it read-only.
    con = sqlite3.connect(str(copy))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    return con


def columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}


def has_table(con: sqlite3.Connection, table: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                       (table,)).fetchone() is not None


# --------------------------------------------------------------------------
# Decoding helpers
# --------------------------------------------------------------------------

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def ulid_from_bytes(b: bytes | None) -> str | None:
    """Home Assistant stores context IDs (ULIDs) as 16 raw bytes."""
    if not b:
        return None
    if len(b) != 16:
        return b.hex()
    n = int.from_bytes(b, "big")
    return "".join(_CROCKFORD[(n >> (5 * i)) & 31] for i in reversed(range(26)))


def uuid_hex_from_bytes(b: bytes | None) -> str | None:
    """User IDs are uuid hex strings stored as 16 raw bytes."""
    return b.hex() if b else None


def to_utc(ts_float, ts_text) -> datetime | None:
    if ts_float is not None:
        return datetime.fromtimestamp(float(ts_float), tz=timezone.utc)
    if ts_text:
        s = str(ts_text).replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def context_cols(cols: set[str]):
    """Return a function that reads (context_id, user_id, parent_id) from a row."""
    if "context_id_bin" in cols:
        def read(r):
            cid = ulid_from_bytes(r["context_id_bin"]) or _txt(r, "context_id")
            uid = uuid_hex_from_bytes(r["context_user_id_bin"]) or _txt(r, "context_user_id")
            pid = ulid_from_bytes(r["context_parent_id_bin"]) or _txt(r, "context_parent_id")
            return cid, uid, pid
    else:
        def read(r):
            return _txt(r, "context_id"), _txt(r, "context_user_id"), _txt(r, "context_parent_id")
    return read


def _txt(r, key):
    try:
        v = r[key]
    except (IndexError, KeyError):
        return None
    return v or None


# --------------------------------------------------------------------------
# Supporting evidence files
# --------------------------------------------------------------------------

def load_users(auth: Path | None, person: Path | None) -> dict[str, str]:
    users: dict[str, str] = {}
    if auth and auth.exists():
        data = json.loads(auth.read_text(encoding="utf-8")).get("data", {})
        for u in data.get("users", []):
            if u.get("id"):
                users[u["id"]] = u.get("name") or u["id"]
    if person and person.exists():
        data = json.loads(person.read_text(encoding="utf-8")).get("data", {})
        for p in data.get("items", []):
            uid = p.get("user_id")
            if uid:
                users[uid] = f"{users.get(uid, uid)} (person: {p.get('name')})"
    return users


@dataclass
class Registry:
    entities: set[str] = field(default_factory=set)
    disabled: dict[str, str] = field(default_factory=dict)   # entity_id -> disabled_by


def load_registry(registry: Path | None) -> Registry:
    reg = Registry()
    if not registry or not registry.exists():
        return reg
    data = json.loads(registry.read_text(encoding="utf-8")).get("data", {})
    for e in data.get("entities", []):
        ent = e.get("entity_id")
        if not ent:
            continue
        reg.entities.add(ent)
        # disabled entities never write states, so "no records" is expected for them
        if e.get("disabled_by"):
            reg.disabled[ent] = e["disabled_by"]
    return reg


def load_recorder_filters(config: Path | None) -> dict[str, dict[str, list[str]]]:
    """Read recorder include/exclude lists from configuration.yaml.

    Only the plain layout HA's docs use is understood (block or [inline] lists,
    no !include for the recorder section). Stdlib has no YAML parser."""
    out: dict[str, dict[str, list[str]]] = {}
    if not config or not config.exists():
        return out
    lines = config.read_text(encoding="utf-8").splitlines()
    in_rec, section, key = False, None, None
    for raw in lines:
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        text = line.strip()
        if indent == 0:
            in_rec = text.startswith("recorder:")
            section = key = None
            continue
        if not in_rec:
            continue
        if text in ("exclude:", "include:"):
            section, key = text[:-1], None
            out.setdefault(section, {})
            continue
        if section and text.endswith(":") and text[:-1] in ("entities", "domains", "entity_globs", "event_types"):
            key = text[:-1]
            out[section].setdefault(key, [])
            continue
        if section and ":" in text and text.split(":", 1)[0] in ("entities", "domains", "entity_globs", "event_types"):
            k, v = (x.strip() for x in text.split(":", 1))
            out[section].setdefault(k, []).extend(x.strip().strip("'\"") for x in v.strip("[]").split(",") if x.strip())
            key = None
            continue
        if section and key and text.startswith("- "):
            out[section][key].append(text[2:].strip().strip("'\""))
            continue
        if section and not text.startswith("- ") and indent <= 2:
            section = key = None   # another recorder option (purge_keep_days etc.)
    return out


def excluded_by(filters: dict[str, dict[str, list[str]]], ent: str) -> str | None:
    ex = filters.get("exclude", {})
    if ent in ex.get("entities", []):
        return "exclude: entities"
    if ent.split(".", 1)[0] in ex.get("domains", []):
        return "exclude: domains"
    if any(fnmatch.fnmatchcase(ent, g) for g in ex.get("entity_globs", [])):
        return "exclude: entity_globs"
    return None


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------

@dataclass
class Row:
    time_utc: str
    time_local: str
    entity_id: str
    change: str
    label: str          # user | automation | triggered | unattributed
    actor: str
    confidence: str     # high | medium | low
    basis: str          # observed | inferred | unknown
    explanation: str
    source: str         # table + row id
    context_id: str = ""
    parent_context_id: str = ""
    user_id: str = ""


@dataclass
class Finding:
    kind: str
    detail: str
    start_utc: str = ""
    end_utc: str = ""
    source: str = ""


@dataclass
class Result:
    rows: list[Row] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    schema_version: str = "unknown"
    hidden: int = 0
    filters: list[str] = field(default_factory=list)
    disabled_entities: list[str] = field(default_factory=list)


@dataclass
class Filters:
    domains: set[str] = field(default_factory=set)
    entities: list[str] = field(default_factory=list)   # exact ids or fnmatch patterns
    since: datetime | None = None
    until: datetime | None = None

    def excludes_entity(self, ent: str) -> bool:
        return ent.split(".", 1)[0] in self.domains or any(fnmatch.fnmatchcase(ent, p) for p in self.entities)

    def in_window(self, dt: datetime | None) -> bool:
        if dt is None:
            return self.since is None and self.until is None
        return (self.since is None or dt >= self.since) and (self.until is None or dt <= self.until)

    def overlaps(self, start: datetime | None, end: datetime | None) -> bool:
        if self.since and end and end < self.since:
            return False
        if self.until and start and start > self.until:
            return False
        return True

    def describe(self, tz) -> list[str]:
        out = []
        if self.domains:
            out.append("excluded domains: " + ", ".join(sorted(self.domains)))
        if self.entities:
            out.append("excluded entities: " + ", ".join(self.entities))
        if self.since:
            out.append(f"since {self.since.astimezone(tz):%Y-%m-%d %H:%M:%S %Z}")
        if self.until:
            out.append(f"until {self.until.astimezone(tz):%Y-%m-%d %H:%M:%S %Z}")
        return out


# --------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------

AUTOMATION_EVENTS = {"automation_triggered": "automation", "script_started": "script"}


def analyse(con, users: dict[str, str], registry: Registry, tz, gap_seconds: int,
            include_attr_updates: bool, flt: Filters | None = None,
            rec_filters: dict | None = None) -> Result:
    flt = flt or Filters()
    rec_filters = rec_filters or {}
    registry = registry or Registry()
    res = Result(filters=flt.describe(tz))
    if has_table(con, "schema_changes"):
        r = con.execute("SELECT schema_version FROM schema_changes "
                        "ORDER BY change_id DESC LIMIT 1").fetchone()
        if r:
            res.schema_version = str(r[0])

    def fmt(dt: datetime | None):
        if not dt:
            return "", ""
        return dt.isoformat(timespec="milliseconds"), dt.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    # ---- events: automation contexts and context→user map ----
    ecols = columns(con, "events")
    read_ectx = context_cols(ecols)
    type_join = ("LEFT JOIN event_types et ON et.event_type_id = e.event_type_id"
                 if "event_type_id" in ecols and has_table(con, "event_types") else "")
    type_expr = "COALESCE(et.event_type, e.event_type)" if type_join else "e.event_type"
    data_join = ("LEFT JOIN event_data ed ON ed.data_id = e.data_id"
                 if "data_id" in ecols and has_table(con, "event_data") else "")
    data_expr = "COALESCE(ed.shared_data, e.event_data)" if data_join else "e.event_data"
    tf = "e.time_fired_ts" if "time_fired_ts" in ecols else "NULL"
    tft = "e.time_fired" if "time_fired" in ecols else "NULL"

    automation_ctx: dict[str, tuple[str, str, int]] = {}
    ctx_user: dict[str, str] = {}
    ctx_parent: dict[str, str] = {}
    record_times: list[datetime] = []   # every state/event time, for crashed-run end checks
    for e in con.execute(f"SELECT e.*, {type_expr} AS etype, {data_expr} AS edata, "
                         f"{tf} AS tf_ts, {tft} AS tf_txt FROM events e {type_join} {data_join}"):
        et = to_utc(e["tf_ts"], e["tf_txt"])
        if et:
            record_times.append(et)
        cid, uid, pid = read_ectx(e)
        if cid and uid:
            ctx_user.setdefault(cid, uid)
        if cid and pid:
            ctx_parent.setdefault(cid, pid)
        kind = AUTOMATION_EVENTS.get(e["etype"])
        if kind and cid:
            try:
                d = json.loads(e["edata"] or "{}")
            except json.JSONDecodeError:
                d = {}
            name = d.get("name") or d.get("entity_id") or kind
            automation_ctx[cid] = (kind, f"{name} [{d.get('entity_id', '')}]".replace(" []", ""), e["event_id"])

    # ---- states ----
    scols = columns(con, "states")
    read_sctx = context_cols(scols)
    meta_join = ("LEFT JOIN states_meta sm ON sm.metadata_id = s.metadata_id"
                 if "metadata_id" in scols and has_table(con, "states_meta") else "")
    ent_expr = "COALESCE(sm.entity_id, s.entity_id)" if meta_join else "s.entity_id"
    lu = "s.last_updated_ts" if "last_updated_ts" in scols else "NULL"
    lut = "s.last_updated" if "last_updated" in scols else "NULL"
    lc = "s.last_changed_ts" if "last_changed_ts" in scols else "NULL"
    old_join = "LEFT JOIN states o ON o.state_id = s.old_state_id" if "old_state_id" in scols else ""
    old_expr = "o.state" if old_join else "NULL"

    states = list(con.execute(
        f"SELECT s.*, {ent_expr} AS ent, {lu} AS lu_ts, {lut} AS lu_txt, {lc} AS lc_ts, "
        f"{old_expr} AS old_state FROM states s {meta_join} {old_join} ORDER BY lu_ts, s.state_id"))

    for s in states:
        st_dt = to_utc(s["lu_ts"], s["lu_txt"])
        if st_dt:
            record_times.append(st_dt)
        cid, uid, pid = read_sctx(s)
        if cid and uid:
            ctx_user.setdefault(cid, uid)
        if cid and pid:
            ctx_parent.setdefault(cid, pid)

    # ---- recorder runs (for restart detection and gaps) ----
    runs = []
    bad_close: set[int] = set()
    if has_table(con, "recorder_runs"):
        has_ci = "closed_incorrect" in columns(con, "recorder_runs")
        for r in con.execute("SELECT * FROM recorder_runs ORDER BY start"):
            runs.append((r["run_id"], to_utc(None, r["start"]), to_utc(None, r["end"])))
            # HA backfills "end" with the next run's start after a crash, so end alone isn't enough
            if has_ci and r["closed_incorrect"]:
                bad_close.add(r["run_id"])
    run_starts = [st for _, st, _ in runs if st]
    record_times.sort()

    def near_start(dt: datetime) -> bool:
        return any(timedelta(0) <= dt - st <= timedelta(seconds=30) for st in run_starts)

    def last_record(start: datetime | None, before: datetime | None) -> datetime | None:
        # last state/event time in [start, before); the next run's restored states fall after it
        if start is None or before is None:
            return None
        i = bisect.bisect_left(record_times, before)
        if i and record_times[i - 1] >= start:
            return record_times[i - 1]
        return None

    def silent_tail(rid, st, boundary):
        """After a crash HA backfills the run's end, which hides how long it was really silent."""
        last = last_record(st, boundary)
        if last is None or (boundary - last).total_seconds() <= gap_seconds:
            return
        if not flt.overlaps(last, boundary):
            return
        mins = (boundary - last).total_seconds() / 60
        res.findings.append(Finding(
            "possible gap",
            f"Recorder run {rid} did not close cleanly. Its last record is at "
            f"{fmt(last)[1]} local, {mins:.1f} min before the next run started. Home Assistant "
            "was either down or silent in this window; the records cannot tell which. Activity "
            "here may be missing.",
            fmt(last)[0], fmt(boundary)[0], f"recorder_runs.run_id={rid}"))

    seen_entities: set[str] = set()
    last_seen: dict[str, datetime] = {}
    for s in states:
        ent = s["ent"] or "(unknown entity)"
        seen_entities.add(ent)
        st_dt = to_utc(s["lu_ts"], s["lu_txt"])
        if st_dt and (ent not in last_seen or st_dt > last_seen[ent]):
            last_seen[ent] = st_dt
        new, old = s["state"], s["old_state"]
        attr_only = old is not None and old == new
        if attr_only and not include_attr_updates:
            continue
        dt = to_utc(s["lu_ts"], s["lu_txt"])
        if flt.excludes_entity(ent) or not flt.in_window(dt):
            res.hidden += 1
            continue
        t_utc, t_local = fmt(dt)
        cid, uid, pid = read_sctx(s)
        change = f"{old} → {new}" if old is not None else f"(no previous record) → {new}"

        # confidence is about the label/actor on this row:
        #   high   = the record itself names the account, or shares its context with an automation event
        #   medium = actor reached only by following a parent context to a known user
        #   low    = no actor can be shown from the records
        if uid:
            label, basis, conf = "user", "observed", "high"
            actor = users.get(uid, f"user id {uid}")
            expl = ("Record carries a user ID. This identifies the logged-in account, "
                    "not the physical person using it.")
            if uid not in users:
                expl += " The ID is not in the supplied auth/person files, so the account name is unknown."
        elif cid in automation_ctx:
            kind, name, ev_id = automation_ctx[cid]
            label, basis, conf, actor = "automation", "observed", "high", name
            expl = f"Same context as {kind} event (events.event_id={ev_id})."
            chain_user = ctx_user.get(pid) if pid else None
            if chain_user:
                expl += (f" The {kind} was triggered by an action in a context belonging to "
                         f"account '{users.get(chain_user, chain_user)}' (inferred chain, medium confidence).")
        elif pid:
            label, basis = "triggered", "inferred"
            pu = ctx_user.get(pid)
            if pu:
                conf, actor = "medium", f"chain from {users.get(pu, pu)}"
            else:
                conf, actor = "low", "chain (origin unknown)"
            expl = "Record has a parent context but no matching automation/script event."
        else:
            label, basis, conf, actor = "unattributed", "unknown", "low", "device / integration / unknown"
            expl = "No user ID and no parent context: the cause cannot be determined from this record."
            if old is None and dt and near_start(dt):
                expl += " First record shortly after a recorder start: likely a restored state, not an action."

        if attr_only:
            expl = "Attribute-only update (state unchanged). " + expl

        res.rows.append(Row(t_utc, t_local, ent, change, label, actor, conf, basis, expl,
                            f"states.state_id={s['state_id']}", cid or "", pid or "", uid or ""))

    # ---- findings: recorder gaps ----
    for i, (rid, st, en) in enumerate(runs):
        nxt = runs[i + 1] if i + 1 < len(runs) else None
        if rid in bad_close and flt.overlaps(st, en):
            res.findings.append(Finding(
                "unclean shutdown",
                f"Recorder run {rid} is marked closed_incorrect: Home Assistant did not shut down "
                "cleanly (crash, killed container or VM power-off). The recorded end time was "
                "filled in afterwards, so the last minutes before it may be missing.",
                fmt(st)[0], fmt(en)[0], f"recorder_runs.run_id={rid}"))
            silent_tail(rid, st, nxt[1] if nxt and nxt[1] else en)
        elif en is None and nxt and flt.overlaps(st, nxt[1]):
            res.findings.append(Finding(
                "unclean shutdown",
                f"Recorder run {rid} has no end time but a later run exists: Home Assistant "
                "probably stopped unexpectedly. Activity between the last record of this run "
                "and the next start is unknown.",
                fmt(st)[0], fmt(nxt[1])[0], f"recorder_runs.run_id={rid}"))
            silent_tail(rid, st, nxt[1])
        if (en and nxt and nxt[1] and (nxt[1] - en).total_seconds() > gap_seconds
                and flt.overlaps(en, nxt[1])):
            mins = (nxt[1] - en).total_seconds() / 60
            res.findings.append(Finding(
                "recorder gap",
                f"Recorder not running for {mins:.1f} min. Any activity in this window was not recorded.",
                fmt(en)[0], fmt(nxt[1])[0],
                f"recorder_runs.run_id={rid}→{nxt[0]}"))
        if en is None and nxt is None and flt.overlaps(st, None):
            # last run still open: DB was copied while HA was running, or stop never got flushed
            res.findings.append(Finding(
                "open recorder run",
                f"Last recorder run {rid} has no end time. Either the database was acquired while "
                "Home Assistant was running, or the shutdown was not written before the copy.",
                fmt(st)[0], "", f"recorder_runs.run_id={rid}"))

    # ---- findings: entities with no records ----
    known_to_recorder: set[str] = set()
    if has_table(con, "states_meta"):
        for r in con.execute("SELECT entity_id FROM states_meta"):
            known_to_recorder.add(r[0])
            if r[0] not in seen_entities and not flt.excludes_entity(r[0]):
                res.findings.append(Finding(
                    "no records", f"{r[0]} is known to the recorder but has no state rows "
                    "(purged, or never changed).", source="states_meta"))
    unrecorded = sorted(e for e in registry.entities - seen_entities - known_to_recorder
                        if not flt.excludes_entity(e))
    disabled = [e for e in unrecorded if e in registry.disabled]
    for ent in unrecorded:
        if ent in registry.disabled:
            continue
        res.findings.append(Finding(
            "not recorded",
            f"{ent} exists in the entity registry but has no recorder records. "
            "It may be excluded from the recorder: its activity is invisible to this analysis.",
            source="core.entity_registry"))
    if disabled:
        by: dict[str, int] = {}
        for ent in disabled:
            by[registry.disabled[ent]] = by.get(registry.disabled[ent], 0) + 1
        how = ", ".join(f"{n} by {k}" for k, n in sorted(by.items()))
        res.findings.append(Finding(
            "disabled entities",
            f"{len(disabled)} registry entities have no records because they are disabled "
            f"({how}). Disabled entities do not record by design, so they are not listed one "
            "by one. Full list in findings.json under disabled_entities.",
            source="core.entity_registry"))
        res.disabled_entities = disabled

    # ---- findings: recorder include/exclude settings in configuration.yaml ----
    if rec_filters:
        ex = rec_filters.get("exclude", {})
        candidates = set(ex.get("entities", [])) | registry.entities | seen_entities
        for ent in sorted(candidates):
            how = excluded_by(rec_filters, ent)
            if not how or flt.excludes_entity(ent):
                continue
            last = last_seen.get(ent)
            res.findings.append(Finding(
                "excluded from recorder",
                f"{ent} is excluded from the recorder in configuration.yaml ({how}). Its changes "
                "are not written to the database, so actions on it are invisible to this analysis. "
                + (f"Last record in the DB: {fmt(last)[1]} local, before the exclusion took effect."
                   if last else "It has no records at all."),
                fmt(last)[0] if last else "", "", "configuration.yaml"))
        if ex.get("event_types"):
            res.findings.append(Finding(
                "excluded from recorder",
                "Event types excluded from the recorder: " + ", ".join(ex["event_types"]) +
                ". Attribution that relies on these events is not possible.", source="configuration.yaml"))
        inc = rec_filters.get("include", {})
        if any(inc.values()):
            res.findings.append(Finding(
                "recorder include list",
                "configuration.yaml has a recorder include list (" +
                "; ".join(f"{k}: {', '.join(v)}" for k, v in inc.items() if v) +
                "). Anything not listed is not recorded.", source="configuration.yaml"))
        res.findings.append(Finding(
            "configuration",
            "Recorder include/exclude settings are read from the acquired configuration.yaml. "
            "They show the setting at acquisition time; an earlier or later setting can differ.",
            source="configuration.yaml"))

    # ---- findings: shared accounts (same account, multiple behaviours) ----
    per_user: dict[str, int] = {}
    for r in res.rows:
        if r.label == "user":
            per_user[r.actor] = per_user.get(r.actor, 0) + 1
    for actor, n in per_user.items():
        res.findings.append(Finding(
            "account attribution",
            f"{n} action(s) attributed to account '{actor}'. If this login is shared, the "
            "records cannot distinguish which person performed each action."))
    return res


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def write_outputs(res: Result, out: Path, db: Path, db_hash: str, tzname: str):
    out.mkdir(parents=True, exist_ok=True)
    with (out / "timeline.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(res.rows[0]).keys()) if res.rows
                           else [k for k in Row.__dataclass_fields__])
        w.writeheader()
        for r in res.rows:
            w.writerow(asdict(r))
    (out / "findings.json").write_text(json.dumps(
        {"evidence": str(db), "sha256": db_hash, "schema_version": res.schema_version,
         "filters": res.filters, "rows_hidden_by_filters": res.hidden,
         "findings": [asdict(x) for x in res.findings],
         "disabled_entities": res.disabled_entities}, indent=2), encoding="utf-8")

    counts = {k: sum(1 for r in res.rows if r.label == k)
              for k in ("user", "automation", "triggered", "unattributed")}
    conf = {k: sum(1 for r in res.rows if r.confidence == k) for k in ("high", "medium", "low")}
    e = html.escape
    rows_html = "\n".join(
        f"<tr class='{r.label}'><td>{e(r.time_local)}</td><td>{e(r.entity_id)}</td>"
        f"<td>{e(r.change)}</td><td><b>{r.label}</b></td><td>{e(r.actor)}</td>"
        f"<td class='c-{r.confidence}'>{r.confidence}</td><td>{e(r.explanation)}</td>"
        f"<td><code>{e(r.source)}</code></td></tr>"
        for r in res.rows)
    find_html = "\n".join(
        f"<tr><td><b>{e(f.kind)}</b></td><td>{e(f.detail)}</td><td>{e(f.start_utc)}</td>"
        f"<td>{e(f.end_utc)}</td><td><code>{e(f.source)}</code></td></tr>" for f in res.findings) \
        or "<tr><td colspan=5>None</td></tr>"
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>HomeTrace report</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;margin:2rem;color:#222}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin-bottom:2rem}}
th,td{{border:1px solid #ccc;padding:4px 6px;text-align:left;vertical-align:top}}
th{{background:#f2f2f2}} code{{font-size:12px}}
tr.user td:nth-child(4){{color:#1f5fa8}} tr.automation td:nth-child(4){{color:#2d7a3a}}
tr.triggered td:nth-child(4){{color:#9a6a00}} tr.unattributed td:nth-child(4){{color:#a33}}
.meta td{{border:none;padding:2px 12px 2px 0}}
td.c-high{{color:#1f5fa8}} td.c-medium{{color:#9a6a00}} td.c-low{{color:#a33}}
</style></head><body>
<h1>HomeTrace report</h1>
<table class="meta">
<tr><td>Evidence</td><td><code>{e(str(db))}</code></td></tr>
<tr><td>SHA-256</td><td><code>{db_hash}</code></td></tr>
<tr><td>Recorder schema</td><td>{e(res.schema_version)}</td></tr>
<tr><td>Times shown in</td><td>{e(tzname)} (UTC kept in timeline.csv)</td></tr>
<tr><td>Generated (UTC)</td><td>{generated}</td></tr>
<tr><td>Filters</td><td>{e("; ".join(res.filters)) or "none"}{f" ({res.hidden} state changes hidden)" if res.filters else ""}</td></tr>
</table>
<h2>Summary</h2>
<p>{len(res.rows)} state changes: {counts['user']} user, {counts['automation']} automation,
{counts['triggered']} triggered (inferred), {counts['unattributed']} unattributed.
Confidence: {conf['high']} high, {conf['medium']} medium, {conf['low']} low.
{len(res.findings)} findings.</p>
<p><small>Confidence: <b>high</b> = the record names the account, or shares its context with an
automation/script event; <b>medium</b> = actor found only by following a parent context;
<b>low</b> = no actor can be shown. An account is a login, not a person.</small></p>
<h2>Findings and limitations</h2>
<table><tr><th>Kind</th><th>Detail</th><th>Start (UTC)</th><th>End (UTC)</th><th>Source</th></tr>
{find_html}</table>
<h2>Timeline</h2>
<table><tr><th>Time</th><th>Entity</th><th>Change</th><th>Label</th><th>Actor</th>
<th>Confidence</th><th>Explanation</th><th>Source record</th></tr>
{rows_html}</table>
</body></html>"""
    (out / "report.html").write_text(page, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("db", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--auth", type=Path)
    ap.add_argument("--person", type=Path)
    ap.add_argument("--registry", type=Path)
    ap.add_argument("--config", type=Path, help="acquired configuration.yaml (recorder exclude/include)")
    ap.add_argument("--tz", default="America/New_York")
    ap.add_argument("--gap-seconds", type=int, default=60)
    ap.add_argument("--include-attribute-updates", action="store_true")
    ap.add_argument("--exclude-domain", action="append", default=[], metavar="DOMAIN",
                    help="hide a domain, e.g. sensor (repeatable)")
    ap.add_argument("--exclude-entity", action="append", default=[], metavar="PATTERN",
                    help="hide an entity id or pattern, e.g. 'sensor.verizon_*' (repeatable)")
    ap.add_argument("--since", help="local time, e.g. '2026-11-27 16:00' (in --tz)")
    ap.add_argument("--until", help="local time, e.g. '2026-11-27 17:00' (in --tz)")
    a = ap.parse_args()

    try:
        from zoneinfo import ZoneInfo
        tz, tzname = ZoneInfo(a.tz), a.tz
    except Exception:
        tz, tzname = timezone.utc, "UTC"
        print(f"Warning: timezone '{a.tz}' unavailable (on Windows run: pip install tzdata). Using UTC.")

    def local_dt(text):
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            raise SystemExit(f"Can't read time '{text}'. Use e.g. '2026-11-27 16:00:00'.")
        return dt if dt.tzinfo else dt.replace(tzinfo=tz)

    flt = Filters({d.strip().rstrip(".") for d in a.exclude_domain}, a.exclude_entity,
                  local_dt(a.since), local_dt(a.until))

    db_hash = sha256(a.db)
    con = open_readonly(a.db)
    res = analyse(con, load_users(a.auth, a.person), load_registry(a.registry), tz,
                  a.gap_seconds, a.include_attribute_updates, flt, load_recorder_filters(a.config))
    write_outputs(res, a.out, a.db, db_hash, tzname)
    print(f"Evidence SHA-256: {db_hash}")
    print(f"Schema version:   {res.schema_version}")
    if res.filters:
        print(f"Filters:          {'; '.join(res.filters)} ({res.hidden} hidden)")
    print(f"State changes:    {len(res.rows)}")
    for k in ("user", "automation", "triggered", "unattributed"):
        print(f"  {k:<13} {sum(1 for r in res.rows if r.label == k)}")
    print("Confidence:       " + ", ".join(
        f"{sum(1 for r in res.rows if r.confidence == k)} {k}" for k in ("high", "medium", "low")))
    print(f"Findings:         {len(res.findings)}")
    print(f"Report:           {a.out / 'report.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
