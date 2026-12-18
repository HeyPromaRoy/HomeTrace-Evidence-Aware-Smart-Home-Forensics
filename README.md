# HomeTrace - Evidence-Aware Smart-Home Forensics

Cyber Attack Lifecycle term project, Fall 2026.

HomeTrace reconstructs what happened in a smart home from Home Assistant's
recorder database. For every state change it gives a label (**user**,
**automation**, **triggered** or **unattributed**), a confidence level and the
database row behind it. It also reports what the evidence cannot show:
recorder downtime, entities excluded from logging, silent stretches before a
crash, and signs of tampering.

## Results

Testbed: Home Assistant 2026.11.3 in Docker on a Kali Linux VM, with simulated
helpers, real devices (Roku TV, Google Cast speakers, phone, router) and three
accounts. Evidence was hashed on the VM and again on Windows for every case.

| Case | What it tests | Score |
|---|---|---|
| case00_baseline | Real devices only | not scored (a crash hid 3 h 18 min of lost coverage) |
| case01_normal | Two residents, analyst, two automations | 8/8 |
| case02_shared | One login used on two devices | 5/5 (3 steps not performed) |
| case03_gaps | Recorder downtime and an excluded entity | 9/9 |
| case04_intrusion | Stolen long-lived token, along the attack lifecycle | 7/7 |

29 of 29 scored steps correct. The tamper test on edited copies of case01
caught 9 of 12 kinds of edit, warned on one more, and raised no false alarm on
the clean copy.

The limits matter more than the score. The recorder names the **account**
behind an action, never the person or the device: in case04 the attacker and
the real resident looked identical in the database, and only a packet capture
(`pcap_match.py`) told them apart. Reads leave no rows, and anything that
happens during downtime or on an excluded entity leaves no trace at all.

---

## Folder layout

```
HomeTrace-Evidence-Aware-Smart-Home-Forensics\
├── README.md                  ← this file
├── requirements.txt           ← none needed (Python stdlib only)
├── docs\
│   ├── setup-home-assistant.md← the Kali VM testbed: HA container, accounts, helpers, automations
│   └── evidence-handling.md   ← how to stop HA, copy, transfer and hash the evidence
├── hometrace\                 ← the tool
│   ├── hash_evidence.py       ← SHA-256 manifest: create + verify (+ check against source_hashes.txt)
│   ├── inspect_schema.py      ← prints the tables/columns of a recorder DB
│   ├── timeline.py            ← parser, attribution + confidence, gap detection, report
│   ├── score.py               ← compares a timeline with the ground truth
│   ├── sessions.py            ← login sessions (.storage/auth) and failed logins (log)
│   ├── tamper.py              ← consistency checks for edited/deleted records
│   └── pcap_match.py          ← ties each REST API call in a capture to its source IP
├── scenarios\
│   ├── README.md              ← what each scenario tests, step by step
│   ├── log_steps.py           ← stamps step times into a ground-truth sheet during a run
│   ├── ground_truth_template.csv
│   └── caseNN_<scenario>_ground_truth.csv
├── evidence\                  ← acquired copies, one folder per case (not in git)
├── output\                    ← generated timelines and reports (not in git)
└── tests\
    ├── make_sample_db.py      ← builds a fake recorder DB to test the tool
    └── tamper_test.py         ← labelled tampered copies + which ones tamper.py catches
                                 (copies go to tests\tamper\, not in git)
```

## Quick start (Windows, PowerShell)

Python 3.10+ is the only requirement (plus `pip install tzdata` on Windows for local times).
Run everything from the repo folder.

