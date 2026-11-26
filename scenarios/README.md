# Scenarios

Record every action you perform in `ground_truth_template.csv` (copy it per case)
**at the time you do it**. This is what the timeline is scored against.

## Scenario 1 — Normal household (case01_normal)
- `resident_a` unlocks the door from the dashboard → *Arrival light* turns on the light
- `resident_b` changes the thermostat setpoint
- *Night lock* automation locks the door
- One action from the VM console / developer tools as `analyst`

**Expect:** every action attributed to the correct account or automation.

## Scenario 2 — Shared account (case02_shared)
- Two different people (you, then a friend/second browser) both log in as `resident_a`
- Each performs actions (e.g. one unlocks the garage, the other turns off the light)

**Expect:** both actions show account `resident_a`; the records cannot say which
person did which. This is the key limitation finding.

## Scenario 3 — Incomplete logs (case03_gaps)
Pick one or both:
- **Recorder downtime:** stop HA Core for ~10 minutes, then start it again. Note
  the stop/start times. This leaves a gap between recorder runs, and on restart
  entities are restored with no user context.
- **Excluded entity:** add to `configuration.yaml`:
  ```yaml
  recorder:
    exclude:
      entities:
        - input_boolean.garage_door
  ```
  restart, then toggle the garage door several times.

**Expect:** HomeTrace reports a recorder gap and/or an entity with no records,
and labels restored states as unattributed.
