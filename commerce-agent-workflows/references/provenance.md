# Provenance

The code, schemas, templates, cases and fixtures were written for this repository,
and the fictional merchant and people do not exist. The skills and references were
written for it too, drawing on the sources below.

The PAP skill, `references/pap/` and parts of the evaluation and architecture guidance
are **adapted** from Apache-2.0 documents. They explain the ideas in shorter, changed
form and link to the originals for the rules. `LICENSE-APACHE-2.0.txt` is included for
that material. Everything else is under this repository's MIT license. No upstream
code, schema or example file is included.

| Files here | Upstream source | What differs |
| --- | --- | --- |
| `skills/commerce-agent-design`, `references/agent-architecture.md` | Anthropic `commerce-architecture` | Adds representation, ownership and buyer agents; treats a single agent loop as one option |
| `references/trust-and-authority.md` | Anthropic `commerce-trust-safety` | Adds separate authority events and an enforcement table |
| `skills/commerce-trusted-presentation`, `references/presentation-contract.md` | Anthropic `commerce-ui-tools` | No component library or event format; adds unknowns and approval views |
| `skills/commerce-change-approval`, `references/change-control.md` | Anthropic `commerce-merchant-operations`, `catalog-listings`, `pricing-promotions` | Adds private-offer filtering, destination processing and observation |
| `skills/commerce-agent-evaluations`, `evals/`, `scripts/evaluate_outcomes.py` | Anthropic `commerce-evals`, `author-commerce-evals` | Original schema, evaluator, fixtures and cases; upstream ships no evaluation harness |
| `skills/commerce-catalog-grounding`, `references/catalog-evidence.md` | Anthropic `search-discovery`, `purchase-research`, `catalog-listings` | Adds an evidence ledger and interpretation checks |
| `skills/commerce-buyer-journeys`, `references/buyer-missions.md` | Anthropic `planning-goals`, `customer-care`, `memory-personalization` | Represents the buyer; adds authority and whole-basket arithmetic |
| `skills/pap-personal-agent-protocol`, `references/pap/`, `scripts/fixture_pap.py`, `scripts/import_pap_report.py` | Personal Agent Protocol specification and Company kit | Independent summaries and a report reader; protocol names and field names are used as published |

Upstream's shopping agent is embedded in a business and hands checkout to the
host. The buyer-agent requirements here are this repository's additions.

Prompt caching, runtimes, demo applications, campaign production, general stock
management and revenue analytics were not adopted.

If you later copy upstream text or code, keep its license and notices in the
shipped plugin, mark the file and update this table.
