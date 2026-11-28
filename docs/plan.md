# Phase 1 plan — Nov 21 to Dec 11, 2026

## Scope (what is in, what is out)

**In Phase 1**
- Home Assistant testbed in a VM (simulated entities, plus real devices if available)
- Parser for the recorder database (`states`, `states_meta`, `events`, `event_types`, `event_data`, `recorder_runs`)
- Timeline that separates user actions, automations and unattributed events
- Gap detection (recorder downtime, silent entities)
- Hashed evidence: SHA-256 manifest of every acquired file, with each finding linked to its source row
- Three scenarios with ground-truth logs

**Moved to Phase 2 (Spring capstone)**
- Router and authentication logs, cross-source correlation
- Anti-forensics study (deleted, rotated or tampered records)
- 15–20 scenario evaluation, confidence scoring

## Schedule

| Dates | Work | Done when |
|---|---|---|
| Nov 21–24 | Install Home Assistant VM, create 2 users + 2 automations | HA dashboard reachable, both users can log in |
| Nov 25–27 | Run Scenario 1, acquire + hash evidence | `evidence\case01_normal` has DB + manifest, ground truth filled in |
| Nov 28–Dec 1 | Run tool on case01_normal, fix parser for any schema surprises | Timeline matches ground truth for Scenario 1 |
| Dec 2–4 | Run Scenarios 2 and 3 | case02_shared, case03_gaps acquired, timelines generated |
| Dec 5–7 | Compare against ground truth, count results | Results table: correct / misattributed / unknown |
| Dec 8–9 | Write report, make slides | Draft complete |
| Dec 10–11 | Buffer, final check, submit | Submitted |

**Fallback rule:** if Home Assistant is not running by **Nov 24**, use only
simulated (template / demo) entities and continue on schedule.

## Results to report

For each scenario:
- Actions in ground truth vs actions found in the timeline
- Attribution: correct account / automation identified / unattributed
- Gaps detected vs gaps actually created
- Key limitation shown (e.g. shared account: two people, one account ID)
