# 2-minute talk, Dec 11 (draft)

No slides. About 270 words at a calm pace is 2 minutes. Fill in the [brackets]
once case02 and case03 are scored, then time it out loud.

---

**What it is (≈30 s)**

When something happens in a smart home, like a door unlocking at 2 a.m., the
first question an investigator asks is: who did it? A person, an automation, or
the device itself? HomeTrace answers that from Home Assistant's own database. It
labels every change as a user action, an automation, a chain reaction, or
unknown, and gives each label a confidence level. Just as important, it says
what the evidence *can't* show.

**How I built it (≈45 s)**

I ran Home Assistant in Docker on a Kali VM, with three accounts, simulated
locks and lights, and two automations. I acted out scenarios while logging the
ground truth, then stopped the system cleanly, copied the database, and hashed
every file on both machines for chain of custody. The tool is plain Python. It
follows the context IDs Home Assistant stamps on every record to link an action
to the account or automation that caused it. It also reports recorder downtime,
excluded devices, and signs that rows were edited or deleted.

**Why it matters (≈45 s)**

In the normal-household test, it attributed 8 of 8 actions correctly. But the
limits are the real result. When two people share one login, the database says
"resident A" both times. Even the session data couldn't separate them
[case02 result]. A ten-minute shutdown left a gap it caught, but whatever
happened in that gap is gone [case03 result]. And of 12 kinds of tampering, it
caught 9. Changing a value directly went undetected.

So the takeaway: smart-home logs can tell you *which account*, rarely *which
person*, and you have to know where they go blind.

---

Word count: about 280. Cut the "chain reaction" clause or the Kali detail if
the timed run goes over.
