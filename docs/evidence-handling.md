# Evidence handling

Every case follows the same chain: stop Home Assistant cleanly → copy on Kali →
hash on Kali → transfer to Windows → hash and compare on Windows → analyse only
after `verify` passes.

## What to acquire (from `/home/kali/homeassistant/config`)

| File | Why |
|---|---|
| `home-assistant_v2.db` | Recorder database: states, events, contexts |
| `home-assistant_v2.db-wal`, `-shm` (if present) | Recent writes not yet moved into the main file. They can remain even after a clean stop (case03 left a 2.3 MB WAL with its recorder run closed cleanly), so always copy them with the DB, together, while HA is stopped |
| `.storage/auth` | Maps user IDs to account names (also holds login-token data: sensitive) |
| `.storage/person` | Maps people to user accounts |
| `.storage/core.entity_registry` | Every entity that exists, so entities missing from the recorder can be detected |
| `automations.yaml` | What each automation was configured to do |
| `configuration.yaml` | Recorder settings (retention, exclusions) |
| `home-assistant.log*` | System log (failed logins, with source IP) |
| packet capture (case04 only) | `tcpdump` of port 8123 on Kali; the only source that shows which machine sent each API call. It holds tokens in clear text |

**Don't acquire** `secrets.yaml` or `.storage/auth_provider.homeassistant` (password
hashes). HomeTrace doesn't need them.

## Acquisition (Kali → Windows)

Replace `case01_normal` with the case name (`caseNN_<scenario>`).

1. **Finish the scenario** and write down the end time. Change nothing else in HA.
2. **Stop HA cleanly** and wait for `Exited (0)`:
   ```bash
   sudo docker stop -t 120 homeassistant
   sudo docker ps -a --filter name=homeassistant --format '{{.Status}}'
   ```
3. **Copy and hash on Kali**, then start HA again:
   ```bash
   C=~/evidence/case01_normal && mkdir -p $C && cd ~/homeassistant/config
   sudo cp -p home-assistant_v2.db* home-assistant.log* configuration.yaml automations.yaml $C/
   sudo cp -p .storage/auth .storage/person .storage/core.entity_registry $C/
   sudo chown kali:kali $C/*
   cd $C && ls -la && sha256sum * | tee ../case01_normal.sha256
   sudo docker start homeassistant
   ```
4. **Transfer through the shared folder** (VirtualBox machine folder `evidence` →
   the repo's `evidence\` folder on Windows):
   ```bash
   sudo mkdir -p /mnt/evidence
   sudo mount -t vboxsf -o uid=1000,gid=1000 evidence /mnt/evidence
   ls /mnt/evidence            # should show README.md and the other case folders
   mkdir -p /mnt/evidence/case01_normal
   cp --preserve=timestamps ~/evidence/case01_normal/* /mnt/evidence/case01_normal/
   cp ~/evidence/case01_normal.sha256 /mnt/evidence/case01_normal/source_hashes.txt
   ls -la /mnt/evidence/case01_normal
   sudo umount /mnt/evidence
   ```
   If `mount` says "No such file or directory", the share isn't attached to the
   running VM. In VirtualBox Manager, Settings → Shared Folders must list
   `evidence` → the repo's `evidence\` folder, and the dialog must be closed with **OK**.
   Leave the Kali copy in `~/evidence/` as the source copy.
5. **On Windows, hash and compare** in one step:
   ```powershell
   python hometrace\hash_evidence.py create evidence\case01_normal
   ```
   This writes `manifest.sha256.json` and checks every file against
   `source_hashes.txt`. It must end with `Source check: … all match`. Matching
   hashes on both sides show the copy is intact (chain of custody).
6. **Before every analysis run:**
   ```powershell
   python hometrace\hash_evidence.py verify evidence\case01_normal
   ```
   Log the result in `.local\status.md`.

## Rules

- Never open, edit or re-save an acquired file. `timeline.py` works on a temporary copy.
- Only `notes.md` may be added to a case folder after the manifest is created
  (`hash_evidence.py` skips it). Anything else shows up as `NEW FILE` in `verify`.
- Files acquired later for an older case (e.g. `.storage` files) go in the newer
  case's folder and are referenced from the older case's notes. Never change an
  existing manifest.
- `evidence\` and `output\` never go in git: the DB holds the home public IP and
  device names, `auth` holds login-token data, and a capture can hold tokens in
  clear text.
- Delete any token used in a scenario in Home Assistant right after acquisition.
  The acquired copy is not affected.

## Case notes (`evidence\caseNN_<scenario>\notes.md`)

- Case ID, scenario, date, time zone
- Scenario window (start/end, local time) and any setup done just before it
- HA version, recorder schema, accounts with user IDs
- Clock difference between Kali and Windows
- Who acquired, how (exact commands), when; transfer method
- File list with sizes, what was not acquired and why
- Manifest SHA-256 and the result of the source check
- Recorder runs in or near the window (clean / unclean, gaps)
- Results (for scored cases): correct / misattributed / unknown / missed, plus
  steps not performed, with the `--clock-offset` and `--tolerance` used
