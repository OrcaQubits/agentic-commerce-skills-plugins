# Trusted presentation: implementation notes

Use with `commerce-trusted-presentation`.

## Let records fill the facts

The agent chooses which records to show, their order and why. The host fills in
identifiers, names, prices, availability, conditions and approval terms from the
records, by id. The agent should not be able to type a price.

```text
agent: show variant NF-BTL-1L because it fits the limit
host:  loads the offer, checks access and age, renders its values
```

If an interface only accepts text, compare each critical value with the source
record before display, and reject or mark what does not match.

## Contract for each critical value

| Element | Rule |
| --- | --- |
| Identity | Exact variant and seller, not only a family name |
| Price | Amount and currency together; say what it includes |
| Total | Only from a quote; otherwise "from" or "before shipping and tax" |
| Availability | With its time when it can change quickly |
| Conditions | Next to the offer they limit, before the action |
| Unknown | Shown as not known; never blank, zero or false |
| Source and age | Available to the user; stale values marked or withheld |
| Perspective | Whether the agent represents the buyer or the merchant; paid placement marked |

## Approval view

Show the actor, action, target, exact terms, total, what happens next, expiry and
how to decline. Render it from the same record the approval will name. Bind the
decision to that revision in the application. Agent text around it must not
restate terms differently or say that the user has agreed.

## Other surfaces

Check the same contract in text-only chat, voice, notifications and small
screens. If a surface cannot show the conditions, hand the decision to one that
can. Do not convey an unknown or a warning by color alone.
