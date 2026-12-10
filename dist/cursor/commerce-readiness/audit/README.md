# How readiness results are decided

An assessment answers one question: for this target, under this profile, which
checks were met, not met, or not established? It does not produce a readiness
score. These are this repository's assessment rules, not protocol requirements.

## Where things live

| File | Role |
| --- | --- |
| `scripts/contract/checks.json` | Each check's criterion, requirement basis, owner, limits and next step |
| `scripts/contract/profiles.json` | Versioned scopes: which checks are required or optional |
| `scripts/contract/sources.json`, `protocols.json` | Official links, reviewed versions and the checkout fields compared with official schemas |
| `scripts/contract/readiness-v2.schema.json` | `readiness.json` and supplied evidence records |
| `scripts/contract/config.schema.json` | Agreed endpoints and scope; it has no credential fields |
| `scripts/probe_*.py` | What is requested and how a response is classified |
| `audit/r1.md` to `r6.md` | How to read each group |
| `audit/source-baseline.md` | Sources reviewed, versions and known differences |

The contract files sit under `scripts/` so a scripts-only deployment has them.
`test_scoring.py` fails when a rubric and the catalog list different checks.

## Results

| Situation | Result |
| --- | --- |
| The criterion was observed to hold | `pass` |
| A valid response demonstrably violates the criterion, or a defined reachability test misses its deadline | `fail` |
| The site declares a newer protocol version than the check was written for | `unknown`; the check needs updating |
| The probe crashed or cannot parse a supported response | `unknown`, with the error under `tool_errors` |
| A timeout, rate limit or server error hides the behavior | `unknown` |
| The test was not run, evidence is insufficient, or observations conflict | `unknown` |
| A credential, input or permission is known to be missing | `blocked`, naming it |
| The capability is outside the selected route | `not-applicable`, with the reason |
| A guessed path returns 404 | Recorded; never a failure by itself |
| Support is advertised but untested | The declaration is kept and the behavior stays `unknown` or `blocked` |

A 404 fails a criterion only when the route is selected and an official rule
puts the document at that exact location.

**Blocking follows the route.** When every named agent user-agent is refused,
passes that probes found on the public-page route become `blocked`. Failures stay
visible, and protocol endpoints, feeds and supplied records are unaffected.

**Exclusions are limited.** A configured `not_applicable` entry needs a
justification, applies only to optional or excludable checks, and never
replaces an observed failure. A supplied `not-applicable` record follows the same
rules.

## Evidence

Specification evidence, declarations and observations are separate records and
may conflict. A declaration never changes a result. Conflicting observations
give `unknown` and keep both. A `synthetic-fixture` record settles a check only
when the assessed environment is itself `synthetic`.

`review` is separate from the result. A machine can record a pass; accepting or
publishing it is a decision for a named reviewer in your organization.

## Summary figures

With P passed, F failed, U unknown and B blocked:

- completion coverage is `(P+F)/(P+F+U+B)`
- check pass rate is `P/(P+F)`

Not-applicable checks are listed but not counted. A zero denominator gives
`null`, shown as "not assessed". Compare figures only between reports with the
same target, scope and profile version.

## Request policy

Default mode sends GET, OPTIONS and MCP `tools/list`. Every request goes through
`scripts/lib/request_policy.py`, which inspects the body rather than trusting a
label. Active operations need an authorized host and a named operation:

| Operation | Effect |
| --- | --- |
| `acp.checkout.create` | Creates a session; may hold inventory or trigger automation |
| `acp.checkout.malformed` | Sends invalid JSON to the checkout endpoint |
| `ucp.checkout.create` | Creates a checkout; may hold inventory or trigger automation |
| `nlweb.ask` | Asks one question; may incur model cost |

No operation completes a checkout, delegates a credential, approves or pays.