```powershell
# 1. Test the tool on a sample database (no Home Assistant needed)
python tests\make_sample_db.py evidence\sample\home-assistant_v2.db
python hometrace\hash_evidence.py create evidence\sample
python hometrace\inspect_schema.py evidence\sample\home-assistant_v2.db
python hometrace\timeline.py evidence\sample\home-assistant_v2.db `
    --auth evidence\sample\auth --person evidence\sample\person `
    --registry evidence\sample\core.entity_registry --out output\sample

# 2. On real evidence acquired from the Kali VM (docs\evidence-handling.md)
python hometrace\hash_evidence.py create evidence\case01_normal
python hometrace\hash_evidence.py verify evidence\case01_normal
python hometrace\timeline.py evidence\case01_normal\home-assistant_v2.db `
    --auth evidence\case01_normal\auth --person evidence\case01_normal\person `
    --registry evidence\case01_normal\core.entity_registry `
    --config evidence\case01_normal\configuration.yaml `
    --since "2026-11-27 16:15:30" --until "2026-11-27 16:26:00" --out output\case01_normal

# 3. Score the timeline against the ground truth
python hometrace\score.py output\case01_normal\timeline.csv `
    scenarios\case01_normal_ground_truth.csv --out output\case01_normal\score.csv

# 4. Sessions and failed logins (secrets in auth are never written out)
python hometrace\sessions.py --auth evidence\case01_normal\auth `
    --person evidence\case01_normal\person --log evidence\case01_normal\home-assistant.log `
    --timeline output\case01_normal\timeline.csv --out output\case01_normal\sessions

# 5. Tamper checks on the DB, and the tamper test on labelled copies
python hometrace\tamper.py evidence\case01_normal\home-assistant_v2.db --out output\case01_normal\tamper.json
python tests\tamper_test.py evidence\case01_normal\home-assistant_v2.db `
    scenarios\case01_normal_ground_truth.csv tests\tamper

# 6. API calls and their source IPs from a packet capture (case04)
python hometrace\pcap_match.py evidence\case04_intrusion\case04_capture.pcap --port 8123 `
    --label 192.168.1.224=attacker-PC --label 192.168.1.232=resident-phone `
    --out output\case04_intrusion\pcap_calls.csv
```

`score.py` grades each ground-truth step as correct, misattributed, unknown or
missed; steps planned but not carried out are listed as not performed. Use
`--clock-offset` if the VM clock differs from the PC clock and `--tolerance`
for manual runs where steps were stamped late. The settings used for each case
are in its `notes.md`.

Open `output\<case>\report.html` in a browser. `timeline.csv` has the same rows
for analysis in Excel.

Real homes are noisy (the router speed sensors alone were two thirds of the
baseline). To narrow the timeline, add any of these to the `timeline.py` command:

```powershell
--exclude-domain sensor                 # hide a whole domain (repeatable)
--exclude-entity "sensor.verizon_*"     # hide an entity or pattern (repeatable)
--since "2026-11-27 16:00" --until "2026-11-27 17:00"   # local time, in --tz
```

Filters only hide rows. Attribution still uses every record, and the report
lists the filters and how many rows they hid.

## How attribution works

| Evidence in the record | HomeTrace label | Confidence | Basis |
|---|---|---|---|
| `context_user_id` is set | **user** (account named) | high | Observed: the *account* is known, not the *person* |
| Context matches an `automation_triggered` / `script_started` event | **automation** (name) | high | Observed |
| `context_parent_id` set, parent context has a user | **triggered** (chain from that user) | medium | Inferred |
| `context_parent_id` set, origin unknown | **triggered** (chain) | low | Inferred |
| None of the above | **unattributed** (device, integration or unknown) | low | Unknown |

Gaps are flagged when the recorder was not running (between recorder runs),
when a crashed run went silent before its backfilled end, when an entity exists
but has no records, and when `configuration.yaml` excludes an entity (`--config`).

## Tamper checks

`tamper.py` looks for signs that rows were deleted, edited or inserted: missing
IDs, broken `old_state_id` chains, times running backwards, record times that
don't match the time inside their context ID, user IDs with no matching event,
`last_changed` that disagrees with the value, and missing 5-minute statistics
heartbeats (a warning only, since host sleep does the same). On case01, 9 of 12
labelled edits are caught, 1 more is warned about, and the clean copy has no
false alarms. Changing a value, or changing the user on both the state and its
event, is not caught.
