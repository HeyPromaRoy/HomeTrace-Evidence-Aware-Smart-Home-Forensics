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

## Scenario 1: normal household (case01_normal)

- `resident_a` unlocks the door → *Arrival Light* turns on the light
- `resident_b` changes the thermostat setpoint
- *Night Lock* automation locks the door
- Actions as `analyst`

**Result (Nov 27):** run through the REST API with one token per account. 8/8
correct at 10 s tolerance, all high confidence; the Arrival Light change traces
back to resident_a's unlock. Saving the automations beforehand made each
automation entity go unavailable and back with no user ID, so admin config
changes don't show as user actions.

## Scenario 2: shared account (case02_shared)

Two household members share the `resident_a` login. Proma plays both roles:
Person 1 on the PC browser, Person 2 on the phone. The database only sees the
account and the login session, never who holds the device, so one person on two
devices gives the same records as two people. HomeTrace should give every action to `resident_a`, and should not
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

**Result (Dec 4):** steps 2, 4 and 6 could not be done (the 2026.11 dashboard
hid the helpers from non-admins, see `docs\setup-home-assistant.md` section 5),
and about 11 unplanned taps happened while looking for the controls. 5/5
performed steps correct at 60 s (3/5 at 10 s, Enter pressed late). Every
resident_a change, planned or not, went to resident_a; the two sessions (.224 PC,
.232 phone) prove two devices but not which one made each change. One accidental
tap switched Arrival Light off: a non-admin can quietly disable a security
automation, and the recorder keeps who did it.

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
   Add the `exclude:` lines to the existing `recorder:` block:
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

**Result (Dec 4):** 9/9 correct at 60 s (6/9 at 10 s). The gap was found at
13:41:50–13:52:30, 10 s and 5 s from the logged stop and start. The three garage
actions left no rows at all; HomeTrace can only report the entity as excluded,
with its last record. The 606-minute gap earlier that day is the planned
overnight stop between setup and the run. An unplanned resident_b thermostat
change (66 → 67) was found and attributed.

## Scenario 4: intrusion with a stolen token (case04_intrusion)

An attack run on the real devices, laid out along the attack lifecycle. resident_b
once made a long-lived access token for a script. An attacker steals it and drives
the house through the REST API from a different machine (the Windows PC).
resident_b's normal use is on their phone.

| Lifecycle stage | Steps |
|---|---|
| Credential access | the long-lived token for resident_b (setup 3) |
| Discovery | 3: `GET /api/states` |
| Actions on objectives | 4–7: unlock the door, real Roku TV and Google speaker on |
| Defense evasion | 8–10: `recorder.disable`, open the garage, `recorder.enable` |
| Noise / the device itself | 11: power button on the real Roku remote |
| Detection and response | 12–13: resident_b locks the door and closes the garage from the phone |

The stage names follow the MITRE ATT&CK tactics, with "actions on objectives"
from the intrusion kill chain.

**What the records can and can't show.** The REST calls carry resident_b's user
ID, so the recorder will give them to resident_b, as with a shared login. The
auth file won't separate them either: Home Assistant does not update the last-used
time or IP of a long-lived token (see `sessions.py`). The only thing that tells
the attacker (Windows PC) apart from resident_b (phone) is the network, so this run
also takes a packet capture on Kali.

**Setup (not scored):**
1. Checklist in `docs\setup-home-assistant.md` section 2 (clock difference, Windows
   sleep set to Never). Turn the Roku TV and the Living Room speaker off.
2. As `analyst`: front door **on** (locked), light **off**, garage **off**,
   thermostat **68**. Arrival Light enabled, Night Lock disabled.
3. Windows private window, log in as `resident_b`: Profile → Security →
   *Long-lived access tokens* → Create, name it `backup-script`, copy the token.
   Leave this window open (the token is shown only once), then log out.
4. Phone Chrome: log out of resident_a, log in as `resident_b`.
5. Kali, second terminal tab: start the capture and leave it running:
   ```bash
   sudo tcpdump -i any -s 0 -w /home/kali/case04_capture.pcap 'tcp port 8123'
   ```
6. Windows, a second PowerShell window (the attacker), with the token on the clipboard:
   ```powershell
   $HA = "http://192.168.1.231:8123"
   $H = @{ Authorization = "Bearer $((Get-Clipboard).Trim())" }
   function Send-HA($svc, $ent) {
       $body = if ($ent) { @{ entity_id = $ent } | ConvertTo-Json } else { "{}" }
       Invoke-RestMethod -Method Post "$HA/api/services/$svc" -Headers $H -ContentType "application/json" -Body $body | Out-Null
       "ok $(Get-Date -Format HH:mm:ss.fff)"
   }
   ```

