# HomeTrace — Evidence-Aware Smart-Home Forensics

**Phase 1:** Cyber Attack Lifecycle term project (due **Dec 11, 2026**)
**Phase 2:** EE G9701 capstone (Spring 2027), supervised by Prof. Soryal

HomeTrace reconstructs what happened in a smart home from Home Assistant's
recorder database. For every event it says what the evidence **shows**,
what can only be **inferred**, and what remains **unknown**.

---

## Folder layout

```
D:\Capstone
├── README.md                  ← this file
├── requirements.txt           ← none needed for Phase 1 (Python stdlib only)
├── docs\
│   ├── plan.md                ← 3-week schedule and scope
│   ├── setup-home-assistant.md← Home Assistant (Docker) on the VM (Kali since Nov 2026)
│   └── evidence-handling.md   ← how to collect, copy and hash the database
├── hometrace\                 ← the tool
│   ├── hash_evidence.py       ← SHA-256 manifest: create + verify
│   ├── inspect_schema.py      ← prints the tables/columns of a recorder DB
│   └── timeline.py            ← parser, attribution, gap detection, report
├── scenarios\
│   ├── README.md              ← what each scenario tests
│   └── ground_truth_template.csv
├── evidence\                  ← acquired copies, one folder per case (not in git)
├── output\                    ← generated timelines and reports (not in git)
└── tests\
    └── make_sample_db.py      ← builds a fake recorder DB to test the tool
```

## Quick start (Windows, PowerShell)

Python 3.10+ is the only requirement (plus `pip install tzdata` on Windows for local times).

```powershell
cd D:\Capstone

# 1. Test the tool on a sample database (no Home Assistant needed)
python tests\make_sample_db.py evidence\sample\home-assistant_v2.db
python hometrace\hash_evidence.py create evidence\sample
python hometrace\inspect_schema.py evidence\sample\home-assistant_v2.db
python hometrace\timeline.py evidence\sample\home-assistant_v2.db `
    --auth evidence\sample\auth --person evidence\sample\person `
    --registry evidence\sample\core.entity_registry --out output\sample

# 2. Later, on real evidence from your Home Assistant VM
python hometrace\hash_evidence.py create evidence\case01_normal
python hometrace\hash_evidence.py verify evidence\case01_normal
python hometrace\timeline.py evidence\case01_normal\home-assistant_v2.db `
    --auth evidence\case01_normal\auth --person evidence\case01_normal\person `
    --registry evidence\case01_normal\core.entity_registry --out output\case01_normal
```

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

| Evidence in the record | HomeTrace label | Confidence |
|---|---|---|
| `context_user_id` is set | **user** (account named) | Observed: the *account* is known, not the *person* |
| Context matches an `automation_triggered` / `script_started` event | **automation** (name) | Observed |
| `context_parent_id` set, no matching automation | **triggered** (chain) | Inferred |
| None of the above | **unattributed** (device, integration or unknown) | Unknown |

Gaps are flagged when the recorder was not running (between recorder runs)
or when an entity has no records for longer than a threshold.
