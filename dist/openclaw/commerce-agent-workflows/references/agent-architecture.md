# Agent architecture: implementation notes

Use with `commerce-agent-design` when the work continues into code.

## Boundaries to draw

1. **Interface:** shows authoritative facts, collects approval, offers handoffs.
2. **Agent:** interprets the request, chooses reads, proposes actions.
3. **Policy and execution:** checks identity, ownership, limits, approval and
   duplicates on every call, whatever the agent asked for.
4. **Commerce adapters:** translate to the platform or protocol in use.
5. **Records:** offers, approvals, changes, orders and their history.

Keep commerce rules out of adapters and protocol details out of the agent. Then
a checkout protocol can change without rewriting the buying rules.

One agent with well-scoped tools is a sound starting point. Add a second agent
only when it needs different authority, a different owner or isolated context,
and then define what it receives and what it may return.

## Place rules by consequence

Ask what happens if the model ignores the rule.

- **Someone loses money, privacy or control:** write it in policy code and prove it
  with a refused request. Repeating it in instructions is optional.
- **A call is malformed:** let the tool's schema reject it, with an error the agent
  can act on.
- **The answer is worse but harmless:** instructions are enough. Keep those that
  nearly every conversation needs in the standing prompt, and load the rest with
  the task that needs them.

## Tool design

- Separate read, propose, approve and apply. The agent never holds the approve tool.
- Take record ids from earlier reads, and check that the caller may use them.
- Return identifiers, revision, scope and time with every commercial fact.
- Take the user or merchant identity from the session, never from a tool argument.
- Give "not supported", "not allowed", "not found" and "outcome unknown"
  different results. A timeout after a write is the last one.
- Leave out tools for capabilities the business does not offer.

## Failure rules to decide early

| Situation | Decide |
| --- | --- |
| A source is unavailable | Answer without it, or stop? What does the user see? |
| Sources disagree | Which record wins, per field? |
| A write times out | How is the outcome looked up? Which key prevents a duplicate? |
| Approval expires mid-task | Who is asked again, where? |
| The agent cannot finish | Who receives the handoff, with what context? |
