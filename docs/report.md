# HomeTrace: Evidence-Aware Attribution in Smart-Home Forensics

**Cyber Attack Lifecycle, term project report**

Proma Roy, December 2026

---

## Abstract

When something happens in a smart home, such as a door unlocking at 2 a.m.,
an investigator first needs to know who or what caused it: a person, an
automation, or the device itself. HomeTrace is a small forensic tool that
answers that question from the recorder database of Home Assistant, a widely
used open-source smart-home platform. For every state change it gives a label
(user, automation, triggered, or unattributed), a confidence level, and the
database row it came from. Just as important, it reports what the evidence
cannot show: recorder downtime, entities excluded from logging, silent
stretches before a crash, and signs of tampering.

I built a testbed (Home Assistant in Docker on a Kali Linux VM, with real and
simulated devices and three accounts), acquired evidence under a hashed chain
of custody, and ran four scored scenarios against a ground-truth log: a normal
household, a shared account, incomplete logs, and an intrusion with a stolen
API token laid out along the attack lifecycle. HomeTrace got all 29 scored
steps right (8/8, 5/5, 9/9, 7/7). A tamper test on labelled, edited copies of
the database caught 9 of 12 kinds of edit, warned on one more, and raised no
false alarm on the clean copy.

The more useful results are the limits. The recorder names the *account*
behind an action, never the *person* or the *device*. A stolen token and its
real owner look identical in the database; only a packet capture told them
apart. Actions during downtime or on an excluded entity leave no trace at all.
And a crash can hide hours of lost coverage behind a run table that looks
continuous.

---

## 1. Introduction

### 1.1 The problem

Smart homes are now a source of evidence. Locks, lights, thermostats, TVs and
phones report their state to a hub, and the hub keeps a history. In a
burglary, a domestic dispute, or a compromised account, that history can say
when the door was unlocked. What it says about *who* unlocked it is far less
clear, and it is easy to over-read.

Home Assistant is a good subject for this question. It is open source, runs
locally, and stores its history in a single SQLite file (the *recorder*
database). Every recorded change carries a *context*: an ID, and when known,
the user who caused it and the parent context it came from. That is enough to
attempt attribution, but not enough to be certain, and the difference matters
in an investigation.

### 1.2 Goals

1. Reconstruct a timeline from the recorder database and label each change as
   a user action, an automation, a change triggered by either, or
   unattributed.
2. Give each label a confidence level and point to the row it came from.
3. Report gaps: when the recorder was not running, which entities were never
   recorded, and where coverage silently stopped.
4. Handle the evidence properly: never modify acquired files, and hash
   everything on both the source machine and the analysis machine.
5. Measure all of the above against scenarios with a known ground truth,
   including an attack scenario.
6. Be explicit about what the evidence cannot show.

### 1.3 Contributions

- **HomeTrace**, a Python tool (standard library only) with seven parts:
  evidence hashing, schema inspection, timeline and attribution, scoring
  against ground truth, login-session analysis, tamper checks, and a packet
  capture matcher.
- **A testbed and an evidence procedure** that produced five hashed case
  folders.
- **Four scored scenarios plus a baseline**, each with a ground-truth sheet
  and case notes.
- **A tamper test**: 12 labelled edits of a real database and which ones the
  checks catch.
- **A set of findings** about where Home Assistant's evidence goes blind.

---

## 2. Background: what Home Assistant records

### 2.1 The recorder database

Home Assistant's `recorder` integration writes to `home-assistant_v2.db`
(SQLite, schema version 53 in this project). The tables HomeTrace uses:

| Table | What it holds |
|---|---|
| `states` | One row per state change: new value, time (`last_updated_ts`, `last_changed_ts`), link to the previous state of the same entity (`old_state_id`), and the context (`context_id_bin`, `context_user_id_bin`, `context_parent_id_bin`) |
| `states_meta` | Maps a numeric ID to an entity name such as `input_boolean.front_door_lock` |
| `events`, `event_types`, `event_data` | Events such as `call_service` (someone asked for an action), `automation_triggered`, `homeassistant_start`/`stop`, with the same context fields |
| `recorder_runs` | One row per recorder session: start, end, and `closed_incorrect` when it did not shut down cleanly |
| `statistics` tables | Periodic summaries written every 5 minutes. HomeTrace uses them only as a heartbeat |

Times are stored in UTC; HomeTrace reports them in America/New_York.

