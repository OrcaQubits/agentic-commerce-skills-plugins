# Change control: implementation notes

Use with `commerce-change-approval`.

## Lifecycle

```text
read -> propose -> approve -> apply -> accepted -> processed -> observed
                 \-> declined       \-> stale   \-> rejected   \-> differs
```

Each arrow needs its own record. "Applied" at your side is not "visible" at the
destination.

| Step | Record | Application must check |
| --- | --- | --- |
| Read | Values, revision, time, scope | Caller may see them |
| Propose | Field-level before and after, reason, sources | Target and fields are allowed |
| Approve | Approver, exact proposal id and revision, expiry | Approver is authorized and is not the agent |
| Apply | Approval id, idempotency key | Approval is valid, unused and unexpired; target revision unchanged |
| Accepted or processed | Receipt and item-level results | None; record what came back |
| Observed | Destination state with time and market | None; compare with the approved values |

Do the revision check and the write as one atomic step in the system that owns
the record. A read before the write leaves a gap.

## Stale and uncertain changes

- **Target changed after approval:** stop, read again, propose again, ask again.
- **Outcome unknown:** look up the change by its key, or repeat the identical
  submission if the interface guarantees one execution per key. Never create a
  second change.
- **Destination still shows the old value:** report "submitted, not yet visible",
  with the next check time. Escalate with the receipt after the agreed delay.

## Syndication

Keep a record per destination and market: approved assortment, offer
conditions, exclusions, accountable publisher, submission receipt, processing
results and observed state. `scripts/commerce_records.py` creates and checks a
`syndication-record`.

Filter private, partner and unreleased offers out **before** the transformation
step, by an allowlist of publishable offers. Then search the destination for the
excluded identifiers, because earlier submissions can persist.

Test withdrawal as well as publication. An item that cannot be removed is an
operational risk.
