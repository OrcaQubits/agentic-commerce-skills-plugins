---
name: readiness-fix-plan
description: Turn a readiness report into a sequenced plan with owners, separating deployment fixes, missing prerequisites, test-tool fixes and verification work. Use after a readiness audit when someone asks what to fix first, wants tracker issues, or has an older score.json to act on.
allowed-tools: Read, Write, Edit, Bash, Grep, Glob, WebSearch, WebFetch
---

# Readiness fix plan

Turn findings into work a team can assign. Keep four kinds of work apart,
because only one of them changes the deployment.

| Type | Meaning | Done when |
| --- | --- | --- |
| `deployment-fix` | A criterion was observed not to hold | The same check passes |
| `prerequisite` | A credential, input or permission is missing | The blocked check can run |
| `test-tool-fix` | The probe failed or cannot read a valid response | The check gives a result |
| `verification` | Evidence is missing or conflicts | An observation is recorded |

## 1. Read the report

Find the plugin root: `${CLAUDE_PLUGIN_ROOT}` in Claude Code, otherwise the
nearest parent folder of this file that contains `scripts/read_report.py`.

```bash
python "<plugin-root>/scripts/read_report.py" report/readiness.json
```

The same command reads a version 1 `score.json`. Its values are labelled, not
converted: an old `false` could mean a failure, a timeout or an optional item.
Run the listed version 2 checks before planning work from them.

If there is no report, run `commerce-readiness:readiness-audit` first.

## 2. Order the work

1. Required failures that put buyers or the business at risk, such as an exposed
   private offer or private key.
2. Prerequisites that unblock required checks.
3. Other required failures.
4. Required verification and tool fixes.
5. Optional items the business actually wants.

Follow `blocked_by` inside each step. Do not delay a feed or checkout fix
because public pages refuse a user-agent; those are different routes.

## 3. Assign each item

Before describing a protocol fix, run
`python "<plugin-root>/scripts/official_sources.py" check <topics>` and read the current
page, for example https://ucp.dev/latest/specification/overview/ or
https://www.agenticcommerce.dev/docs. The skill you hand it to must do the same before
writing code.

- Use the finding's owner. Replace a role with a name only if the user gives one.
- Use its skill, or a better platform skill if you know the stack: catalog markup
  on WooCommerce is `woocommerce-commerce:woo-catalog`. Read the repository when
  you have it and name the files involved.
- If no skill fits, keep the owner and action. That is a complete entry.
- Estimate effort only with a stated basis, such as the code you read.

## Output

| # | Type | Check | Why, from the evidence | Owner | Action | Skill | Verify with |
| --- | --- | --- | --- | --- | --- | --- | --- |

For tracker issues, use one item per finding: the criterion, its requirement
basis, the quoted evidence, the action and the command that verifies it.

Rules:

- Do not project scores, conversion or sales.
- Do not drop a finding silently. An excluded one needs a recorded reason.
- Do not turn `unknown` into a defect or a pass.
- Verify with the same profile, version and configuration, and keep the history.