### 2.2 Contexts

Every action in Home Assistant runs inside a context. The context ID is a ULID
(a 128-bit ID whose first 48 bits are a millisecond timestamp), stored as 16
raw bytes. When a logged-in user acts, from the dashboard, the phone app or the
REST API, the context carries that user's ID. When an automation acts, it
creates a new context whose parent is the context of whatever triggered it.
So a resident unlocking the door (context A, user = resident_a) can fire an
automation that turns on a light (context B, parent = A).

This is the thread HomeTrace follows. It is also the limit: the user ID
identifies an *account*. Nothing in the record says which device, browser,
token or person was involved.

### 2.3 Other files

| File | Use in HomeTrace |
|---|---|
| `.storage/auth` | User accounts and refresh tokens (client, creation time, last-used time and IP). Maps user IDs to names. Holds secrets, so HomeTrace never reads the token values into its output |
| `.storage/person` | Links accounts to people |
| `.storage/core.entity_registry` | Every known entity, including disabled ones, so HomeTrace can tell "never recorded" from "disabled by design" |
| `configuration.yaml` | Recorder include/exclude rules |
| `automations.yaml` | Automation names and triggers |
| `home-assistant.log` | Failed logins and errors |

Two kinds of credential matter later. A **refresh token** is created when
someone logs in through a browser or app; Home Assistant updates its last-used
time and IP. A **long-lived access token** is made by a user for scripts; Home
Assistant keeps its last-used time equal to its creation time and stores no IP
(confirmed in case01 and case04). Its use therefore cannot be dated from the
auth file.

---

## 3. Threat model and the attack lifecycle

The investigator receives the Home Assistant host after an incident and wants
to know what happened, in what order, and by whom. The adversary may be:

- **a household member** using their own or a shared account,
- **an outsider with a stolen credential**, here a long-lived token, driving
  the house through the REST API, and
- **an adversary who edits the database** after the fact.

Scenario 4 follows the lifecycle stages taught in the course. The table shows
each stage, what the attacker did, and whether the recorder kept a trace.

| Lifecycle stage | Attacker action (case04) | Trace in the recorder? |
|---|---|---|
| Credential access | Steal resident_b's long-lived token | Partly: the token exists in `auth` with its creation time, but no use time or IP |
| Discovery | `GET /api/states` to list every device | **No.** Reads leave no row |
| Actions on objectives | Unlock the front door, turn on the TV and a speaker | Yes, but attributed to resident_b, the token's owner |
| Defense evasion | `recorder.disable` to stop logging | Yes. It was refused (401), and the attempt left a `call_service` event plus a failed-auth log line with the source IP |
| Detection / response | Resident finds the door unlocked and locks it | Yes, attributed to resident_b |

The point of the table: the database records *effects*, attributes them to an
*account*, and is blind to reconnaissance. Telling the attacker from the real
resident needed a second source, the network.

---

## 4. Testbed

| Item | Detail |
|---|---|
| Host | Windows 11 PC (analysis machine, and the attacker in case04, 192.168.1.224) |
| VM | Kali Linux in VirtualBox, bridged networking, 192.168.1.231 |
| Home Assistant | Version 2026.11.3, `docker run` container `homeassistant`, host networking, config in `/home/kali/homeassistant/config`. The same container and version for every case |
| Accounts | `analyst` (owner, admin), `resident_a` and `resident_b` (non-admin, local access only) |
| Simulated devices | Helpers: `input_boolean.front_door_lock`, `living_room_light`, `garage_door`; `input_number.thermostat_setpoint` (60–80) |
| Automations | **Arrival Light**: front door unlocked → living room light on. **Night Lock**: at a set time → front door locked |
| Real devices | Google Cast speakers, a Roku TV and soundbar, a OnePlus phone with the Home Assistant app, the home router (Verizon) |

The simulated helpers give controlled, repeatable devices whose every change
can be checked. The real devices give the noise of a real home: in the
baseline, router speed sensors alone were 1,326 of 1,985 recorded changes.

---

## 5. Evidence handling

The procedure was the same for every case:

1. **Stop cleanly.** `sudo docker stop -t 120 homeassistant`, then confirm
   `Exited (0)`. The 120-second timeout lets the recorder finish writing and
   close the database. (The baseline was stopped with Docker's 10-second
   default and the recorder was killed mid-shutdown, leaving an open run and a
   4 MB write-ahead log. That is why the timeout was changed.)
