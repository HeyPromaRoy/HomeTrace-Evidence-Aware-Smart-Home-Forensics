# 2-minute talk, Dec 11

No slides. About 270 spoken words, roughly 1 min 55 s at a calm pace. Time it out loud. If it runs over, cut "plus a simulated lock, light, garage door and thermostat" (about 4 s).

---

I built a smart-home lab with a forensic tool which reads its hometrace database. lets Picture a home with three residents and a smart door lock. A person can unlock it from the app, an automation on a schedule, or the device on its own. Sso if the door unlocks at two in the morning, who did it?

I set up Home Assistant in Docker on a Kali Linux virtual machine, with real devices like my speaker google home, and Roku TV, phone and a simulated lock, light, garage door and thermostat.

so, its written in Python. It follows the context ID on each change back to the account or automation behind it, with a confidence level: high when the record names it, medium through a chain, low when nothing links it.

I ran four scenarios and compared HomeTrace's answers with my own record of each step. So, after logging every action I took with a timestamp, and checked HomeTrace against that log.Eight cases for Normal household. five cases for Shared login. 9 cases for Missing logs and 7 cases for Intrusion.

In the intrusion, I played the attacker. I stole a resident's token and pretented one real resident, I listed every device, unlocked the front door, and turned on the TV and a speaker. Then I tried to hide my tracks by switching off the recorder. That failed: the account wasn't an admin, so Home Assistant refused it and logged the refusal with my laptop's IP.

But the rest worked: every action looked like the resident's, and only my network capture told us apart. Anything during downtime, or on an excluded device, is gone.

durinh the break i have a plan to setup an external router logs, deeper anti-forensics and more scenarios. My takeaway: smart-home logs tell you which account, rarely which person, and you have to know where they go blind.
