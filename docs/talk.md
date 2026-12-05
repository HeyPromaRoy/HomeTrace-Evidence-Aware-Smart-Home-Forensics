# 2-minute talk, Dec 11

No slides. About 280 words at a calm pace is 2 minutes. Numbers are final
(all four cases scored Dec 4). Time it out loud.

---

**What it is (≈30 s)**

When something happens in a smart home, like a door unlocking at 2 a.m., the
first question an investigator asks is: who did it? A person, an automation, or
the device itself? HomeTrace answers that from Home Assistant's own database. It
labels every change as a user action, an automation, or unknown, and gives each
label a confidence level. Just as important, it says what the evidence *can't*
show.

**How I built it (≈40 s)**

I ran Home Assistant in Docker on a Kali VM, with three accounts, simulated
locks and lights, and two automations. I acted out scenarios while logging the
ground truth, then stopped the system cleanly, copied the database, and hashed
every file on both machines for chain of custody. The tool is plain Python. It
follows the context IDs Home Assistant stamps on every record to link each
change to the account or automation behind it.

**Why it matters (≈50 s)**

In the normal-household test, it got 8 of 8 right. But the limits are the real
result. When I used one login from both my laptop and my phone, every action
came back as "resident A". The session data showed two devices, but not which
one did what. It also caught something I didn't plan: an accidental tap on that
shared account switched off a lighting automation, and the log kept who did it.

In the outage test it scored 9 of 9. It found a ten-minute shutdown to within
ten seconds, but whatever happened inside is gone. And three garage-door actions
by two people left no record at all, because that device was excluded from
logging. Of 12 kinds of tampering, it caught 9.

So the takeaway: smart-home logs can tell you *which account*, rarely *which
person*, and you have to know where they go blind.

---

Word count: 291 spoken words, about 2:05 at a calm pace. If the timed run goes
over, cut "and two automations" and "The tool is plain Python." (−8 words).

## Numbers behind each line (for questions)

| Line | Number | Source |
|---|---|---|
| 8 of 8 | case01_normal: 8/8 correct, all high confidence, 10 s tolerance | `output/case01_normal/score.csv` |
| one login, two devices | case02_shared: 5/5 performed steps correct (60 s tolerance; 3 planned steps not performed). Every resident_a change, planned or accidental, attributed to resident_a | `evidence/case02_shared/notes.md` |
| session data | Two resident_a sessions, last used from .224 (PC) and .232 (phone). The recorder names the account, never the session | `output/case02_shared/sessions` |
| accidental tap | resident_a turned Arrival Light off at 01:00–01:01 (off/on/off), plus media player and garage clicks: about 11 unplanned actions, all attributed to resident_a | case02 notes |
| 9 of 9 | case03_gaps: 9/9 correct (60 s tolerance; 6/9 at 10 s because Enter was pressed late on two steps) | `output/case03_gaps/score.csv` |
| ten-minute shutdown | Gap 13:41:50–13:52:30 (10.7 min); ends within 10 s and 5 s of the logged stop and start | case03 notes |
| three garage-door actions | Steps 3, 4, 8 (resident_a, resident_b, resident_a): no rows. HomeTrace reports the entity as excluded and its last record | case03 notes |
| 9 of 12 | Tamper test on case01 copies: 9 caught, 1 warned (tail deletion), 2 missed (user swapped on state and event together; a value changed 72 → 75). Clean copy: no flags | `tests/tamper_test.py` |

If asked why the tolerance is 60 s in case02/03: the step logger stamps the
moment Enter is pressed. In a few steps it was pressed late (13–56 s after the
click); no other change on the same entity happened within a minute, so the
match is unambiguous. Both numbers go in the report.