2. **Copy on the VM** with `cp -p` (keeps timestamps): the database and any
   `-wal`/`-shm` files, logs, `configuration.yaml`, `automations.yaml`,
   `.storage/auth`, `person`, `core.entity_registry`, and in case04 the packet
   capture. Password data (`auth_provider.homeassistant`) and `secrets.yaml`
   were deliberately not acquired.
3. **Hash on the VM** with `sha256sum`, saved as `source_hashes.txt`.
4. **Transfer** through a VirtualBox shared folder to `D:\Capstone\evidence\caseNN_<scenario>\`.
5. **Hash on Windows.** `hash_evidence.py create` checks every file against
   `source_hashes.txt` and writes `manifest.sha256.json`, which also covers
   `source_hashes.txt` itself, so a later edit to the VM-side list would show.
6. **Verify before every analysis.** `hash_evidence.py verify` re-hashes
   everything. It passed before and after every analysis, and again for all
   five cases on December 9.
7. **Analyse a copy.** HomeTrace copies the database (with its WAL and SHM) to
   a temporary folder and opens the copy with `query_only`. The acquired file
   is never opened.
8. **Write case notes** (`notes.md`): what was done, acquisition steps, file
   list, clock offset, results, anything unusual.

| Case | Files | Source match | SHA-256 of the manifest file |
|---|---|---|---|
| case00_baseline | 7 | 7/7 | `be3f321975397832e4e0ba32fa9687a0b2a27503f0cc808ecec5ce29d2dcdc1b` |
| case01_normal | 8 | 8/8 | `8c2719af5f85fd61f6f10ac00151b86eb74424df4d591e4c4e33bc9011846b04` |
| case02_shared | 8 | 8/8 | `d0cb28e7fa0e0e0f54a24c7149b48c61de0a70064f3611d7e447fe6775ad7c00` |
| case03_gaps | 10 | 10/10 | `33cd94046b733f461f3c312c011f3e86d89834ca00ef2033d88ea7bde2943d1a` |
| case04_intrusion | 9 | 9/9 | `86d50b1d3561c64ee4d368294de72856da75e452e11bcc93d0725eb67c2406e1` |

**Sensitive data.** The database holds the home's public IP (a router sensor)
and device names; `auth` holds live token data; the case04 capture holds the
stolen token in clear text. Evidence and output folders are never committed to
git. The case04 token was deleted in Home Assistant right after acquisition.

---

## 6. HomeTrace design

HomeTrace is plain Python 3.10+, standard library only (`sqlite3`, `csv`,
`json`, `zoneinfo`).

| Module | Job |
|---|---|
| `hash_evidence.py` | SHA-256 manifest: `create`, `verify`, and a check against the VM's `source_hashes.txt` |
| `inspect_schema.py` | Lists the tables and columns of a recorder DB |
| `timeline.py` | Parses states and events, attributes each change, assigns confidence, finds gaps, writes `report.html`, `timeline.csv`, `findings.json` |
| `score.py` | Compares a timeline with a ground-truth sheet, step by step |
| `sessions.py` | Lists login sessions from `auth`, failed logins from the log, and matches each user action to candidate sessions |
| `tamper.py` | Consistency checks for deleted, edited or inserted rows |
| `pcap_match.py` | Lists every HTTP API request in a capture with time, source IP, method, path, entity and response code |

### 6.1 Attribution and confidence

| Evidence in the record | Label | Confidence | Basis |
|---|---|---|---|
| The context has a user ID | **user** (account named) | high | Observed. The *account* is known, not the person |
| The context matches an `automation_triggered` or `script_started` event | **automation** (name) | high | Observed |
| A parent context leads back to a user | **triggered** (chain from that user) | medium | Inferred |
| A parent context, origin unknown | **triggered** | low | Inferred |
| None of the above | **unattributed** (device, integration or unknown) | low | Unknown |

Every row also gets a plain-language explanation and its source
(`states.state_id=…`), so a reader can go back to the exact record. An
automation row is high confidence *for the automation*; its link back to the
person who set it off is inferred, and the explanation says so.

### 6.2 Gap detection

HomeTrace reports:

- **Recorder gaps**: time between the end of one recorder run and the start of
  the next, above a threshold (60 s by default).
- **Unclean shutdowns**: runs marked `closed_incorrect`. After a crash, Home
  Assistant back-fills the end time with the next start, so the runs look back
  to back. HomeTrace therefore also measures the **silent tail**: the time
  between the last record in a crashed run and its back-filled end.
- **Open runs**: a last run with no end (the database was copied while running
  or the shutdown never finished).
- **Excluded entities**: entities excluded in `configuration.yaml`, each with
  its last record.
- **Never-recorded entities**: in the registry but with no rows. Disabled
  entities are grouped into one finding, since they do not record by design.

Filters (`--since`, `--until`, `--exclude-domain`, `--exclude-entity`) only
hide rows from the output. Attribution still uses every record, and the report
lists the filters and how many rows they hid.

### 6.3 Scoring

Each ground-truth step has an expected label, such as `user:resident_a`,
`automation:Arrival Light`, `gap:start`, `not recorded` (excluded entity),
`no record` (an action that should leave no row), or `unattributed`.
`score.py` finds the nearest matching change on the same entity within a
tolerance and grades it **correct**, **misattributed**, **unknown** or
**missed**. Steps planned but not carried out are marked `not performed` and
listed, not scored. `--clock-offset` corrects for the VM clock running a few
seconds behind the PC.

### 6.4 Sessions

`sessions.py` lists every refresh token in `auth` (account, client, created,
last used, last IP) without ever writing the token values, and reads failed
logins from `home-assistant.log`. For each user action it lists the sessions of
that account that existed at the time. When more than one fits, the action is
**ambiguous**. Only sessions still alive at acquisition exist in `auth`, and
only their last use is kept.

### 6.5 Tamper checks

These are consistency checks, not proof. Each threshold was calibrated on the
clean case00 and case01 databases.

| Check | What it looks for | Level |
|---|---|---|
| integrity | SQLite `PRAGMA integrity_check` | flag |
| id gaps | Missing `state_id` / `event_id` values inside the range | flag |
| state chain | `old_state_id` pointing to a missing row, another entity or a later row; two rows claiming the same previous state | flag |
| time order | Record times running backwards against row order (more than 10 s for states, 1 s for events) | flag |
| context time | Record time that does not fit the timestamp inside its context ULID | flag |
| user context | A state with a user ID but no event in that context with the same user | flag |
| last_changed | Value and `last_changed` disagree | flag |
| heartbeat | A cleanly closed run missing its 5-minute statistics | warning only |

The heartbeat is a warning because the clean baseline has the same pattern: on
the night of Nov 26 the host slept, the VM paused, and the run shows four
silences of 73–291 minutes. From the database alone, a paused VM and deleted
records look the same.

### 6.6 Packet capture matcher

The recorder never stores network origin. `pcap_match.py` reads a tcpdump
capture of port 8123 (Linux "cooked" or Ethernet link type), finds each
cleartext HTTP request, pairs it with the server's response, and lists each
API call with its source IP and status code. It only works on plain HTTP. With HTTPS the capture would
need the server's keys or a logging proxy.

---

## 7. Method: scenarios and ground truth

Each scenario has a sheet (`scenarios/caseNN_*_ground_truth.csv`) with the
steps written in advance: who acts, from which account and device, on which
entity, and the expected label. During the run, `log_steps.py` stamps the PC
time when Enter is pressed. Before each run the VM clock was compared with the
PC (using the `Date` header from Home Assistant), and host sleep was turned
off.

Two practical issues shaped the scoring:

- **Clock offset.** The VM ran 2–4.5 s behind the PC. Scores use
  `--clock-offset`.
- **Late Enter presses.** On some manual steps Enter was pressed 13–56 s after
  the click. Case01 was scripted, so 10 s tolerance was enough. Case02 and
  case03 were scored at 60 s, and the 10 s result is reported too. A wider
  window is only safe when no other change on the same entity falls within it,
  and that held for every late step. In case04 the logger fell up to 5 minutes
  behind during a fast run of REST commands, so its times were reconciled to
  the recorder and the capture (the original logged times are kept in the
  sheet's notes column). Section 10 discusses what that means for the score.

---

## 8. Results

### 8.1 Summary

| Case | What it tests | Timeline rows (user / automation / unattributed) | Score | Key finding |
|---|---|---|---|---|
| case00 baseline | Real devices, not scored | 1,985 (11 / 0 / 1,974) | not scored | A crash hid 3 h 18 min of lost coverage behind a continuous run table |
| case01 normal | Two residents, analyst, two automations | 54 (6 / 2 / 46) | **8/8** at 10 s | Every account and automation identified, all high confidence |
| case02 shared | One login on two devices | 495 (42 / 1 / 452) | **5/5** at 60 s (3/5 at 10 s), 3 not performed | Every action goes to resident_a; nothing says which device |
| case03 gaps | Downtime and an excluded entity | 723 (16 / 1 / 706) | **9/9** at 60 s (6/9 at 10 s) | 10.7-min gap found within 10 s; three garage actions left no trace |
| case04 intrusion | Stolen token, attack lifecycle | 128 (6 / 0 / 122) | **7/7** at 15 s, 5 not performed, 1 manual | Attacker and resident identical in the DB; only the capture separates them |

Across the four scored scenarios: **29 of 29 scored steps correct, 0
misattributed, 0 missed.**

### 8.2 case00: real-device baseline

The first capture (Nov 25–26) had no helpers, automations or ground truth, so
it was kept as a baseline and not scored. Of 1,985 changes, 11 were user
actions: Google Cast and Roku on/off/pause by `analyst`, each with a matching
`call_service` event. The other 1,974 were device updates, 1,326 of them from
router speed sensors.

Its main lesson was about crashes. Recorder run 1 is marked `closed_incorrect`
(the VM crashed). Home Assistant back-filled its end time with the next start
(20:34:46), so the run table shows no gap at all. But the last record in run 1
is at 17:16:48, so about **3 h 18 min** of coverage was lost, invisible to a
simple gap check. HomeTrace was changed to report this silent tail. A second
unclean shutdown (run 4) was the Windows host going to sleep, which is why
host sleep was turned off for later cases. The last run was left open: the
10-second Docker stop killed the recorder before it closed.

### 8.3 case01: normal household (Nov 27)

Eight steps, run through the REST API with one long-lived token per account
(the token's user ends up in the context exactly as with a dashboard click):
analyst enables Night Lock, locks the door and sets the thermostat;
resident_a unlocks the door, which fires Arrival Light; resident_b changes the
thermostat; analyst turns the light off; Night Lock locks the door on its
timer.

**Result: 8/8 correct at 10 s tolerance, all high confidence.** All eight
matches were 3.56–3.69 s early, which is the VM clock offset. The Arrival
Light step is labelled as the automation, and its explanation traces the chain
back to resident_a's unlock. Night Lock has no parent context, which is
correct for a time trigger.

Not in the plan: saving an automation in the editor reloads all automations,
and each automation entity goes on → unavailable → on **with no user ID**. An
admin changing automations is invisible as a user action in the recorder.

### 8.4 case02: shared account (Dec 4)

One person played two household members sharing the `resident_a` login: one
on the PC browser (192.168.1.224), one on the phone (192.168.1.232). For the
database this is the same as two people, since it never sees who holds the
device.

The run did not go to plan. The new Home Assistant 2026.11 home dashboard for
non-admin users shows devices by area, and the helpers had no area, so they
were hidden. Three of eight planned steps could not be done, and about 11
unplanned taps happened while searching for the controls: media players on and
off, an extra garage change, a manual run of Arrival Light, and switching the
Arrival Light automation off.

**Result: 5/5 performed steps correct** at 60 s (3/5 at 10 s, because Enter
was pressed about 50 s late on two steps). Every resident_a change, planned or
accidental, was attributed to resident_a with high confidence, and resident_b's
step to resident_b.

The session data showed two resident_a sessions with different last-used IPs
(.224 and .232). That proves two devices were in use, but the recorder names
only the account, so HomeTrace could not say which device made which change.
That was the expected finding. The accidental automation switch-off is a
useful real example: a non-admin household member can silently disable a
security automation, and the recorder keeps who did it.

### 8.5 case03: incomplete logs (Dec 4)

Two kinds of gap together. The garage door was excluded from the recorder in
`configuration.yaml`, and Home Assistant was stopped for about 10 minutes in
the middle of the run. resident_a and resident_b each changed the garage door
(three times in total), and the other steps were ordinary.

**Result: 9/9 correct** at 60 s (6/9 at 10 s, Enter about 13 s late).

- The recorder gap was found at **13:41:50–13:52:30** (10.7 minutes). Its
  start was 10 s and its end 5 s from the logged stop and start commands.
- The three garage actions left **no rows at all**. HomeTrace reported the
  entity as excluded, with its last record (01:58:45, before the exclusion
  took effect). It cannot say who touched the garage, or that anyone did.
- States restored at startup were correctly labelled unattributed.
- Unplanned: resident_b nudged the thermostat 66 → 67 at 13:54:57. It was
  found and attributed.

Whatever happens during downtime or on an excluded entity is simply gone. The
tool can only report that the evidence is missing and where.

### 8.6 case04: intrusion with a stolen token (Dec 7)

resident_b had made a long-lived token named `backup-script`. The attacker
used it from the Windows PC (192.168.1.224) through the REST API, while
resident_b used the phone (192.168.1.232). A tcpdump capture on the Kali host
recorded all traffic to port 8123 (1,661 packets).

**What the capture showed.** `pcap_match.py` found exactly five requests from
the PC:

| Time | Request | Status | Step |
|---|---|---|---|
| 21:41:35 | `GET /api/states` | 200 | 3, discovery |
| 21:43:57 | `input_boolean/turn_off` front door | 200 | 4, unlock |
| 21:46:39 | `media_player/turn_on` Roku TV | 200 | 6 |
| 21:47:48 | `media_player/turn_on` speaker | 200 | 7 |
| 21:48:26 | `recorder/disable` | **401** | 8, defense evasion |

All of resident_b's own actions came from the phone.

**Result: 7/7 scored steps correct** (clock offset 0, tolerance 15 s). Five
planned steps produced no scored record and are listed: a light tap that did
not register, Arrival Light firing on a light that was already on, a speaker
that was already idle, step 9 (below), and step 10 (skipped because step 8 was
refused). Step 8 was checked by hand.

**Findings:**

1. **A stolen non-admin token cannot blind the recorder.** `recorder.disable`
   was refused with 401 because resident_b is not an admin. The router sensors
   kept recording every 30 s straight through.
2. **The evasion attempt left traces.** The refused call appears as a
   `call_service` event at 21:48:26, and the HTTP layer logged a failed
   request from 192.168.1.224 at the same second. Trying to turn off the log
   produced log entries.
3. **Attacker and resident are identical in the database.** All six user
   actions are attributed to resident_b, and all six are ambiguous against the
   session list. This is the core finding.
4. **The token is in `auth`, but its use cannot be dated.** `backup-script`
   shows last-used equal to created (20:40:11) and no IP.
5. **Real-device attribution is uneven.** The Roku TV turn-on kept
   resident_b's context and was attributed. The speaker was already idle, so
   its turn-on recorded no change at all. The physical remote turned off the
   TV, soundbar and speaker, labelled unattributed, which is correct since no
   Home Assistant user did it.
6. **A command that "succeeded" never arrived.** Step 9 (open the garage)
   printed `ok` in PowerShell, but the capture has no such request and the
   recorder has no event or state for it. Without the capture, the operator's
   own log would have been wrong.

### 8.7 Tamper test

`tests/tamper_test.py` made 12 edited copies of the case01 database, plus a
clean copy, and ran `tamper.py` on each. The evidence itself was never
touched.

| Edit | Result | Checks that fired |
|---|---|---|
| None (clean copy) | **clean** (no false alarm) | none |
| Delete resident_a's unlock | caught | id gaps, state chain |
| Delete it and re-link the chain | caught | id gaps, last_changed |
| Delete it, re-link, and delete its event | caught | id gaps, last_changed |
| Delete everything after Night Lock (the tail) | **warned only** | heartbeat |
| Swap the user on the state only | caught | user context |
| Swap the user on the state *and* its event | **not caught** | none |
| Move the unlock one hour earlier | caught | context time, state chain, time order |
| Move it 5 s, rewriting every time field and the context ID | caught | time order |
| Change the thermostat value 72 → 75 | **not caught** | none |
| Change the unlock's value off → on (hide it) | caught | last_changed |
| Append a fake state row | caught | time order, user context |
| Append a fake state row with a matching event | caught | time order |

**9 of 12 caught, 1 warned, 2 not caught; clean copy clean.**

The two misses show the limit of internal checks. A consistent edit that
changes a value, or changes the user on both linked records, leaves nothing
inconsistent to find. Deleting the tail looks like a stop, and only the
missing heartbeat hints at it. Catching these needs a second copy of the data
kept somewhere the attacker cannot reach.

On the real cases: case00–case03 had no flags (only the known heartbeat
warning). In case04 there was one flag: a Google speaker updated twice 12 ms
apart on Dec 4, days before the run, and the two rows claim the same previous
state. That is a benign device timing quirk, so it is a false positive on real
data, and it is reported as one. There were no flags in the case04 window,
which fits finding 1: the recorder was never stopped, so there was nothing to
hide.

---

## 9. Discussion

### 9.1 What the evidence can and cannot show

| Question | Can the recorder answer it? |
|---|---|
| When did the state change? | Yes, to the millisecond (by the VM's clock) |
| Which account caused it? | Yes, when the action came from a logged-in user |
| Which automation caused it? | Yes, and through which chain |
| Which person? | **No.** Shared logins and stolen tokens look the same |
| Which device or IP? | **No.** Session data narrows it to "these sessions existed"; only the network can say which |
| What happened while the recorder was off? | **No.** Only that it was off, and for how long |
| What happened on an excluded entity? | **No.** Only that it is excluded |
| Did someone read or explore? | **No.** Reads leave no rows |
| Was the database edited? | Partly. Clumsy edits yes, consistent ones no |

### 9.2 Lessons from the runs

- **Account is not person.** This held in every scenario that tested it. A
  report that says "resident_a unlocked the door" is overstating; "the
  resident_a account" is what the evidence supports.
- **Crashes hide loss.** The back-filled end time in `recorder_runs` makes a
  crash look like continuous coverage. Checking the silent tail found 3 h 18
  min of loss in the baseline.
- **Logging can be turned off in quiet ways.** Excluding an entity in
  configuration, or an admin stopping the recorder, removes evidence without
  any error. A non-admin could not do it in case04, but an admin token could.
- **Administrative changes are not user actions.** Saving automations
  produced changes with no user ID.
- **The operator's log is evidence too, and it can be wrong.** The step logger
  lagged, and in case04 a command reported success but never reached the
  server. Independent timestamps (the recorder, the capture) were more
  reliable than the human log.
- **The interface shapes the evidence.** In case02, the dashboard hid the
  controls, and the result was about 11 accidental actions. The tool attributed
  them all correctly, but a careless analyst could have read them as
  deliberate.
- **Slider drags are many records.** Dragging the thermostat from 72 to 62 to
  68 wrote 16 rows, one per step.

### 9.3 Recommendations for defenders

1. Put Home Assistant behind a reverse proxy that logs source IP per request,
   or keep network logs. That is the only way to separate a stolen token from
   its owner.
2. Treat long-lived tokens as high-value: list them, name their purpose, and
   revoke unused ones. Their use cannot be audited from `auth`.
3. Do not exclude security-relevant entities (locks, doors, alarms) from the
   recorder.
4. Keep a second copy of events off the host (another machine or an
   append-only store). Internal checks cannot catch consistent edits.
5. Keep the host awake and on stable power. Sleep and crashes create gaps that
   look like tampering.
6. Limit admin accounts: the 401 on `recorder.disable` was the one thing that
   stopped the attacker from blinding the log.

---

## 10. Limitations and threats to validity

- **Small and single-operator.** Four scenarios, 29 scored steps, one person
  playing every role. The numbers show the method works on these cases, not
  that it generalises.
- **One Home Assistant version** (2026.11.3, schema 53). Other versions may
  store contexts differently.
- **Simulated devices.** The helpers behave cleanly. Real devices were
  included, and they already behaved less predictably (an idle speaker that
  ignored a turn-on; a remote that changed three devices).
- **Scoring tolerance.** Case02 and case03 needed 60 s because of late Enter
  presses. Both results are reported, and every widened match was checked to
  have no competing change on the same entity.
- **Case04 timing is not independent.** The ground-truth times were
  reconciled to the recorder and the capture after the logger lagged, so the
  time differences are zero by construction. The *attribution* part of the
  score is still a real test, since the expected label comes from who acted,
  not from the tool. The capture gives an independent check of which requests
  came from where.
- **Tamper edits were designed by the person who wrote the checks.** A real
  adversary who knows the checks would make consistent edits, which is
  exactly what the two misses show.
- **Cleartext HTTP.** The capture matcher works because the testbed used
  `http://`. A real install with HTTPS would need a proxy log instead.
