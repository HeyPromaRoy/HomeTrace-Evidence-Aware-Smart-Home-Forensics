# 2-minute talk, Dec 11

No slides. 299 spoken words, about 2 minutes at a calm pace. All numbers are final (four cases scored by Dec 4). Time it out loud. Timing cuts, sources and likely questions are in [talk2_notes.md](talk2_notes.md).

---

**1. Purpose (≈17 s)**

A door unlocks at two in the morning. Who did it: a person, an automation, or the device itself? The purpose of HomeTrace is to answer that from Home Assistant's own database, and to be honest about what that database can't show.

**2. The lab and tools (≈26 s)**

My lab is a Kali Linux virtual machine in VirtualBox, running Home Assistant in Docker, controlled from the Kali terminal. It sees real devices from my house, Google speakers, a Roku TV, my phone, plus a simulated door lock, light, garage door and thermostat. For evidence, I stop the container cleanly, copy the SQLite database, and hash every file with SHA-256 on both machines.

**3. How it works, with confidence levels (≈19 s)**

The tool is plain Python. It follows the context ID on every change back to the account or automation behind it, and gives each answer a confidence level: high when the record names it directly, medium when it's traced through a chain, low when nothing links it.

**4. What I intended and achieved (≈22 s)**

What I set out to do, I did: three scenarios with ground truth, plus a real-device baseline. Normal household: eight of eight correct, all high confidence. Missing logs: nine of nine, including a ten-minute shutdown found within ten seconds. I also added session analysis and tamper checks, which caught nine of twelve kinds of tampering.

**5. What I couldn't do (≈19 s)**

What I couldn't do: when one login is used on two devices, nothing tells me which device or person acted. Actions during downtime, or on a device excluded from logging, are simply gone. And editing a value directly, or swapping the user on both records, went undetected.

**6. What's next (≈10 s)**

Over the break and into my spring capstone, I'll add router logs to cross-check each action, study deeper anti-forensics, and test fifteen to twenty scenarios.

**7. Takeaway (≈8 s)**

So: smart-home logs tell you which account, rarely which person, and you have to know where they go blind.
