# Catalog evidence: implementation notes

Use with `commerce-catalog-grounding`.

## Identify the exact thing first

Resolve product, then variant, then offer. Keep the identifier type with its
value: a SKU is the merchant's, a GTIN identifies a trade item, an MPN belongs
to the manufacturer. Similar titles are not a match. If two records could be the
same item, record the conflict instead of merging them.

## Choose the authority per field

| Field | Usual authority | Watch for |
| --- | --- | --- |
| Specification, safety, material | Manufacturer record | Retailer copy that adds claims |
| Variant options | Merchant catalog | A parent value that differs by variant |
| Price, availability | Current offer for the market | Cached pages, feeds, search results |
| Eligibility, dates, quantity | Offer terms | Terms lost in transformation |
| Delivery, tax, total | Quote for this basket and address | Estimates shown as totals |
| Returns, warranty | Current policy, with whose policy it is | Marketplace and seller terms differing |

A field without an adequate source stays `not-established`. Reviews describe
someone's experience; they do not set a specification.

## Enrichment without invention

1. Read the full current record.
2. List gaps that affect a buyer's decision.
3. Fill a gap only from an authoritative source, and attach it.
4. Rewrite for clarity without adding a claim.
5. Send open questions to the party that can answer them.
6. Produce a field-level proposal for `commerce-change-approval`.

## Check interpretation, not only markup

Ask the agent questions that a wrong reading would fail: the exact variant, a
condition, an unavailable option, an attribute that is missing. Compare its
answers with the ledger. Valid markup does not show that the answer is right.

When recording what an external assistant or search surface says, keep the
question, surface, account state, market, time and full answer. One answer is an
observation, not a ranking, and no data change guarantees future visibility.