- **Only last use is kept** for sessions, and only sessions alive at
  acquisition. Earlier activity on a session is not recoverable from `auth`.

---

## 11. Future work

- **Router and network logs** (DHCP leases, connection logs) cross-checked
  with each action, to tie actions to devices without a packet capture.
- **Anti-forensics on the live system**: deletion through Home Assistant's own
  purge service, log rotation, and an admin-token attacker who *can* disable
  the recorder (the sub-test that could not run in case04).
- **A larger evaluation** of 15–20 scenarios, with several operators and real
  devices only.
- **HTTPS deployments**: source IP from a reverse-proxy log instead of a
  capture.
- **External timestamps** for ground truth in fast, scripted runs, instead of
  a manual logger.

---

## 12. Conclusion

HomeTrace shows that Home Assistant's recorder is useful evidence when it is
read carefully. Following the context on each change, the tool attributed
every scored step correctly across four scenarios, found a ten-minute outage
within ten seconds, flagged an excluded entity, and caught most kinds of
database tampering without false alarms on clean data.

The limits are the more important result. The evidence identifies an
*account*, rarely a *person*, and never a device. It is blind to reading, to
downtime and to excluded entities, and a crash can hide hours of loss behind a
run table that looks continuous. In the intrusion scenario, the stolen token
and its real owner were identical in the database; only the network told them
apart. An investigator who knows where these logs go blind can say what they
show with confidence, and can say plainly what they do not.

