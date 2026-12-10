# Company path

For an organization that wants personal agents to work with it. Record the
decisions with `python scripts/commerce_records.py new pap-engagement`.

## Decide

| Decision | Think about | Owner |
| --- | --- | --- |
| Tasks | What users need; what must stay with a person or the app | Owner of each task |
| Channels | Website, APIs, the company's own agent | Platform and support owners |
| Signed-out work | What helps before any sign-in | Product owner |
| Access | What each permission allows, and what still works without it | Identity owner |
| Accepted agents | Open, reviewed or limited | Risk owner |
| Approval | Which actions need it, and whether you must see the user agree | Owner of the action |
| Handoff | When a person takes over, and with what context | Support owner |

Start with a few useful tasks and honest exclusions, not with every feature.

## Implement

Prefer the official Company kit. It carries the current schemas, steps, checklist and
validator, so this plugin does not repeat them. Ask before adding it, and pin the
revision. See `references/pap/kit-and-validation.md`.

Build on the identity, API and commerce systems that exist. Enforce permissions on
every channel, keep approved actions to one execution in the system that performs
them, and never report an unknown outcome as a failure.

## Prove

Exercise the eight cases in `python scripts/commerce_records.py new pap-validation`.