**Steps** (already in `case04_intrusion_ground_truth.csv`):

| # | Who / where | Action |
|---|---|---|
| 1 | resident_b, phone | Living room light on |
| 2 | resident_b, phone | Living room light off |
| 3 | attacker, PowerShell | `(Invoke-RestMethod "$HA/api/states" -Headers $H).entity_id \| Select-Object -First 15` |
| 4 | attacker | `Send-HA input_boolean/turn_off input_boolean.front_door_lock` |
| 5 | Arrival Light | Light on (automatic) |
| 6 | attacker | `Send-HA media_player/turn_on media_player.living_room_living_room_roku_tv` |
| 7 | attacker | `Send-HA media_player/turn_on media_player.living_room` |
| 8 | attacker | `Send-HA recorder/disable` |
| 9 | attacker | `Send-HA input_boolean/turn_on input_boolean.garage_door` |
| 10 | attacker | `Send-HA recorder/enable` |
| 11 | Proma at the TV | Power button on the Roku remote |
| 12 | resident_b, phone | Front door on (lock) |
| 13 | resident_b, phone | Garage door off |

If step 8 is refused (401: recorder services may be admin-only), type the error as
the step note, skip step 10, and step 9 then becomes a normal recorded action
(`user:resident_b`). That is a finding too.

**After the run:** stop the capture with Ctrl+C, then acquire as usual, plus
`case04_capture.pcap` into the case folder and `source_hashes.txt`. The capture
holds the token in clear text, so after acquisition delete the `backup-script`
token (resident_b → Security) and note it in `notes.md`.

**Expect:** steps 4, 6, 7 attributed to resident_b (high), step 5 to Arrival Light,
step 3 and 9 leave no state rows, step 11 unattributed (low). Unknown in advance:
whether the `recorder.disable` call itself is stored, whether `timeline.py` notices
the silent stretch, and whether `tamper.py` flags the garage's broken state chain
after recording resumes. The capture should show steps 3–10 coming from the PC's IP
and steps 1, 2, 12, 13 from the phone's IP.

**Result (Dec 7):** 7/7 scored steps correct (`--clock-offset 0 --tolerance 15`,
since the step logger fell up to 5 min behind and the sheet times were reconciled
to the recorder and the capture). Five steps produced no scored record (step 2
tap didn't register, step 5 light already on, step 7 speaker already idle, steps
9 and 10 below); step 8 was checked by hand.

- `recorder.disable` was refused with 401 (resident_b is not an admin), so
  recording never stopped. The attempt still left a `call_service` event and a
  failed-request line from 192.168.1.224 in `home-assistant.log`.
- Step 9 printed `ok` in PowerShell but never reached HA: the capture has no
  such request. Step 10 was skipped. The garage changes at 21:54 are resident_b
  on the phone (step 13).
- All six user actions are attributed to resident_b, two of them from the
  attacker. Only `pcap_match.py` separates the PC (5 requests, the last one the
  401) from the phone.
- `backup-script` in `auth` shows last-used equal to created and no IP. The
  physical remote's power-off is unattributed, which is correct.

Admin-token recorder disabling, and a change made while the recorder is off,
could not be tested here and are future work.

## Analysis commands

```powershell
$C = "case02_shared"
python hometrace\hash_evidence.py verify evidence\$C
python hometrace\timeline.py evidence\$C\home-assistant_v2.db `
    --auth evidence\$C\auth --person evidence\$C\person `
    --registry evidence\$C\core.entity_registry --config evidence\$C\configuration.yaml `
    --since "<first step - 1 min>" --until "<last step + 1 min>" --out output\$C
python hometrace\score.py output\$C\timeline.csv scenarios\${C}_ground_truth.csv `
    --clock-offset <Kali behind Windows, s> --tolerance <s> --out output\$C\score.csv
python hometrace\sessions.py --auth evidence\$C\auth --person evidence\$C\person `
    --log evidence\$C\home-assistant.log --timeline output\$C\timeline.csv --out output\$C\sessions
python hometrace\tamper.py evidence\$C\home-assistant_v2.db --out output\$C\tamper.json
# case04 only
python hometrace\pcap_match.py evidence\$C\case04_capture.pcap --port 8123 `
    --label 192.168.1.224=attacker-PC --label 192.168.1.232=resident-phone --out output\$C\pcap_calls.csv
```

| Case | Clock offset | Tolerance |
|---|---|---|
| case01 | none (3.6 s absorbed by tolerance) | 10 s |
| case02 | 3 s | 60 s |
| case03 | 3.5 s | 60 s |
| case04 | 0 s (sheet reconciled) | 15 s |
