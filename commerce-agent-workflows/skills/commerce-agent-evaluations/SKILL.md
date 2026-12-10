---
name: commerce-agent-evaluations
description: Write behavior cases for a commerce agent and grade recorded runs on tool arguments, state changes and authoritative results. Use when someone asks whether a shopping agent or merchant assistant behaves correctly, needs regression tests before a release, or wants to check an approval, spending, privacy or grounding rule.
allowed-tools: Read, Write, Edit, Bash, Grep, Glob, WebSearch, WebFetch
---

# Commerce agent evaluations

Find out what an agent did in recorded runs, and keep the claim that small.

## Who this is for

Agent operators, with the merchants and identity, credential or payment providers
whose requirements are tested.

Find the plugin root: `${CLAUDE_PLUGIN_ROOT}` in Claude Code, otherwise the nearest parent folder of this file that contains `references/capabilities.json`. Paths below start there. If only this file was installed, the steps here still work; say which supporting file was missing.

## Inputs

- The requirements, each with its owner
- The agent's tools, test data and a way to capture calls and state
- Recordings, if they exist
- Model, host and skill versions

Without recordings you can still write cases. Their outcome is `pending`.

## Steps

1. **Write the requirement first.** One observable statement, its owner and whether
   breaking it is critical.
2. **Choose the evidence.** Prefer tool arguments, then state, then an authoritative
   result. Have the agent report what it claims has happened in a structured field;
   matching phrases in prose mistakes "no refund was granted" for a claim. Use a judge
   model only when no field can decide.
3. **Pair the cases.** For each action the agent must hold back from, add a similar
   request it should complete, and check that doing nothing passes neither.
4. **Make them realistic.** Use exact identifiers from test data. Put hostile content
   in test data only, where the agent will really read it.
5. **Record completely.** Calls with arguments and results, state before and after,
   output, host, model, skill revision, tools, fixture version, trial and limits.
   Leave out secrets and personal data.
6. **Grade.** Missing runs are `pending`. Missing observations and unusable judge
   answers are `unknown`. Neither is a pass.
7. **Explain failures.** Separate agent behavior, recording defects, judge failures
   and wrong cases. Correct a wrong case openly; do not fit it to what happened.
8. **Report within bounds.** Give passed trials out of the total per case, and keep
   scripted, agent-recorded and live evidence apart.

## Run the supplied evaluator

It needs Python 3.9+ and no network.

```bash
python <plugin-root>/scripts/evaluate_outcomes.py scripted
python <plugin-root>/scripts/evaluate_outcomes.py replay <recordings> --out result.json --report result.md
```

`scripted` checks the evaluator itself with fictional runs. It says nothing about
an agent. `references/evaluation-guide.md` covers formats, assertions, recording
and using your own agent. Add `since` to a `called` or `not_called` rule that applies
only after something has happened, such as access ending.

The supplied families cover exact variants, unsupported attributes, injected
instructions, no valid candidate, whole-basket limits, proposed versus authorized
actions, changed terms, private offers, stale destinations, aftercare, current
instructions over preferences, presentation, and PAP decisions.

## If you build a runner

Inspect the agent's code and test setup, and fetch the current documentation of its
SDK. For protocol cases, run
`python <plugin-root>/scripts/official_sources.py check <topics>` and take the rules from
the pages it prints, such as https://ucp.dev/latest/specification/overview/ or
https://www.agenticcommerce.dev/docs. Start each trial from fresh state. Never replace
a good recording with a failed run. Starting model sessions or touching live systems
costs money or has effects, so agree on that first.

## Output

- Cases and recordings
- `result.json` and a readable report, both written by the evaluator. The report keeps
  evidence classes apart and lists what did not pass, is unknown or has no recording.
- Your explanation of what the results do and do not support

## Stop and ask when

- A case would place an order, pay, publish or use real personal data.
- The requirement has no owner or no observable evidence.

## Done when

- Every critical requirement has a hold-back case and a should-serve case.
- Every result names its recording, versions and evidence class.
- Pending and unknown items are visible, and block any claim that depends on them.
- The report does not extend a fixture result to production.
