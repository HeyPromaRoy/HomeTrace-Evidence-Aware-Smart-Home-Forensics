# 2-minute talk, Dec 11

No slides. About 270 spoken words, roughly 1 min 55 s at a calm pace. Time it out loud. If it runs over, cut "plus a simulated lock, light, garage door and thermostat" (about 4 s).

---

I built a Home Assistant smart-home lab, and a forensic tool, HomeTrace, that reads its database after the fact. Picture a home with three residents and a smart door lock. A person can unlock it from the app, an automation on a schedule, or the device on its own. So when it unlocks at two in the morning, who did it?

I set up Home Assistant in Docker on a Kali Linux virtual machine, with real devices like my speaker and Roku TV, plus a simulated lock, light, garage door and thermostat.

I wrote HomeTrace in Python. It follows the context ID on each change back to the account or automation behind it, with a confidence level: high when the record names it, medium through a chain, low when nothing links it.

I ran four scenarios against ground truth. Normal household: eight of eight. Shared login: five of five. Missing logs: nine of nine. Intrusion: seven of seven.

In the intrusion, I played the attacker. With a resident's stolen token, I listed every device, unlocked the front door, and turned on the TV and a speaker. Then I tried to hide my tracks by switching off the recorder. That failed: the account wasn't an admin, so Home Assistant refused it and logged the refusal with my laptop's IP.

But the rest worked: every action looked like the resident's, and only my network capture told us apart. Anything during downtime, or on an excluded device, is gone.

Next, I'd add router logs, deeper anti-forensics and more scenarios. My takeaway: smart-home logs tell you which account, rarely which person, and you have to know where they go blind.
