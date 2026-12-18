# Home Assistant testbed (Kali VM, Docker)

Setup: Windows 11 host → Oracle VirtualBox → **Kali Linux VM** → Home Assistant
**Container** (official Docker image). This page describes the testbed as it ran
for all five cases and how to rebuild it if needed.

| | |
|---|---|
| VM | `kali-linux-2026.2-virtualbox-amd64`, 8 GB RAM, 8 CPUs |
| Network | Bridged adapter (Wi-Fi), so HA can see the Roku, Cast speakers and phone. IP by DHCP, currently `192.168.1.231` |
| Linux user | `kali` |
| HA container | `homeassistant`, image `ghcr.io/home-assistant/home-assistant:stable` = **2026.11.3** |
| Config folder | `/home/kali/homeassistant/config` (mounted as `/config`) |
| Shared folder | VirtualBox machine folder `evidence` → the repo's `evidence\` folder on Windows |
| Time zone | America/New_York |
| Recorder | `purge_keep_days: 60` in `configuration.yaml` (default is 10), so older cases stay in the DB |

**Do not update the VM** (`apt upgrade`, a new Kali release, etc.). An update broke the
previous VM. Also don't pull a new HA image mid-project: every case should be
recorded by the same HA version.

## 1. Everyday use

All commands run on Kali. The container was created with `docker run`, not compose,
so use plain `docker` commands.

```bash
sudo docker start homeassistant            # start HA
sudo docker ps --filter name=homeassistant  # is it running?
sudo docker stop -t 120 homeassistant      # stop HA cleanly (always use -t 120)
```

`docker stop` without `-t` kills HA after 10 seconds. The recorder then can't close
the database. That is what left case00's last recorder run open.

**Before the VM shuts down or the PC sleeps, stop HA first.** A VM crash and a PC
sleep each caused an unclean shutdown in case00. Set Windows sleep to **Never**
while HA runs (Settings → System → Power → Screen and sleep).

Open HA from Windows at **http://192.168.1.231:8123**. If that stops working, the IP
has changed. Check it with `ip -4 addr show eth0`.

## 2. Before every scenario

1. Start the VM, then `sudo docker start homeassistant`.
2. Compare clocks: compare the `Date` header of a response from HA (or `date` on
   Kali) with the Windows clock. Write the difference in the case notes. Kali ran
   2–4.5 s behind Windows in every case; `score.py --clock-offset` corrects for it.
3. Windows sleep set to **Never**.
4. Check that the helpers and automations are in the expected starting state
   (see `scenarios\README.md`).

## 3. Rebuilding the container (only if it is lost)

The original `docker run` options were not all recorded. This is the equivalent
command, pinned to the version used so far:

```bash
mkdir -p ~/homeassistant/config
sudo docker run -d --name homeassistant --privileged --restart=unless-stopped \
  -e TZ=America/New_York \
  -v /home/kali/homeassistant/config:/config \
  -v /run/dbus:/run/dbus:ro \
  --network=host \
  ghcr.io/home-assistant/home-assistant:2026.11.3
```

The existing config folder holds the accounts, helpers, automations and the
recorder database, so reusing it keeps the testbed as it is. Write any rebuild in
`.local\status.md` and in the next case's notes.

Check the version: `sudo cat ~/homeassistant/config/.HA_VERSION`

## 4. Accounts

| Account | Role | Notes |
|---|---|---|
| `analyst` | Owner, administrator | Investigator account. User ID `e0db5e0c…` |
| `resident_a` | Normal user, local access only | Household member A |
| `resident_b` | Normal user, local access only | Household member B |

Created under Settings → People → **Add person** → "Allow person to login".
Residents are **not** administrators. Keep their passwords private and out of the
project folder.

## 5. Simulated devices (helpers)

Settings → Devices & services → **Helpers** → Create helper:

| Name | Type | Entity ID | Settings |
|---|---|---|---|
| Front door lock | Toggle | `input_boolean.front_door_lock` | on = locked |
| Living Room Light | Toggle | `input_boolean.living_room_light` | |
| Garage Door | Toggle | `input_boolean.garage_door` | used in Scenarios 2, 3 and 4 |
| Thermostat Setpoint | Number | `input_number.thermostat_setpoint` | 60–80, step 1, input field, unit °F, **no device class** |

These are simulated, not linked to real devices or Google. Leave the device class
empty on the thermostat: the temperature class can convert units, and then the
stored value no longer matches the ground truth.

Give each helper an **area**. The Home Assistant 2026.11 home dashboard shows
non-admin users their devices by area only, so helpers without one are hidden
from resident_a and resident_b (except through search). That is why three
Scenario 2 steps could not be done.

## 6. Automations

Create each one with Settings → Automations & scenes → Create automation, then
**⋮ (top right of the page) → Edit in YAML**. Replace everything with the text
below and save. Use the page's ⋮, not the ⋮ on an action row.

**Arrival Light** (fires when the door is unlocked):

```yaml
alias: Arrival Light
description: ""
triggers:
  - trigger: state
    entity_id: input_boolean.front_door_lock
    from: "on"
    to: "off"
conditions: []
actions:
  - action: input_boolean.turn_on
    target:
      entity_id: input_boolean.living_room_light
mode: single
```

**Night Lock** (time trigger; set `at:` to a time inside the scenario, then enable it):

```yaml
alias: Night Lock
description: ""
triggers:
  - trigger: time
    at: "23:59:00"
conditions: []
actions:
  - action: input_boolean.turn_on
    target:
      entity_id: input_boolean.front_door_lock
mode: single
```

Keep Night Lock **disabled** outside a scenario, otherwise it locks the door every day.

Saving an automation reloads all automations. In the recorder, each automation
entity briefly goes to `unavailable` with **no user ID**, so do config edits before
the scenario window starts and note them as setup.

## 7. Real devices

Added for the baseline (case00). They add real-world noise to the timeline. Use
`--exclude-entity` / `--exclude-domain` in `timeline.py` to hide them when scoring.

- **Roku TV + soundbar** (Roku integration, local): media player and remote
  entities. On the TV, Settings → System → Advanced system settings → Control by
  mobile apps → Network access → **Default**.
- **Google Cast speakers** (Google Cast integration, local): media player entities.
  Voice commands to Google Assistant don't pass through HA, so media changes caused
  by voice show as unattributed.
- **OnePlus phone** (HA Companion app): battery, Wi-Fi and interaction sensors,
  device tracker. Don't use the phone app during a scenario unless the ground truth
  covers it, because its actions carry the phone's login account.
- **Verizon router**: speed sensors update every few minutes (two thirds of
  case00's rows) and `sensor.verizon_router_external_ip` holds the home public IP.
  That is one more reason the evidence stays out of git.
- **Ring camera** (optional, not added): only with the account owner's agreement,
  through a Shared User login, event records only, no video or snapshots.

## 8. Driving a scenario from the PC (optional)

case01 was run by a script through the HA REST API from Windows, with one
long-lived access token per account (Profile → Security → Long-lived access
tokens). Each request carries that account's user ID, exactly like a dashboard
click, and the script records exact times and contexts. The case04 attacker used
the same API with a stolen token. Home Assistant never updates a long-lived
token's last-used time or IP, so its use can't be dated from `.storage/auth`. If
you do this:

- keep the tokens in `.local\` (never in git), one per account, and never paste them
  into chats or screenshots
- write "REST API" in the method column of the ground truth
- delete the tokens in HA and the token file after the run
