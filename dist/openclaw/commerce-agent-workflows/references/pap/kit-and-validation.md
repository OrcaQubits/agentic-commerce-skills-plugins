# Official kit and validation

The kit is at https://personalagentprotocol.org/kit/company. Its own instructions say
how to run it and **what its validator covers at that revision**. Read them each time;
coverage grows.

At the last review, automation covered a read-only survey, the foundation and
signed-out interfaces. Sign-in, handoff to a person, direct conversations, extensions
and personal agents needed other evidence. A local file check covered structure only.

## Before a live check

It starts real sessions and sends messages. It needs a target the user may test,
preferably staging; a controlled test identity whose private key stays out of model
context and source control; and agreement on the command and time. Looking at a site
is not a reason to run it.

## Import the result

Keep the raw report, then:

```bash
python scripts/import_pap_report.py <kit results file> --kit-revision <commit> \
  --command "<exact command>" --environment staging --out pap-evidence.json
```

The script keeps the kit's own statuses and requirement strength. It never turns a
skip, a partial run or an unknown report version into a pass, and it makes no record
for areas the kit did not test. If it reports "unclassified", the kit has changed:
read its notes and use the raw report.

The output works as `--evidence` for the `pap-company` readiness profile. Record
manual and integration cases with `python scripts/commerce_records.py new pap-validation`.
