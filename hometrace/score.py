"""HomeTrace scoring: compare a timeline.csv against a ground-truth CSV.

Each ground-truth step is matched to the closest timeline row with the same
entity and new state within --tolerance seconds, then graded:
    correct        label and account/automation match what was expected
    misattributed  attributed, but to the wrong account/automation/label
    unknown        found, but only unattributed or inferred (triggered)
    missed         no matching row in the timeline

Special expected_label values:
    not performed  the planned step never happened during the run (case02). Listed
                   in the output but not scored; say why in the notes column.
    not recorded   the entity is excluded from the recorder. Correct when no row
                   matches and findings.json lists the entity as not recorded.
    gap:start / gap:end
                   Home Assistant was stopped / started at local_time. Correct when
                   findings.json has a recorder gap whose ends fall within
                   --gap-tolerance of both times.
    no record      the action should leave no state row at all (API read, or a
                   change made while the recorder was disabled). Correct when no
                   row matches.
    unattributed   a physical button on a real device. Correct when the matching
                   row is labelled unattributed.
    manual         listed but not scored; checked by hand and written up in the
                   case notes (e.g. recorder.disable / enable calls).

Usage:
    python score.py <timeline.csv> <ground_truth.csv> [--tolerance 10]
        [--clock-offset 0] [--gap-tolerance 120] [--findings findings.json]
        [--out score.csv]

findings.json defaults to the one next to timeline.csv.

--clock-offset is seconds to add to the timeline times so they line up with the
ground-truth clock (e.g. 3.6 if the HA host ran 3.6 s behind the PC).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.strip())


def same_state(a: str, b: str) -> bool:
    a, b = a.strip(), b.strip()
    try:
        return float(a) == float(b)
    except ValueError:
        return a.lower() == b.lower()


def new_state(change: str) -> str:
    return change.split("→")[-1].strip()


def account_of(actor: str) -> str:
    # "resident_a (person: resident_a)" -> "resident_a"
    return actor.split(" (person:")[0].strip()


def automation_of(actor: str) -> str:
    # "Arrival Light [automation.arrival_light]" -> "Arrival Light"
    return actor.split(" [")[0].strip()


def grade(expected: str, row: dict) -> tuple[str, str]:
    kind, _, who = expected.partition(":")
    kind, who = kind.strip().lower(), who.strip().lower()
    label = row["label"]
    if kind == "unattributed":
        # physical button presses (case04): the right answer is "nobody in HA did this"
        if label == "unattributed":
            return "correct", f"unattributed ({row['actor']})"
        return "misattributed", f"expected unattributed, timeline says {label} ({row['actor']})"
    if label in ("unattributed", "triggered"):
        return "unknown", f"timeline says {label} ({row['actor']})"
    if label != kind:
        return "misattributed", f"expected {kind}, timeline says {label} ({row['actor']})"
    got = account_of(row["actor"]) if label == "user" else automation_of(row["actor"])
    if got.lower() == who:
        return "correct", got
    return "misattributed", f"expected {who}, timeline says {got}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("timeline", type=Path)
    ap.add_argument("ground_truth", type=Path)
    ap.add_argument("--tolerance", type=float, default=10.0)
    ap.add_argument("--clock-offset", type=float, default=0.0)
    ap.add_argument("--gap-tolerance", type=float, default=120.0)
    ap.add_argument("--findings", type=Path)
    ap.add_argument("--tz", default="America/New_York")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(a.tz)

    rows = read_csv(a.timeline)
    shift = timedelta(seconds=a.clock_offset)
    for r in rows:
        r["_t"] = parse_time(r["time_local"]) + shift
    gt = read_csv(a.ground_truth)
    used: set[int] = set()
    results = []

    fpath = a.findings or a.timeline.parent / "findings.json"
    findings = json.loads(fpath.read_text(encoding="utf-8"))["findings"] if fpath.exists() else []
    not_recorded = {f["detail"].split(" ", 1)[0] for f in findings
                    if f["kind"] in ("not recorded", "excluded from recorder")}
    blank = {"timeline_time": "", "delta_s": "", "confidence": "", "source": ""}

    gap_steps = [g for g in gt if g["expected_label"].strip().lower().startswith("gap:")]
    for g in gap_steps:
        if g["expected_label"].strip().lower() != "gap:start":
            continue
        stop = parse_time(g["local_time"])
        nxt = [x for x in gap_steps if x["expected_label"].strip().lower() == "gap:end"
               and parse_time(x["local_time"]) > stop]
        start = parse_time(nxt[0]["local_time"]) if nxt else None
        hit = None
        for f in findings:
            if f["kind"] != "recorder gap" or not f["start_utc"] or not f["end_utc"]:
                continue
            fs = datetime.fromisoformat(f["start_utc"]).astimezone(tz).replace(tzinfo=None) + shift
            fe = datetime.fromisoformat(f["end_utc"]).astimezone(tz).replace(tzinfo=None) + shift
            if abs((fs - stop).total_seconds()) <= a.gap_tolerance and (
                    start is None or abs((fe - start).total_seconds()) <= a.gap_tolerance):
                hit = (f, fs, fe)
                break
        for x in [g] + nxt[:1]:
            if hit:
                f, fs, fe = hit
                t = fs if x is g else fe
                results.append({**x, "outcome": "correct", "detail": f"recorder gap {f['source']}",
                                **blank, "timeline_time": f"{t:%Y-%m-%d %H:%M:%S}",
                                "delta_s": f"{(t - parse_time(x['local_time'])).total_seconds():+.0f}"})
            else:
                results.append({**x, "outcome": "missed", "detail": "no matching recorder gap", **blank})

    for g in gt:
        exp = g["expected_label"].strip().lower()
        if exp.startswith("gap:"):
            continue
        if exp == "not performed":
            results.append({**g, "outcome": "not performed", "detail": "planned step did not "
                            "happen during the run (see notes)", **blank})
            continue
        if exp == "manual":
            results.append({**g, "outcome": "manual", "detail": "not scored, checked by hand "
                            "(see notes)", **blank})
            continue
        gt_t = parse_time(g["local_time"])
        best, best_d = None, None
        for i, r in enumerate(rows):
            if i in used or r["entity_id"] != g["entity_id"] or not same_state(new_state(r["change"]), g["action"]):
                continue
            d = abs((r["_t"] - gt_t).total_seconds())
            if d <= a.tolerance and (best_d is None or d < best_d):
                best, best_d = i, d
        if exp == "not recorded":
            if best is not None:
                used.add(best)
                r = rows[best]
                results.append({**g, "outcome": "misattributed", "detail": "expected no record, "
                                f"timeline has one ({r['label']})", "timeline_time": r["time_local"],
                                "delta_s": "", "confidence": r.get("confidence", ""), "source": r["source"]})
            elif g["entity_id"] in not_recorded:
                results.append({**g, "outcome": "correct", "detail": "not recorded, and reported as "
                                "not recorded", **blank})
            else:
                results.append({**g, "outcome": "unknown", "detail": "no record, but the entity is not "
                                "reported as not recorded (pass --registry and --config to timeline.py)",
                                **blank})
            continue
        if exp == "no record":
            if best is None:
                results.append({**g, "outcome": "correct", "detail": "no state row, as expected", **blank})
            else:
                used.add(best)
                r = rows[best]
                results.append({**g, "outcome": "misattributed", "detail": "expected no record, "
                                f"timeline has one ({r['label']}, {r['actor']})",
                                "timeline_time": r["time_local"], "delta_s": "",
                                "confidence": r.get("confidence", ""), "source": r["source"]})
            continue
        if best is None:
            results.append({**g, "outcome": "missed", "detail": "no matching row", **blank})
            continue
        used.add(best)
        r = rows[best]
        outcome, detail = grade(g["expected_label"], r)
        results.append({**g, "outcome": outcome, "detail": detail, "timeline_time": r["time_local"],
                        "delta_s": f"{(r['_t'] - gt_t).total_seconds():+.2f}",
                        "confidence": r.get("confidence", ""), "source": r["source"]})

    order = {g["step"]: i for i, g in enumerate(gt)}
    results.sort(key=lambda x: order[x["step"]])
    gt_entities = {g["entity_id"] for g in gt}
    extra = [r for i, r in enumerate(rows) if i not in used and r["entity_id"] in gt_entities]

    sys.stdout.reconfigure(encoding="utf-8")
    for x in results:
        print(f"step {x['step']:>2}  {x['outcome']:<13} {x['entity_id']} -> {x['action']:<4} "
              f"expected {x['expected_label']:<26} {x['detail']}  [{x['confidence'] or '-'}]  "
              f"(Δ {x['delta_s'] or '-'} s)")
    counts = {k: sum(1 for x in results if x["outcome"] == k)
              for k in ("correct", "misattributed", "unknown", "missed")}
    skipped = sum(1 for x in results if x["outcome"] == "not performed")
    manual = sum(1 for x in results if x["outcome"] == "manual")
    print(f"\n{len(results) - skipped - manual} steps: "
          + ", ".join(f"{v} {k}" for k, v in counts.items())
          + (f"  ({skipped} planned step(s) not performed, not scored)" if skipped else "")
          + (f"  ({manual} step(s) checked by hand, not scored)" if manual else ""))
    if extra:
        print(f"\n{len(extra)} other change(s) on scenario entities, not in the ground truth:")
        for r in extra:
            print(f"  {r['time_local']}  {r['entity_id']}  {r['change']}  {r['label']}  {r['actor']}")

    if a.out:
        with a.out.open("w", newline="", encoding="utf-8-sig") as f:
            fields = list(gt[0].keys()) + ["outcome", "detail", "timeline_time", "delta_s",
                                           "confidence", "source"]
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(results)
        print(f"\nWritten: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
