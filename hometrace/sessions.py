"""HomeTrace sessions: list the login sessions and failed logins Home Assistant
keeps, and say how far they go toward telling apart the people behind an account.

Sources:
    .storage/auth          refresh tokens (one per login or long-lived token):
                           client, created, last used time and IP
    home-assistant.log*    failed logins from homeassistant.components.http.ban

Secrets in the auth file (token, jwt_key, credential data) are never read into
the output. Only metadata is written.

Usage:
    python sessions.py --auth <.storage/auth> [--person <.storage/person>]
        [--log home-assistant.log --log home-assistant.log.1]
        [--timeline output\\caseNN\\timeline.csv] [--tz America/New_York]
        --out <folder>

With --timeline, each user action is matched to the sessions of its account
that existed at that time. One candidate means the session (and device) is
known; more than one means the records cannot say which device was used.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from pathlib import Path

SAFE_FIELDS = ("id", "user_id", "client_id", "client_name", "token_type", "created_at",
               "last_used_at", "last_used_ip", "expire_at")


@dataclass
class Session:
    token_id: str
    account: str
    user_id: str
    token_type: str     # normal | long_lived_access_token | system
    client: str
    created_local: str
    last_used_local: str
    last_used_ip: str
    created_utc: str = ""
    last_used_utc: str = ""


@dataclass
class FailedLogin:
    time_local: str
    host: str
    ip: str
    url: str
    user_agent: str
    source: str


@dataclass
class Result:
    sessions: list[Session] = field(default_factory=list)
    failed: list[FailedLogin] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    matches: list[dict] = field(default_factory=list)


def parse_iso(text) -> datetime | None:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def load_accounts(auth_data: dict, person: Path | None) -> dict[str, str]:
    names = {u["id"]: u.get("name") or u["id"] for u in auth_data.get("users", []) if u.get("id")}
    if person and person.exists():
        for p in json.loads(person.read_text(encoding="utf-8")).get("data", {}).get("items", []):
            if p.get("user_id") in names and p.get("name") and p["name"] != names[p["user_id"]]:
                names[p["user_id"]] += f" (person: {p['name']})"
    return names


def load_sessions(auth: Path, person: Path | None, tz) -> tuple[list[Session], dict]:
    data = json.loads(auth.read_text(encoding="utf-8")).get("data", {})
    names = load_accounts(data, person)
    system_users = {u["id"] for u in data.get("users", []) if u.get("system_generated")}
    out = []
    for raw in data.get("refresh_tokens", []):
        t = {k: raw.get(k) for k in SAFE_FIELDS}   # drop token / jwt_key before anything else
        uid = t["user_id"] or ""
        created, used = parse_iso(t["created_at"]), parse_iso(t["last_used_at"])
        loc = lambda d: d.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S") if d else ""
        client = t["client_name"] or t["client_id"] or ""
        if uid in system_users and not client:
            client = "(system user)"
        out.append(Session(t["id"] or "", names.get(uid, f"user id {uid}"), uid,
                           t["token_type"] or "", client, loc(created), loc(used),
                           t["last_used_ip"] or "",
                           created.isoformat() if created else "", used.isoformat() if used else ""))
    out.sort(key=lambda s: s.created_utc)
    return out, {"system_users": system_users, "names": names}


# 2026-11-27 16:00:47.560-05:00 WARNING (MainThread) [homeassistant.components.http.ban]
#   Login attempt or request with invalid authentication from Lenovo-Yoga (192.168.1.224).
#   Requested URL: '/api/'. (Mozilla/5.0 ...)
BAN_RE = re.compile(
    r"^(?P<ts>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d\d:\d\d)?)\s+WARNING.*"
    r"\[homeassistant\.components\.http\.ban\]\s+Login attempt or request with invalid "
    r"authentication from (?P<host>.+?)(?: \((?P<ip>[0-9a-fA-F.:]+)\))?\. "
    r"Requested URL: '(?P<url>[^']*)'\.(?: \((?P<ua>.*)\))?")


def load_failed(logs: list[Path], tz) -> list[FailedLogin]:
    out = []
    for log in logs:
        if not log.exists():
            continue
        with log.open(encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f, 1):
                m = BAN_RE.match(line)
                if not m:
                    continue
                dt = parse_iso(m["ts"])
                if dt and m["ts"][-6] not in "+-":
                    # no offset in the line: HA logs in its own local time, assume --tz
                    dt = datetime.fromisoformat(m["ts"]).replace(tzinfo=tz)
                host, ip = m["host"], m["ip"] or ""
                if not ip and re.fullmatch(r"[0-9a-fA-F.:]+", host):
                    ip = host
                url = m["url"]
                if url.startswith("/auth/login_flow/"):
                    url = "/auth/login_flow/…"   # flow id isn't useful and is long
                out.append(FailedLogin(dt.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S") if dt else m["ts"],
                                       host, ip, url, (m["ua"] or "")[:120], f"{log.name}:{n}"))
    out.sort(key=lambda x: x.time_local)
    return out


def analyse(sessions: list[Session], failed: list[FailedLogin], meta: dict,
            timeline: Path | None) -> Result:
    res = Result(sessions, failed)
    human = [s for s in sessions if s.user_id not in meta["system_users"] and s.token_type != "system"]

    by_user: dict[str, list[Session]] = {}
    for s in human:
        by_user.setdefault(s.user_id, []).append(s)
    for uid, ss in by_user.items():
        normal = [s for s in ss if s.token_type == "normal"]
        clients = {s.client for s in normal}
        ips = {s.last_used_ip for s in normal if s.last_used_ip}
        if len(normal) > 1:
            res.findings.append({"kind": "multiple sessions", "account": ss[0].account, "detail":
                f"{len(normal)} login sessions for account '{ss[0].account}' "
                f"({len(clients)} client(s): {', '.join(sorted(clients))}; last-used IPs: "
                f"{', '.join(sorted(ips)) or 'none'}). More than one device or browser has "
                "logged in as this account. This alone does not show more than one person."})
        llat = [s for s in ss if s.token_type == "long_lived_access_token"]
        if llat:
            res.findings.append({"kind": "long-lived tokens", "account": ss[0].account, "detail":
                f"{len(llat)} long-lived access token(s) ({', '.join(s.client for s in llat)}). "
                "Home Assistant does not update last used time or IP for these, so their use "
                "cannot be dated from the auth file."})
    res.findings.append({"kind": "limitation", "account": "", "detail":
        "The auth file only holds sessions that still exist at acquisition. Logged-out, "
        "deleted or expired sessions leave no trace here, and only the most recent use of each "
        "session is kept. Recorder records name the account, never the session."})

    if failed:
        per_ip: dict[str, list[FailedLogin]] = {}
        for f in failed:
            per_ip.setdefault(f.ip or f.host, []).append(f)
        for ip, fs in per_ip.items():
            res.findings.append({"kind": "failed logins", "account": "", "detail":
                f"{len(fs)} failed login/auth request(s) from {fs[0].host} ({ip}) between "
                f"{fs[0].time_local} and {fs[-1].time_local}. The log does not record which "
                "username was tried."})

    if timeline and timeline.exists():
        with timeline.open(encoding="utf-8-sig", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r.get("label") == "user"]
        for r in rows:
            t = parse_iso(r["time_utc"])
            cands = [s for s in by_user.get(r.get("user_id", ""), [])
                     if s.created_utc and t and parse_iso(s.created_utc) <= t]
            if len(cands) == 1:
                verdict = "one candidate session"
            elif cands:
                verdict = f"ambiguous: {len(cands)} sessions could have made it"
            else:
                verdict = "no session in auth file (deleted or expired since)"
            res.matches.append({"time_local": r["time_local"], "entity_id": r["entity_id"],
                                "change": r["change"], "account": r["actor"], "verdict": verdict,
                                "candidates": "; ".join(f"{s.client} [{s.token_type}] "
                                                        f"created {s.created_local}" for s in cands)})
        amb = sum(1 for m in res.matches if m["verdict"].startswith("ambiguous"))
        res.findings.append({"kind": "session match", "account": "", "detail":
            f"{len(res.matches)} user action(s) checked against sessions: "
            f"{sum(1 for m in res.matches if m['verdict'] == 'one candidate session')} with one "
            f"candidate session, {amb} ambiguous, "
            f"{sum(1 for m in res.matches if m['verdict'].startswith('no session'))} with none."})
    return res


def write(res: Result, out: Path):
    out.mkdir(parents=True, exist_ok=True)

    def dump(name, items, fields):
        with (out / name).open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(items)

    dump("sessions.csv", [asdict(s) for s in res.sessions], list(Session.__dataclass_fields__))
    dump("failed_logins.csv", [asdict(x) for x in res.failed], list(FailedLogin.__dataclass_fields__))
    if res.matches:
        dump("session_match.csv", res.matches, list(res.matches[0].keys()))
    (out / "sessions.json").write_text(json.dumps(
        {"findings": res.findings, "sessions": len(res.sessions), "failed_logins": len(res.failed)},
        indent=2), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--auth", type=Path, required=True)
    ap.add_argument("--person", type=Path)
    ap.add_argument("--log", type=Path, action="append", default=[])
    ap.add_argument("--timeline", type=Path)
    ap.add_argument("--tz", default="America/New_York")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(a.tz)
    except Exception:
        tz = timezone.utc
        print(f"Warning: timezone '{a.tz}' unavailable (on Windows run: pip install tzdata). Using UTC.")

    sessions, meta = load_sessions(a.auth, a.person, tz)
    res = analyse(sessions, load_failed(a.log, tz), meta, a.timeline)
    write(res, a.out)

    sys.stdout.reconfigure(encoding="utf-8")
    print(f"Sessions: {len(res.sessions)}  Failed logins: {len(res.failed)}")
    for s in res.sessions:
        if s.token_type == "system":
            continue
        print(f"  {s.account:<28} {s.token_type:<24} {s.client:<32} created {s.created_local}  "
              f"last used {s.last_used_local or '-'} {s.last_used_ip}")
    print("Findings:")
    for f in res.findings:
        print(f"  [{f['kind']}] {f['detail']}")
    print(f"Written: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
