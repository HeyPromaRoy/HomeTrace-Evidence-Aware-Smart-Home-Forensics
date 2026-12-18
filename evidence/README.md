# Evidence

One folder per case, named `caseNN_<scenario>`:

| Folder | What it is |
|---|---|
| `case00_baseline` | Real-device baseline captured Nov 25–26, 2026 (not a scored scenario) |
| `case01_normal` | Scenario 1, normal household |
| `case02_shared` | Scenario 2, shared account |
| `case03_gaps` | Scenario 3, incomplete logs |
| `case04_intrusion` | Scenario 4, intrusion with a stolen token (includes a packet capture) |

Inside each case folder:
- the acquired files (case04 also has `case04_capture.pcap`)
- `source_hashes.txt` (sha256sum output from the VM at acquisition)
- `manifest.sha256.json` (from `hash_evidence.py create` on Windows)
- `notes.md` (case notes, see docs\evidence-handling.md)

Hash immediately after copying:

    python hometrace\hash_evidence.py create evidence\case01_normal

Nothing in this folder except this README goes into git.
