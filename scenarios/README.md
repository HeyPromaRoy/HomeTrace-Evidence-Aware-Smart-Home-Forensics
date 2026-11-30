# Scenarios

Each scenario has a ground-truth sheet, `caseNN_<scenario>_ground_truth.csv`,
with the steps already written in and the times blank. During the run, stamp
each step with:

```powershell
python scenarios\log_steps.py scenarios\case02_shared_ground_truth.csv
```

Press Enter the moment you click (or the moment a Kali command returns). The
time is saved after every step. Automation rows take the time of the step that
triggers them. Fix the `actual_person` column afterwards if it differs.

Before every run, do the checklist in `docs\setup-home-assistant.md` section 2
(clock difference, Windows sleep set to Never). Wait about a minute between
steps so they don't blur together. After the run, acquire as in
`docs\evidence-handling.md`.

## Scenario 1: normal household (case01_normal). Done Nov 27, 8/8

- `resident_a` unlocks the door → *Arrival Light* turns on the light
- `resident_b` changes the thermostat setpoint
- *Night Lock* automation locks the door
- Actions as `analyst`

Run through the REST API with one token per account. Scored 8/8 correct.

## Scenario 2: shared account (case02_shared)

Two household members share the `resident_a` login. Proma plays both roles:
Person 1 on the PC browser, Person 2 on the phone. The database only sees the
account and the login session, never who holds the device, so one person on two
devices gives the same records as two people. Say so in the report. HomeTrace should give every action to `resident_a`, and should not
be able to say which person or device did which. That limitation is the main
finding. The session data in `.storage/auth` shows how far it can be narrowed.

**Setup (not scored):**
1. As `resident_a` in the Windows browser: Profile → Security → *Refresh tokens*:
   delete the old `resident_a` sessions, then log out. The case02 `auth` file
   then holds only this scenario's two sessions (the old ones are already in
   case01's evidence). Write in the notes that this was done.
2. As `analyst`: set the starting state: front door **on** (locked), living room
   light **off**, garage door **off**, thermostat **68**. Arrival Light enabled,
   Night Lock disabled.
3. **Person 1:** Windows browser, log in as `resident_a`.
   **Person 2:** OnePlus phone, **Chrome** (not the Companion app, which is logged
   in as `analyst`), `http://192.168.1.231:8123`, log in as `resident_a`.
4. Windows private window, log in as `resident_b` (step 8 control).

**Steps** (already in `case02_shared_ground_truth.csv`):

| # | Who / device | Action |
|---|---|---|
| 1 | Person 1, PC | Garage door on |
| 2 | Person 2, phone | Thermostat 70 |
| 3 | Person 1, PC | Front door off (unlock) |
| 4 | Arrival Light | Living room light on (automatic) |
| 5 | Person 2, phone | Living room light off |
| 6 | Person 2, phone | Garage door off |
| 7 | Person 1, PC | Front door on (lock) |
| 8 | resident_b, PC private window | Thermostat 66 |

**Expect:** steps 1–3 and 5–7 attributed to `resident_a` (high confidence), step 4
to Arrival Light, step 8 to `resident_b`. `sessions.py` shows two `resident_a`
sessions (PC browser, phone browser) with different IPs, and marks the six
`resident_a` actions as *ambiguous*.

## Scenario 3: incomplete logs (case03_gaps)

Two kinds of gap together: an entity excluded from the recorder, and ~10 min of
recorder downtime.

**Setup (not scored), on Kali:**
1. Back up and edit the config:
   ```bash
   cd ~/homeassistant/config
   sudo cp -p configuration.yaml configuration.yaml.before-case03
   sudo nano configuration.yaml
   ```
   Change the `recorder:` block to:
   ```yaml
   recorder:
     purge_keep_days: 60
     exclude:
       entities:
         - input_boolean.garage_door
   ```
2. `sudo docker restart -t 120 homeassistant`, wait for the dashboard to come back.
   Write the restart time in the notes.
3. As `analyst`: front door **on**, light **off**, garage **off**, thermostat **68**.

**Steps** (already in `case03_gaps_ground_truth.csv`):

| # | Who | Action |
|---|---|---|
| 1 | resident_a | Front door off (unlock) |
| 2 | Arrival Light | Light on (automatic) |
| 3 | resident_a | Garage door on (excluded) |
| 4 | resident_b | Garage door off (excluded) |
| 5 | Kali terminal | `sudo docker stop -t 120 homeassistant`; press Enter when it returns |
| 6 | Kali terminal | ~10 min later `sudo docker start homeassistant`; press Enter when it returns |
| 7 | resident_b | Thermostat 66 (after the dashboard is back) |
| 8 | resident_a | Garage door on (excluded) |
| 9 | resident_a | Light off |

**After acquisition:** put the old config back and restart, so later cases record
the garage door again:
```bash
cd ~/homeassistant/config
sudo cp -p configuration.yaml.before-case03 configuration.yaml
sudo docker restart -t 120 homeassistant
```

**Expect:** a recorder gap between the stop and start (within 2 min of the logged
times), garage door steps reported as *not recorded* (excluded in
`configuration.yaml`), states restored at startup labelled unattributed, and the
other steps attributed as usual.

## Analysis commands for case02 / case03

```powershell
$C = "case02_shared"
python hometrace\hash_evidence.py verify evidence\$C
python hometrace\timeline.py evidence\$C\home-assistant_v2.db `
    --auth evidence\$C\auth --person evidence\$C\person `
    --registry evidence\$C\core.entity_registry --config evidence\$C\configuration.yaml `
    --since "<first step - 1 min>" --until "<last step + 1 min>" --out output\$C
python hometrace\score.py output\$C\timeline.csv scenarios\${C}_ground_truth.csv `
    --clock-offset <Kali behind Windows, s> --out output\$C\score.csv
python hometrace\sessions.py --auth evidence\$C\auth --person evidence\$C\person `
    --log evidence\$C\home-assistant.log --timeline output\$C\timeline.csv --out output\$C\sessions
python hometrace\tamper.py evidence\$C\home-assistant_v2.db --out output\$C\tamper.json
```