---

## Appendix A. Reproducing the analysis

From `D:\Capstone` in PowerShell (Python 3.10+, `pip install tzdata` for local
times on Windows). Shown for case03; the other cases differ only in the folder
name, time window and clock offset (see each case's `notes.md`).

```
python hometrace\hash_evidence.py verify evidence\case03_gaps
python hometrace\timeline.py evidence\case03_gaps\home-assistant_v2.db `
    --auth evidence\case03_gaps\auth --person evidence\case03_gaps\person `
    --registry evidence\case03_gaps\core.entity_registry `
    --config evidence\case03_gaps\configuration.yaml `
    --since "2026-12-04 02:00" --until "2026-12-04 14:12" --out output\case03_gaps
python hometrace\score.py output\case03_gaps\timeline.csv `
    scenarios\case03_gaps_ground_truth.csv --clock-offset 3.5 --tolerance 60 `
    --out output\case03_gaps\score.csv
python hometrace\sessions.py --auth evidence\case03_gaps\auth `
    --person evidence\case03_gaps\person --log evidence\case03_gaps\home-assistant.log `
    --timeline output\case03_gaps\timeline.csv --out output\case03_gaps\sessions
python hometrace\tamper.py evidence\case03_gaps\home-assistant_v2.db `
    --out output\case03_gaps\tamper.json
python hometrace\pcap_match.py evidence\case04_intrusion\case04_capture.pcap --port 8123 `
    --label 192.168.1.224=attacker-PC --label 192.168.1.232=resident-phone `
    --out output\case04_intrusion\pcap_calls.csv
python tests\tamper_test.py evidence\case01_normal\home-assistant_v2.db `
    scenarios\case01_normal_ground_truth.csv tests\tamper
```

| Case | Window (local) | Clock offset | Tolerance |
|---|---|---|---|
| case01 | 2026-11-27 16:15:30 – 16:26:00 | measured 3.6 s (absorbed by tolerance) | 10 s |
| case02 | 2026-12-04 00:00 – 01:33 | 3 s | 60 s |
| case03 | 2026-12-04 02:00 – 14:12 | 3.5 s | 60 s |
| case04 | 2026-12-07 21:33:00 – 21:55:30 | 0 s (sheet reconciled) | 15 s |

## Appendix B. Glossary

| Term | Meaning |
|---|---|
| Recorder | The Home Assistant integration that writes history to SQLite |
| Context | The ID attached to every action, with an optional user ID and parent ID |
| ULID | A sortable 128-bit ID; its first 48 bits are a millisecond timestamp |
| Helper | A virtual device in Home Assistant (`input_boolean`, `input_number`) |
| Refresh token | Created at each login; last-used time and IP are kept |
| Long-lived access token | Made by a user for scripts; its use is not tracked |
| WAL / SHM | SQLite's write-ahead log and shared-memory files, part of the database until checkpointed |
| `closed_incorrect` | Marks a recorder run that did not shut down cleanly |
| Ground truth | The log of what was actually done, kept during each scenario |
| Chain of custody | The record (here, hashes on both machines) proving the evidence was not changed |
