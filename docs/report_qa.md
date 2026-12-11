# Questions the professor may ask (prep for the talk and the report)

Not submitted. Short answers, each backed by a section of [report.md](report.md).

## The idea

**What does HomeTrace do, in one sentence?**
It reads Home Assistant's recorder database and says, for every change, which account or automation caused it, how sure that is, and where the evidence has holes. (§1, §6)

**How does it know who did something?**
Every change carries a context. If the context has a user ID, that account did it (high). If it matches an automation event, that automation did it (high). If only a parent context links it to a user, it's inferred (medium). Otherwise unattributed (low). (§2.2, §6.1)

**Why "account" and not "person"?**
The user ID belongs to a login. One login on two devices (case02) or a stolen token (case04) gives the same records as the real owner. (§8.4, §8.6, §9.1)

## Method

**Why stop the container before copying?**
So the recorder finishes writing and closes the database. The baseline was killed after Docker's 10 s default and left an open run and a 4 MB WAL. From case01 on: `docker stop -t 120`. (§5, §8.2)

**Why hash twice?**
`sha256sum` on Kali proves what left the VM; `hash_evidence.py` on Windows proves the copy is identical and locks it in a manifest. `verify` before every analysis; all five passed on Dec 9. (§5)

**Do you ever change the evidence?**
No. The tool copies the DB (with WAL/SHM) to a temp folder and opens the copy read-only. Tamper tests use copies too. (§5 step 7, §8.7)

**How did you get ground truth?**
A sheet written before each run, and a logger that stamps the PC time when Enter is pressed. Case01 was scripted through the REST API, so its times are exact. (§7)

**Why 60 s tolerance in case02/03 but 10 s in case01?**
Enter was pressed 13–56 s late on some manual steps. No other change on the same entity was within a minute, so the match is unambiguous. Both numbers are reported: 3/5 and 6/9 at 10 s. (§7, §10)

**Your case04 deltas are all 0.00. Isn't that circular?**
Yes for timing, and the report says so. The logger fell up to 5 min behind, so times were reconciled to the recorder and the capture. The attribution is still a real test: the expected account comes from who acted, not from the tool. The capture is the independent check. (§10)

**Why Kali?**
It was the VM available, with tcpdump and Docker. Home Assistant runs the same in any Docker host.

## Results

**Headline numbers?**
29/29 scored steps: case01 8/8, case02 5/5, case03 9/9, case04 7/7. Tamper: 9/12 caught, 1 warned, 2 missed, clean copy clean. Outage found within 10 s. (§8.1)

**If it's 100%, what's the catch?**
The scored steps are only what the recorder *can* show. The limits are the result: no person, no device, nothing during downtime or on excluded entities, no reads. (§9.1)

**What did the attack scenario teach you?**
(1) A non-admin token can't disable the recorder (401). (2) The attempt itself left a `call_service` event and a failed-request log line with the attacker's IP. (3) Attacker and resident are identical in the DB; only the packet capture separated .224 from .232. (4) A command that printed "ok" never reached HA. (§8.6)

**Map case04 to the attack lifecycle.**
Credential access (stolen token; only its creation time in `auth`) → discovery (`GET /api/states`, no trace) → actions on objectives (unlock, TV; attributed to resident_b) → defense evasion (`recorder.disable`, refused, left traces) → detection (resident locks the door). (§3)

**Which tampering did you miss and why?**
Changing a value (72 → 75), and swapping the user on both the state and its event. Both leave the database consistent, so internal checks find nothing. Deleting the tail only gave a warning. You need a second copy kept off the host. (§8.7)

**Any false positives?**
None on the clean test copy or case00–03. One in case04: a Google speaker updated twice 12 ms apart on Dec 4, a device quirk, reported as a false positive. (§8.7)

**Why is the heartbeat only a warning?**
The clean baseline has the same silences: the host slept and the VM paused. Flagging it would raise an alarm on untouched evidence. (§6.5)

**What surprised you?**
A crash hid 3 h 18 min of lost data because HA back-fills the end time (case00). Saving automations creates changes with no user ID (case01). The new dashboard hid the helpers and caused ~11 accidental taps, all attributed correctly (case02). (§8, §9.2)

## Limits and next steps

**Biggest weakness of the study?**
Small: four scenarios, 29 steps, one person playing every role, one HA version, simulated helpers. It shows the method works here, not that it generalises. (§10)

**Would the pcap trick work on a real home?**
Only over plain HTTP. With HTTPS you'd use a reverse-proxy log of source IPs instead. (§6.6, §9.3)

**What would you do next?**
Router logs cross-checked with actions, an admin-token attacker who *can* stop the recorder, purge/log-rotation anti-forensics, and 15–20 scenarios with several people. (§11)

**What should a homeowner do?**
Log source IPs (proxy), audit long-lived tokens, don't exclude locks and doors from the recorder, keep a copy of events off the host, keep the host awake, limit admins. (§9.3)
