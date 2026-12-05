# Talk notes (for [talk2.md](talk2.md))

Not spoken. Timing cuts, the facts behind each line, and likely questions.

## Timing

- If the timed run goes over 2 minutes, cut in this order:
  1. "plus a real-device baseline" (4 words)
  2. "including a ten-minute shutdown found within ten seconds" (8 words)
  3. "Google speakers, a Roku TV, my phone," (7 words). Say "real devices from my house" and stop there.
- Optional honest line, if you have time (+15 words): *"And my shared-account run didn't go to plan: the resident dashboard hid three of the eight controls."*

## Numbers behind each line

| Line in the talk | The facts | Source |
|---|---|---|
| Kali VM, Docker, Kali terminal | Kali Linux in VirtualBox (192.168.1.231). Home Assistant 2026.11.3 in a `docker run` container. Clean stop with `docker stop -t 120`, files moved through a VirtualBox shared folder | `docs/setup-home-assistant.md` |
| real devices | Google Cast speakers (Living Room, Bedroom), Roku TV and soundbar, OnePlus phone with the HA app, Verizon router | case00 notes |
| simulated devices | `input_boolean` front door lock, living room light, garage door; `input_number` thermostat. Two automations: Arrival Light (unlock → light on) and Night Lock. Three accounts: analyst, resident_a, resident_b | `docs/setup-home-assistant.md` |
| hash on both machines | `sha256sum` on Kali, then `hash_evidence.py create` on Windows checks every file against it and writes a manifest. `verify` runs before every analysis | `docs/evidence-handling.md` |
| plain Python | Python 3.10+, standard library only (sqlite3). Always works on a temp copy of the DB, never the evidence | `hometrace/` |
| context ID | Every recorded change carries a context ID, plus a user ID or parent context when there is one. HomeTrace matches them to the `call_service` and `automation_triggered` events | `timeline.py` |
| confidence levels | High: the change has the user's own ID, or shares context with an automation event. Medium: no user ID, but the parent context leads to a known user. Low: nothing links it (device updates, states restored at startup) | `timeline.py` |
| three scenarios plus a baseline | case00 baseline (real devices, not scored), case01 normal, case02 shared account, case03 missing logs | `evidence/` notes |
| eight of eight | case01: 8/8 correct, all high confidence, 10 s tolerance | `output/case01_normal/score.csv` |
| nine of nine | case03: 9/9 correct at 60 s tolerance (6/9 at 10 s: Enter pressed ~13 s late on two steps) | `output/case03_gaps/score.csv` |
| ten-minute shutdown | Gap 13:41:50–13:52:30 (10.7 min). Ends within 10 s and 5 s of the logged stop and start | case03 notes |
| session analysis | `sessions.py` reads login sessions from `.storage/auth` and failed logins from the log, and matches each action to candidate sessions | `sessions.py` |
| nine of twelve | Tamper test on case01 copies: 9 caught, 1 warned only (rows deleted from the end), 2 missed. Clean copy: no false alarms | `tests/tamper_test.py` |
| one login, two devices | case02: 5/5 performed steps correct, all attributed to resident_a. Two resident_a sessions, last used from .224 (PC) and .232 (phone). The recorder names the account, never the session | case02 notes |
| gone during downtime / excluded | case03: three garage door actions (resident_a, resident_b, resident_a) left no rows. HomeTrace reports the garage as excluded and gives its last record | case03 notes |
| editing a value / swapping the user | The two missed tamper cases: thermostat 72 → 75 changed in place, and the user ID swapped on both the state and its event | `tests/tamper_test.py` |
| what's next | Router logs and cross-source correlation, a full anti-forensics study, and a 15–20 scenario evaluation: the three Phase 2 items in the plan | `docs/plan.md` |

## Questions you may get

- **"Why a 60 s tolerance in case02 and case03?"** The step logger stamps the moment Enter is pressed, and on a few steps it was pressed late (13–56 s after the click). No other change on the same entity happened within a minute, so the match is unambiguous. Both numbers go in the report.
- **"What went wrong?"** In the shared-account run, the new resident dashboard hid the simulated devices. Three of the eight planned steps couldn't be done, and about 11 accidental taps happened while I searched for the controls. HomeTrace attributed every one of those taps to the right account, including one that switched off the Arrival Light automation.
- **"Why stop the container before copying?"** So the database is closed and consistent, with nothing half-written.
- **"Why hash twice?"** It proves the copy on Windows is identical to what left Kali (chain of custody).
- **"Why can't it tell who was holding the phone?"** Home Assistant records the account, not the session or device. That's why router logs come next: they can tie actions to a device on the network.
