"""HomeTrace scoring: compare a timeline.csv against a ground-truth CSV.

Each ground-truth step is matched to the closest timeline row with the same
entity and new state within --tolerance seconds, then graded:
    correct        label and account/automation match what was expected
    misattributed  attributed, but to the wrong account/automation/label
    unknown        found, but only unattributed or inferred (triggered)
    missed         no matching row in the timeline

Usage:
    python score.py <timeline.csv> <ground_truth.csv> [--tolerance 10]
        [--clock-offset 0] [--out score.csv]

--clock-offset is seconds to add to the timeline times so they line up with the
ground-truth clock (e.g. 3.6 if the HA host ran 3.6 s behind the PC).
"""
from __future__ import annotations

import argparse
import csv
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
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()

    rows = read_csv(a.timeline)
    shift = timedelta(seconds=a.clock_offset)
    for r in rows:
        r["_t"] = parse_time(r["time_local"]) + shift
    gt = read_csv(a.ground_truth)
    used: set[int] = set()
    results = []

    for g in gt:
        gt_t = parse_time(g["local_time"])
        best, best_d = None, None
        for i, r in enumerate(rows):
            if i in used or r["entity_id"] != g["entity_id"] or not same_state(new_state(r["change"]), g["action"]):
                continue
            d = abs((r["_t"] - gt_t).total_seconds())
            if d <= a.tolerance and (best_d is None or d < best_d):
                best, best_d = i, d
        if best is None:
            results.append({**g, "outcome": "missed", "detail": "no matching row", "timeline_time": "",
                            "delta_s": "", "source": ""})
            continue
        used.add(best)
        r = rows[best]
        outcome, detail = grade(g["expected_label"], r)
        results.append({**g, "outcome": outcome, "detail": detail, "timeline_time": r["time_local"],
                        "delta_s": f"{(r['_t'] - gt_t).total_seconds():+.2f}", "source": r["source"]})

    gt_entities = {g["entity_id"] for g in gt}
    extra = [r for i, r in enumerate(rows) if i not in used and r["entity_id"] in gt_entities]

    sys.stdout.reconfigure(encoding="utf-8")
    for x in results:
        print(f"step {x['step']:>2}  {x['outcome']:<13} {x['entity_id']} -> {x['action']:<4} "
              f"expected {x['expected_label']:<26} {x['detail']}  (Δ {x['delta_s'] or '-'} s)")
    counts = {k: sum(1 for x in results if x["outcome"] == k)
              for k in ("correct", "misattributed", "unknown", "missed")}
    print(f"\n{len(results)} steps: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    if extra:
        print(f"\n{len(extra)} other change(s) on scenario entities, not in the ground truth:")
        for r in extra:
            print(f"  {r['time_local']}  {r['entity_id']}  {r['change']}  {r['label']}  {r['actor']}")

    if a.out:
        with a.out.open("w", newline="", encoding="utf-8-sig") as f:
            fields = list(gt[0].keys()) + ["outcome", "detail", "timeline_time", "delta_s", "source"]
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(results)
        print(f"\nWritten: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
