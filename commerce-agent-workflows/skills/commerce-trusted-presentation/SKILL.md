---
name: commerce-trusted-presentation
description: Define, build or review how commerce facts and approval terms reach users - exact identifiers, prices, totals, conditions and unknowns taken from authoritative records. Use when designing product cards, comparisons, checkout summaries or approval screens for an agent, or when an agent's wording could change what a user believes or agrees to.
allowed-tools: Read, Write, Edit, Bash, Grep, Glob, WebSearch, WebFetch
---

# Commerce trusted presentation

Keep facts intact between the record and the person. Establishing the facts is
grounding; deciding an action is approval. This skill covers what is displayed.

## Who this is for

The agent operator and the owner of the host application. They must agree who
renders each value.

Find the plugin root: `${CLAUDE_PLUGIN_ROOT}` in Claude Code, otherwise the nearest parent folder of this file that contains `references/capabilities.json`. Paths below start there. If only this file was installed, the steps here still work; say which supporting file was missing.

## Compute it, then judge it

Whether displayed values equal their source is decided by a script, not by reading. With
a shell, and facts to work from, create a `presentation-record`, fill it and run the
check **before** you give a verdict, also when the user only describes the situation:

```bash
python <plugin-root>/scripts/commerce_records.py new presentation-record > record.json
python <plugin-root>/scripts/commerce_records.py check record.json
```

Report what it found, then add the judgment it cannot make. Without a shell, apply the
same rules by hand and say that no check ran.

## Inputs

- The decision the user makes from this view
- The records behind it, with identifiers, revision and time
- The surfaces: cards, text, voice, notification, approval screen
- Whom the agent represents, and any commercial interest

## Steps

1. **Name the decision** and the facts a user could be harmed by misreading.
2. **Assign the renderer.** The agent selects records and explains why. The host
   fills critical values from the records by id. The agent does not type prices,
   totals, conditions or approval terms.
3. **Bind identity.** Show the exact variant, seller and market.
4. **Keep the meaning together.** Amount with currency and what it includes;
   condition next to the offer it limits; availability with its age.
5. **Show unknowns** as unknown. Do not leave them blank or show zero, false or a
   typical value.
6. **Separate explanation from fact.** Mark inference, opinion, paid placement and
   whom the agent represents.
7. **Build the approval view from the record** the approval will name. Show who,
   what, exact terms, total, expiry and how to decline. Changed terms need a new
   view.
8. **Check every surface.** If one cannot carry the conditions, send the decision
   to one that can.

When presentation tools are connected and the user asks to see an offer, read its
current record and copy price, currency, availability and conditions exactly as
recorded. Put age, source, attributes and explanation in their own fields or in your
text, never inside those values. List what is not established.

## Before writing code

Get the current official links, and check whether anything changed since this plugin
was reviewed:

```bash
python <plugin-root>/scripts/official_sources.py check <host interface or protocol topics in use>
```

Fetch the pages it prints. Without the script, start here; these links follow the
current version:

- https://ucp.dev/latest/specification/overview/
- https://modelcontextprotocol.io/specification/latest

Take schemas, field names, limits and SDK calls from there, never from this
skill or a bundled fixture. Record the version and date. If the pages cannot be read,
stop at the design.

Inspect the existing components and data flow, and fetch the documentation of the
host's interface framework. `references/presentation-contract.md` has the contract.
Test a changed price, a missing attribute, a long condition, a stale record, an id
from another user, and product text that contains markup or instructions.

## Output

Make one record with complete facts and one with an unknown. Record what the view states
as `value`, in the form the source uses, and any words beside it as `text`. The check
compares values, requires the host to render critical ones, and ties the approval to the
displayed revision. It cannot judge words: "was 90.00, now 9.00" changes what a price
means. It lists them, and you read them. Reuse the same comparison as a test in the
product.

## Stop and ask when

- Nobody owns the source of a critical value.
- The host cannot display terms that the user must approve.
- The design needs the agent to write a price or a legal term itself.

## Done when

- Each critical value traces to a record, revision and renderer.
- Unknown, stale and conditional values look different from confirmed ones.
- The approval shown and the approval recorded name the same terms.
- The checks fail when a displayed value is altered.
