# Personal-agent path

For an organization that operates a personal agent. The official Company kit does
not assess this side, so you need your own recordings.

## Before acting

- Be sure it is the company the user means. A name or logo proves nothing.
- Learn what the company excludes, and stop there. Tell the user the alternative.
- Ask whether the task needs an account at all.

## Access

- Say which company, what access and why. The user signs in on the company's page.
- Compare what was granted with what the task needs. If it is not enough, say so once.
- Keep users, companies and accounts apart.
- When access ends, do what needs no account. Wait for the user to want it back.

## Acting

- Show the company and the exact terms in your own interface.
- Use an earlier instruction only if it clearly covers every term. Otherwise ask.
- Keep a record that links the user's decision to those terms.
- Follow the approval and lost-answer rules in `references/pap/concepts.md`.

## Reporting

State what the company's record shows now. Keep asked, approved, done and unknown
apart, and pass on a refusal as the company's words.

## Prove

`evals/cases-pap.json` has decision-level cases with a fictional company. They do not
test signatures, tokens or transport. Record real cases with
`python scripts/commerce_records.py new pap-validation`.
