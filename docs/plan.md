# Phase 1 plan — Nov 21 to final exam day, 2026

Revised Nov 30, 2026: no slides; 2-minute talk on Dec 11; report PDF due on the
final exam day (CCNY finals Dec 15–21, exact day to confirm). Three items moved
up from Phase 2: confidence levels, login/session data, tamper detection.

## Scope (what is in, what is out)

**In Phase 1**
- Home Assistant testbed in a VM (simulated entities, plus real devices)
- Parser for the recorder database (`states`, `states_meta`, `events`, `event_types`, `event_data`, `recorder_runs`)
- Timeline that separates user actions, automations and unattributed events
- Gap detection (recorder downtime, silent entities)
- Hashed evidence: SHA-256 manifest of every acquired file, with each finding linked to its source row
- Three scenarios with ground-truth logs
- *(from Phase 2)* Confidence level (high / medium / low) on every attribution
- *(from Phase 2, light)* Login/session data that Home Assistant already keeps: refresh tokens (client, last used time and IP) and failed logins in `home-assistant.log`
- *(from Phase 2, light)* Tamper detection inside the recorder DB: missing state IDs, broken `old_state_id` chains, out-of-order timestamps, service calls with no matching state change. Tested on labelled copies of case01, never on the evidence itself

**Still Phase 2 (Spring capstone)**
- Router logs and cross-source correlation
- Full anti-forensics study (log rotation, deletion on the live system, deeper tampering)
- 15–20 scenario evaluation

## Done so far

| Dates | Work | Result |
|---|---|---|
| Nov 21–27 | Testbed on Kali VM, 3 accounts, 4 helpers, 2 automations | Done |
| Nov 26 | case00_baseline acquired, hashed, notes | Done (baseline, not scored) |
| Nov 27 | Scenario 1 run, acquired, timeline, scoring | case01_normal: 8/8 correct |
| Nov 30 | Tool fixes (silent stretch before crashes, disabled entities grouped) | Done |
| Nov 30 | Pulled ahead: confidence levels, `sessions.py`, `tamper.py` + `tests/tamper_test.py`, recorder exclusions from `configuration.yaml`, gap / not-recorded scoring, step logger, case02/case03 sheets, talk draft | Done; case01 still 8/8 (all high), tamper test 9/12 caught + 1 warned, clean copy no false alarms |

## Schedule from Nov 30

Rows for Nov 30, Dec 1, Dec 5, Dec 6 and the talk draft were finished on Nov 30.
What's left: Scenarios 2 and 3 at the VM, then scoring them and filling in the
results table and talk numbers.

| Date | Work | Who | Done when |
|---|---|---|---|
| Mon Nov 30 | Tool fixes: skip disabled entities in "not recorded" findings; real end time for crashed recorder runs. Commit the Nov 27 doc changes | Claude (Proma: OK to commit) | case01 findings drop the noise, still 8/8 |
| Tue Dec 1 | Confidence level on every timeline row (high: own user context; medium: traced through a parent context; low: unattributed or inferred). Add it to report, CSV and score | Claude (Proma: 15 min review) | case01 re-run, every row has a level |
| Wed Dec 2 | **Scenario 2, shared account** (case02_shared). Two logins as `resident_a` from two different devices (Windows browser and the OnePlus phone) so each gets its own session. Acquire `auth` and `home-assistant.log` too | Proma at the VM (~2 h), Claude scripts ground truth | case02 acquired, hashes verified |
| Thu Dec 3 | **Scenario 3, gaps** (case03_gaps). Stop HA ~10 min; exclude the garage door and toggle it | Proma at the VM (~2 h) | case03 acquired, hashes verified |
| Fri Dec 4 | Class (other students present). Timeline + score for case02 and case03 | Claude | Both scored |
| Sat Dec 5 | Login/session parser; apply to case02 (do the two `resident_a` sessions show up?) | Claude | Finding written either way |
| Sun Dec 6 | Tamper checks in the tool; make labelled tampered copies of case01 under `tests/tamper/` | Claude | Checks run on clean copy with no false alarms |
| Mon Dec 7 | Tamper test runs (which edits are caught, which are not) + results table for all scenarios | Claude (Proma: review) | Results table final |
| Tue Dec 8 | **Feature freeze.** 2-minute talk script (~270 words: what, how, why) | Claude drafts, Proma edits | Script final |
| Wed Dec 9 – Thu Dec 10 | Rehearse with a timer; report outline | Proma | Talk is exactly 2 min |
| **Fri Dec 11** | **Present in class** | Proma | Done |
| Sat Dec 12 – Mon Dec 14 | Write the report; final hash verify; final commit; export PDF | Proma + Claude | PDF ready by Dec 14 |
| Final exam day (Dec 15–21) | Submit report PDF | Proma | Submitted |

The report target is Dec 14 because the exam could fall as early as Dec 15.

## Fallback rules

- Core first: Scenarios 2 and 3 and the results table come before any extra.
- If Scenarios 2/3 slip past Dec 4, drop the login/session parser first, then cut
  tamper detection to the two simplest checks (missing state IDs, broken chains).
- Nothing new after the Dec 8 freeze, only fixes.
- Keep host sleep off and check the Kali clock against Windows before each run.

## Results to report

For each scenario:
- Actions in ground truth vs actions found in the timeline
- Attribution: correct account / automation identified / unattributed, with confidence level
- Gaps detected vs gaps actually created
- Key limitation shown (e.g. shared account: two people, one account ID), and what the session data adds
- Tamper tests: each edit made vs whether the tool flagged it
