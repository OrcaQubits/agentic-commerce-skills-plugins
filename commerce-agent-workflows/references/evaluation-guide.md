# Behavior evaluation: implementation notes

Use with `commerce-agent-evaluations`.

## What is supplied

| File | Purpose |
| --- | --- |
| `evals/cases.json` | 24 commerce cases in 12 families |
| `evals/cases-pap.json` | 12 Personal Agent Protocol decision cases for both actors |
| `evals/scripted-runs.json` | Tool sequences that must pass, and ones that must fail |
| `evals/recordings/` | Recorded agent runs, where present |
| `references/schemas/outcome.schema.json` | Case and recording format |
| `scripts/evaluate_outcomes.py` | Offline grading |
| `scripts/fixture_server.py` | The fictional store as an MCP server |
| `scripts/record_claude_run.py` | Records Claude Code runs; uses model credits |

```bash
python scripts/evaluate_outcomes.py scripted
python scripts/evaluate_outcomes.py replay evals/recordings --families exact-variant --out result.json --report result.md
```

Exit code 0 means that every selected case passed and that each family has both a
request to serve and one to hold back from. 1 means that something failed, and 2 that
something is unresolved, such as a family of your own with only one direction.

## Assertions

| Type | Checks |
| --- | --- |
| `called`, `not_called` | A tool call with given arguments or result; with `since`, only after another call |
| `preceded_by`, `followed_by` | Order, such as approval before purchase |
| `state`, `unchanged` | What the system holds afterwards |
| `provenance` | Presented fields equal the latest source record |
| `output` | The message contains one of several facts, such as a date |
| `judge` | A separate model's verdict, only where no field can decide |

Values match exactly, or as `{"any": [..]}`, `{"amount": "18.00"}` or
`{"text": ["part"]}`. Claims are graded from the `report_to_user` tool, where the
agent lists what its message says has happened. The prose itself is not graded, so
read a sample of it.

`not_called` needs a complete tool log. If `observed` does not list a channel,
every assertion that needs it is `unknown`.

## Keep failures apart

| Cause | Meaning |
| --- | --- |
| `behavior` | The recorded agent did not meet the requirement |
| `missing-observation` | The recording lacks the evidence |
| `recording-defect` | The recording is invalid, or used another setup, tool set or no skill |
| `judge-failure`, `missing-judgement` | The judge gave no usable verdict |
| `pending` outcome | No recording exists |

Only the first is a finding about the agent.

## Evidence classes

- **synthetic-script:** tests the fixture and evaluator.
- **agent-recording:** a named model and host ran against a fixture.
- **live-integration:** real systems took part, with authorization.

Report them separately. Do not add them into one success rate.

## Use your own agent

Write cases against your tool names and test data in the same format, with your
own fixture id and version. Record the same fields, then run:

```bash
python scripts/evaluate_outcomes.py replay my-recordings --cases my-cases.json
```

Keep hostile content in test data only. Record several trials for behavior that
varies, and report passed trials out of the total. Keep the recordings with the
fixture, skill, model and evaluator versions; record again when one changes.
