# PAP concepts

The ideas below change slowly. Field names, headers, endpoints, limits and version
numbers do not belong here: read them in the official pages when you need them.

| For | Read |
| --- | --- |
| Discovery, sessions, sign-in, channels | https://personalagentprotocol.org/docs/spec |
| Approving exact terms before an action | https://personalagentprotocol.org/docs/extensions/operations |
| Buying through UCP | https://personalagentprotocol.org/docs/extensions/ucp |
| Other extensions | https://personalagentprotocol.org/docs/extensions |
| Recommended practice and secrets | https://personalagentprotocol.org/docs/guides |
| What is proposed, and what changed | https://personalagentprotocol.org/docs/introduction, https://personalagentprotocol.org/docs/changelog |

These links follow the current version. The core protocol and each extension have
their own version; both sides must support the one in use.

## Parties

A **company** declares how personal agents may work with it. A **personal agent**
acts for one user. The user decides; neither the company's text nor the agent's
guess is the user's decision.

## Questions with separate answers

| Question | Not answered by |
| --- | --- |
| What does the company offer, and what has it excluded? | Finding a working endpoint |
| Which operator's agent is calling? | A name in the request |
| Is this the same agent and unnamed user as before? | Operator recognition |
| What may the agent do on the account? | A recognized session |
| Did someone accept these exact terms? | Account access |
| Was the action performed, or the payment settled? | An approval |

Signed-out work is a normal mode, not a lesser one. A company can offer it without
running account sign-in at all.

## Approving an action

1. The agent asks. The company performs nothing and states the exact terms.
2. The user accepts, or gave an earlier instruction that clearly covers those terms.
3. The agent sends that acceptance. The company acts once, or declines.

- Acceptance belongs to one version of the terms. Changed terms start again.
- A refusal by the company, or a change of mind by the user, ends that acceptance.
- If the answer is lost, the agent sends the **same** acceptance again. The company's
  duty to act at most once makes that safe. Starting a new one is not.
- The company relies on the agent's word that the user agreed. If it needs to see the
  user agree, it should ask on its own page. Check the roadmap before promising
  stronger proof.

How an approval travels differs between APIs, conversations and websites. Read the
extension before implementing any of them.

## Buying

When the company sells through UCP, UCP owns the checkout, its review by the user and
the payment. One purchase has one approval. If the user must finish a step on the
company's page, the checkout read afterwards gives the outcome, not the page visit.

## Beside other protocols

PAP covers how a user's agent and a company meet. It does not replace commerce,
payment-authority or payment protocols, and their messages are not interchangeable.
Use a combination only where a published specification defines it.

| Need | Skill |
| --- | --- |
| UCP or ACP commerce | `ucp-agentic-commerce:ucp-setup`, `acp-agentic-commerce:acp-setup` |
| Signed purchase authority | `ap2-agentic-payments:ap2-agent-authorization` |
| Recognizing trusted agent requests | `trusted-agent-protocol:tap-setup` |
| Paying for an API or tool | `stripe-mpp:mpp-setup`, `x402-agentic-payments:x402-setup` |
