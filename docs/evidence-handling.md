# Evidence handling

> **Note (Nov 26, 2026):** the testbed now runs on the existing **Kali Linux VM** (Docker and Podman installed there); the Ubuntu VM was deleted. The Ubuntu-specific steps below are kept for reference until this guide is rewritten for Kali.

## What to acquire (from Home Assistant `/config`)

| File | Why |
|---|---|
| `home-assistant_v2.db` | Recorder database: states, events, contexts |
| `home-assistant_v2.db-wal`, `-shm` (if present) | Uncommitted writes — copying the DB alone can lose recent records |
| `.storage/auth` | Maps user IDs to account names |
| `.storage/person` | Maps people to user accounts |
| `.storage/core.entity_registry` | Every entity that exists, so entities excluded from the recorder can be detected |
| `home-assistant.log` | System log (optional) |
| `automations.yaml` | What each automation is configured to do |

## Acquisition steps (Ubuntu VM → Windows)
1. Finish the scenario and write down the end time.
2. Stop Home Assistant so the database is not being written:
   ```bash
   cd ~/homeassistant && docker compose stop
   ```
3. Copy into a case folder on Ubuntu and **hash at the source**:
   ```bash
   C=~/cases/case01_normal && mkdir -p $C
   cp -p config/home-assistant_v2.db* $C/
   cp -p config/.storage/auth config/.storage/person config/.storage/core.entity_registry $C/
   cp -p config/home-assistant.log config/automations.yaml $C/ 2>/dev/null
   (cd $C && sha256sum * > source_hashes.txt && cat source_hashes.txt)
   ```
4. Transfer to Windows through the shared folder:
   ```bash
   cp -rp $C /media/sf_evidence/
   ```
5. Restart Home Assistant: `docker compose start`
6. On Windows, hash again and compare against `source_hashes.txt`:
   ```powershell
   python hometrace\hash_evidence.py create evidence\case01_normal
   ```
   Matching hashes on both sides show the copy is intact (chain of custody).
7. Never open the original DB for writing. HomeTrace works on a temporary copy.
8. Before each analysis run: `python hometrace\hash_evidence.py verify evidence\case01_normal`

## Case notes (keep in `evidence\caseNN\notes.md`)
- Case ID, scenario, date
- Start/end time of the scenario (local + timezone)
- Who acquired, how, when
- Hash manifest filename
