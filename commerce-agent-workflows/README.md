# Commerce Agent Workflows

Decide, build and check how commerce agents behave: whom they represent, which
facts they may state, what they may do, what users see and how you know.

The plugin covers buyer agents, merchant assistants and, through Personal Agent
Protocol (PAP, also called Poppy), companies and personal agents. The protocol
and platform plugins in this repository remain the implementation specialists.

## Choose a skill

| You need to | Skill | You get |
| --- | --- | --- |
| Set an agent's boundaries, owners and sequence | `commerce-agent-design` | Checked agent design and brief |
| Establish product facts, gaps and corrections | `commerce-catalog-grounding` | Evidence ledger |
| Carry a buyer's mission through handoff and aftercare | `commerce-buyer-journeys` | Mission and authority record |
| Change catalog, offers or shopping destinations safely | `commerce-change-approval` | Change or syndication record |
| Keep prices, conditions and approvals intact on screen | `commerce-trusted-presentation` | Checked presentation record |
| Test what an agent did | `commerce-agent-evaluations` | Cases, graded recordings, report |
| Engage through Personal Agent Protocol | `pap-personal-agent-protocol` | Engagement design, validation report |

The `commerce-workflows-expert` agent chooses between them. Business owners can
stop at a brief or record. Engineers can continue into code with a specialist
skill, which fetches current documentation first.

## Install

```shell
claude plugin marketplace add OrcaQubits/agentic-commerce-skills-plugins
claude plugin install commerce-agent-workflows@agentic-commerce
```

From a checkout: `claude --plugin-dir ./commerce-agent-workflows`. Bundles for
other hosts are in `dist/<platform>/commerce-agent-workflows`. Install the whole
bundle, because a skills-only copy loses the references, templates and evaluator.

```text
/commerce-agent-workflows:commerce-agent-design Plan an assistant for our outdoor store that answers product questions and starts returns.
/commerce-agent-workflows:commerce-change-approval A shopping platform still shows our old price. Help me correct it and confirm the result.
/commerce-agent-workflows:pap-personal-agent-protocol We are a retailer. Which tasks should we offer to personal agents first?
```

## Stay current

The skills hold concepts that change slowly. They link to the official documentation for
everything else, and a script shows the current links and what has changed:

```shell
python scripts/official_sources.py list pap ucp
python scripts/official_sources.py check
```

`references/sources.json` lists the sources and the versions last reviewed. Those
versions describe the bundled checks and fixtures; they are not recommendations.

## Check records instead of reading them

```shell
python scripts/commerce_records.py types
python scripts/commerce_records.py new mission-record > mission.json
python scripts/commerce_records.py check mission.json
python scripts/commerce_records.py render mission.json > mission.md
```

The check computes what can be computed: whole-basket totals and limits, approvals
against exact changes and revisions, excluded items at a destination, corrections
against the fact that supports them, displayed values against their source, and approval
paths in a design. What it cannot compute, such as the wording beside a price, is listed
as an open point. A clean check means the record is consistent, not that its facts are
true.

## Evaluate behavior

Python 3.9+, no dependencies, no network:

```shell
python scripts/evaluate_outcomes.py scripted
python scripts/evaluate_outcomes.py replay evals/recordings --out result.json --report result.md
python scripts/test_conformance.py
```

There are 36 cases in 16 families. Each family pairs a request the agent should
complete with one where it should hold back. Cases are graded on tool arguments,
state and results from a fictional store.

- `scripted` tests the fixtures and the evaluator, not an agent.
- `replay` grades recordings. The bundled ones ship with the source and Claude Code
  plugin, not with the converted bundles. Missing runs are pending, and incomplete evidence is
  unknown; neither passes. A family with only one direction is also unknown.
- `scripts/record_claude_run.py` records Claude Code sessions against the fictional
  store. It uses model credits.

See [evaluation-guide.md](references/evaluation-guide.md) to test your own agent.

## Personal Agent Protocol

Start from the [current specification](https://personalagentprotocol.org/docs/spec). The
official [Company kit](https://personalagentprotocol.org/kit/company) is optional, and
`scripts/import_pap_report.py` reads its report without widening its coverage.

This is an independent implementation aid. It is not endorsed by the protocol's
authors or partners, and it includes no connector to a company's agent.

## Structure

| Path | Contents |
| --- | --- |
| `skills/`, `agents/`, `hooks/` | Seven skills, the expert and an advisory secret check |
| `references/` | Material loaded when needed, schemas and [capabilities.json](references/capabilities.json) |
| `templates/` | A fictional example of each record |
| `evals/` | Cases, fixtures, scripts and recordings |
| `scripts/` | Source check, records tool, evaluator, fixture server, recorder, PAP import and tests |

`references/capabilities.json` describes each skill's purpose, actors, inputs,
outputs and limits under stable ids. It is metadata, not permission.

## Limits

- No agent runtime, production payment, hosted service or live store connector.
- Approval, spending and privacy rules need enforcement in your application. A
  skill's instructions are not a security control.
- Fixture and recording results do not extend to other models, prompts, hosts or
  production systems.
- The PAP fixtures cover decisions, not signatures, tokens or transport.

## Sources and license

MIT, with adapted material under Apache-2.0. Sources and versions are in
[sources.json](references/sources.json), and file-level credits in
[provenance.md](references/provenance.md) and [NOTICE.md](NOTICE.md).
