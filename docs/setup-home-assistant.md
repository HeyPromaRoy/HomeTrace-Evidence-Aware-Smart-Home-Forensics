# Installing Home Assistant (Docker) on the Ubuntu VM

> **Note (Nov 26, 2026):** the testbed now runs on the existing **Kali Linux VM** (Docker and Podman installed there); the Ubuntu VM was deleted. The Ubuntu-specific steps below are kept for reference until this guide is rewritten for Kali.

Setup: Windows host → Oracle VirtualBox → existing **Ubuntu VM** → Home Assistant
**Container** (official Docker image). Allow about 1 hour.
The Kali VM is not used for the testbed (only as a second browser in Scenario 2).

## 1. Prepare the Ubuntu VM (VirtualBox, VM powered off)
1. **Snapshot first:** select the Ubuntu VM → Snapshots → Take → name it `before-hometrace`.
2. Settings → System: at least **2 GB RAM** (4 GB better), **2 CPUs**.
3. Settings → Network → Adapter 1 → Attached to **Bridged Adapter** → Name: your
   Wi-Fi or Ethernet adapter. Required so Home Assistant can find the Roku and Google Home.
4. Do **not** install VirtualBox Guest Additions: on this VM (Ubuntu 24.04.5, kernel 7.0)
   the desktop stopped loading around the install attempt (cause not confirmed). SSH is used instead.
5. Start the VM. In a terminal, check space and network, and enable SSH:
   ```bash
   df -h ~          # need 10 GB+ free
   ip -4 addr       # note the 192.168.x.x address (same network as your phone/TV)
   sudo apt install -y openssh-server
   ```
   From then on, work from **Windows PowerShell**: `ssh promaroy@<ubuntu-ip>`
   (copy-paste works there, and evidence is copied back with `scp`).

## 2. Install Docker
```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER     # then log out and back in
docker --version && docker compose version
```
If `docker-compose-v2` is not found on your Ubuntu version, use Docker's official
installer instead: `curl -fsSL https://get.docker.com | sudo sh`.

## 3. Start Home Assistant
```bash
mkdir -p ~/homeassistant/config
cd ~/homeassistant
nano docker-compose.yml
```
Paste:
```yaml
services:
  homeassistant:
    container_name: homeassistant
    image: "ghcr.io/home-assistant/home-assistant:stable"
    volumes:
      - ./config:/config
      - /etc/localtime:/etc/localtime:ro
      - /run/dbus:/run/dbus:ro
    restart: unless-stopped
    privileged: true
    network_mode: host
    environment:
      TZ: America/New_York
```
Then:
```bash
docker compose up -d
docker compose logs -f      # wait until it settles, then Ctrl+C
docker exec homeassistant python -c "import homeassistant.const as c; print(c.__version__)"
```
Write the Home Assistant version in your case notes.

## 4. First login
- From Windows, open `http://<ubuntu-ip>:8123`
- Create the owner account **analyst** (investigator/admin)
- Set the time zone to America/New_York and the Home location when asked

The evidence files live on Ubuntu in `~/homeassistant/config/`
(`home-assistant_v2.db`, `.storage/auth`, `.storage/person`, `.storage/core.entity_registry`).

## 5. Testbed configuration
1. **Users** (Settings → People → Users → Add): create `resident_a` and `resident_b`.
   For Scenario 2 you will also share one login between two "people".
2. **Simulated devices**: Settings → Devices → Helpers → create
   - Toggle `Front Door Lock` (input_boolean)
   - Toggle `Living Room Light`
   - Toggle `Garage Door`
   - Number `Thermostat Setpoint`
   (Or add the **Demo** integration for ready-made lights/locks/sensors.)
3. **Automations** (Settings → Automations):
   - `Night lock`: at a set time → turn on Front Door Lock
   - `Arrival light`: when Front Door Lock turns off → turn on Living Room Light

## 5b. Real devices

Add them in this order, the most useful first. The VM must use **Bridged** networking
so Home Assistant can see devices on your home network.

### Roku TV (official Roku integration, local, no account needed)
1. On the TV: Settings → System → Advanced system settings → **Control by mobile apps**
   → Network access → **Default** (not Disabled).
2. In Home Assistant it is usually discovered automatically: Settings → Devices & services
   → **Roku** → Configure. Otherwise Add integration → Roku → enter the TV's IP
   (TV: Settings → Network → About).
3. You get a `media_player` entity (power, current app, input) and a `remote` entity.
4. Record the TV's model and software version in your case notes.

### Android phone (Home Assistant Companion app)
1. Install **Home Assistant** from the Play Store, log in as `resident_b`.
2. In the app: Settings → Companion app → Manage sensors → enable *Battery level*,
   *Wi-Fi connection*, *Interactive* (screen on/off) and *Location / zone* (optional).
3. Settings → Areas & zones → make sure the **Home** zone is right, so arriving and
   leaving show up as `device_tracker` changes.
4. The phone also lets `resident_b` control devices, which gives you real
   app-originated actions with a user ID.

### Google Home speaker (Google Cast integration, local)
1. Usually discovered automatically: Settings → Devices & services → **Google Cast** → Configure.
2. You get a `media_player` entity: playing/idle, volume, what is casting.
3. Note: voice commands to Google Assistant do **not** pass through Home Assistant
   unless you link Home Assistant Cloud. Phase 1 only uses what Cast reports. Media
   changes caused by voice therefore show as unattributed, which is a valid finding.

### Ring camera (optional: needs your husband's agreement)
The Ring account is in your husband's name, and the camera is in a shared living room.
- Ask him to add you as a **Shared User** in the Ring app (Settings → Shared Users)
  instead of using his password. Then log in to the Ring integration with your own
  shared-user login. Check that the integration accepts a shared-user login; if not,
  skip Ring.
- Use only **event records** (motion, last activity, battery). Do not save video or
  snapshots into the evidence folders.
- Stage motion events yourself at times written in the ground-truth log, and make
  sure no one else is in view when you do.
- Ring data arrives through Ring's cloud by polling, so Home Assistant timestamps can
  lag the real event. Compare them with the event history in the Ring app.

## 6. Note the timezone
Settings → System → General → Time zone. The database stores UTC; record the
local zone in your case notes.
