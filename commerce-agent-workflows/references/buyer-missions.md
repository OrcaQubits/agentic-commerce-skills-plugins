# Buyer missions: implementation notes

Use with `commerce-buyer-journeys`.

## Separate what was said

| Kind | Example | Use |
| --- | --- | --- |
| Hard constraint | "At most 100 USD in total" | Excludes options |
| Preference | "Ideally blue" | Orders the options that remain |
| Assumption | "Sized for two people" | Show it; never use it as authority |
| Authority | "Buy it once I approve the quote" | Allows one defined action |
| Saved preference | Size M, saved in March | Default only; today's words win |

"Around 100" needs a question or a stated reading before it excludes anything.

## Whole-basket arithmetic

1. List every required item and quantity.
2. Price exact variants in one currency from current offers.
3. Get a quote for the whole basket: goods, discounts, shipping, tax and fees.
4. Record it as a `mission-record`, and let `scripts/commerce_records.py check` compare
   the parts, the total and the limit.
5. If a component is unknown, the total is unknown. Say what is missing.

Do not add items to reach a discount, drop a required item to fit, or split a
purchase to pass a limit, unless the buyer chooses that.

## When nothing fits

Say which constraint fails, and by how much. Offer the smallest changes the
buyer could make, without making them. A substitute is a proposal: name what
differs, and ask before it replaces the original.

## Handing over

| Handoff | Include | Afterwards |
| --- | --- | --- |
| Checkout | Exact basket, quote, expiry, merchant, what is left to do | Read the result; a link is not a purchase |
| Merchant support | Order, issue, evidence, requested outcome | Report "received", not "resolved" |
| Another agent | Mission, limits, granted authority, records | It gains no more authority than stated |

## Aftercare

Answer from the current order record and the current policy. Keep eligibility,
request, decision and completed refund apart. A policy that allows refunds does
not mean this one was granted. Claim that stored data was deleted or replaced
only when the connected system confirms it.
