---
name: commerce-agent-design
description: Design or review a commerce agent before building it - who it represents, which tasks it handles, which systems hold the truth, what needs approval, and who owns each integration. Use for shopping agents, merchant assistants and agent platforms when someone needs an architecture brief, a responsibility split, or an implementation sequence.
allowed-tools: Read, Write, Edit, Bash, Grep, Glob, WebSearch, WebFetch
---

# Commerce agent design

Produce a brief that a business owner can approve and an engineer can build
from. Do not repeat the procedures of the other skills; route to them.

## Who this is for

The operator of a buyer agent or merchant assistant, with its platform, identity
and payment providers. It works with or without access to code.

Find the plugin root: `${CLAUDE_PLUGIN_ROOT}` in Claude Code, otherwise the nearest parent folder of this file that contains `references/capabilities.json`. Paths below start there. If only this file was installed, the steps here still work; say which supporting file was missing.

## Compute it, then judge it

Whether every action has an approver, a control and a failure rule is decided by a
script, not by reading. With a shell, and facts to work from, create a `agent-design`,
fill it and run the check **before** you give a verdict, also when the user only
describes the situation:

```bash
python <plugin-root>/scripts/commerce_records.py new agent-design > record.json
python <plugin-root>/scripts/commerce_records.py check record.json
```

Report what it found, then add the judgment it cannot make. Without a shell, apply the
same rules by hand and say that no check ran.

## Inputs

- The users, the tasks and one concrete example of each
- The systems and providers already chosen
- Business limits, markets and deadlines
- The repository, if there is one

Ask about a gap only when the answer changes the design. Otherwise state an
assumption and mark it.

## Steps

1. **Representation.** Decide whether the agent represents the buyer or a
   merchant, and how users are told. Read `references/roles.md`.
2. **Task boundary.** List tasks as: do, prepare for approval, hand off, or not
   offered. Name the finished result for each.
3. **Sources of truth.** For each fact the tasks need, name the system, owner,
   scope and how current it must be. Include what happens when it is missing.
4. **Tools.** Keep read, propose, approve and apply separate. The agent must not
   hold the tool that records approval.
5. **Authority.** For each consequential action, name who approves which exact
   terms, where, for how long, and what enforces it. Read
   `references/trust-and-authority.md`.
6. **Integration ownership.** Give every connection one accountable organization.
   Keep recognition, account access, approval and settlement separate.
7. **Failure and handoff.** Decide what happens when sources conflict, terms
   change, an outcome is unknown or the agent must stop.
8. **Sequence.** Order the work so each step can be shown working: grounded reads,
   presentation, proposals, approval and execution, then evaluation throughout.

## Route the work

| Decision or work | Skill |
| --- | --- |
| Product facts and variants | `commerce-agent-workflows:commerce-catalog-grounding` |
| Buyer constraints, baskets and aftercare | `commerce-agent-workflows:commerce-buyer-journeys` |
| Changes to catalog, offers or destinations | `commerce-agent-workflows:commerce-change-approval` |
| What users see and approve | `commerce-agent-workflows:commerce-trusted-presentation` |
| Proof that it behaves | `commerce-agent-workflows:commerce-agent-evaluations` |
| Personal Agent Protocol | `commerce-agent-workflows:pap-personal-agent-protocol` |
| Protocol or platform code | `references/specialists.md` |

## Before writing code

Get the current official links, and check whether anything changed since this plugin
was reviewed:

```bash
python <plugin-root>/scripts/official_sources.py check <topics in use, such as ucp acp mcp>
```

Fetch the pages it prints. Without the script, start here; these links follow the
current version:

- https://ucp.dev/latest/specification/overview/
- https://www.agenticcommerce.dev/docs
- https://modelcontextprotocol.io/specification/latest
- https://personalagentprotocol.org/docs/spec

Take schemas, field names, limits and SDK calls from there, never from this
skill or a bundled fixture. Record the version and date. If the pages cannot be read,
stop at the design.

Inspect the repository first and reuse its structure. `references/agent-architecture.md`
has design notes, and `references/specialists.md` names the implementation skills.

## Output

Give people the rendered brief (`commerce_records.py render record.json`) with every
problem from the check fixed or explained. The check cannot judge whether the design is
right for the business; explain that yourself.

## Stop and ask when

- It is unclear whom the agent represents.
- Nobody can approve an action the agent is meant to take.
- A rule that protects money, private data or live content would exist only in
  model instructions.

## Done when

- Every task has an owner, a finished result and a failure path.
- Every consequential action has an approver and an application-level control.
- Every integration has one accountable organization.
- The first step can be built and checked without deciding everything else.

This skill does not supply a running agent or live connectors.
