# Commerce Readiness

Find out what is established about a store or commerce integration, what is
not, and who should act next. Executable probes observe one target against a
versioned profile. Each check ends as `pass`, `fail`, `unknown`, `blocked` or
`not-applicable`, with its basis, evidence, limits and next action.

```bash
python commerce-readiness/scripts/readiness_audit.py https://shop.example.com --out report/
```

```text
Public surface survey: 9 passed, 1 failed, 2 unknown, 4 blocked; 10 of 16 applicable checks completed.
```

The figures above are illustrative. There is no overall readiness score, and a
pass rate says nothing about recommendations or sales.

Upgrading from 1.x? The output format changed. See [MIGRATION.md](MIGRATION.md).

## Choose a profile

| Profile | Answers | Evidence |
| --- | --- | --- |
| `public-survey` (default) | What can be observed from a URL across R1 to R6? | Public requests |
| `public-catalog` | Can sampled product pages be fetched and read? | Public requests |
| `syndication` | Is the approved catalog correct at one destination? | Supplied records |
| `checkout-ucp`, `checkout-acp` | Does the selected checkout route create a valid session? | Public requests, authorized tests or records |
| `mcp-interface`, `nlweb-interface` | Are the agreed tools or question endpoint exposed? | Configured endpoint |
| `payment-402` | Do agreed paid resources return a valid challenge? | Configured resources |
| `pap-company`, `pap-personal-agent` | Are Personal Agent Protocol responsibilities met? | Supplied records; `poppy.json` for companies |

`--list-profiles` prints every check and limit. Unselected, undeclared protocols
are `not-applicable`, not gaps.

## Check groups

| ID | Group | Observes |
| --- | --- | --- |
| R1 | Fetch access | What this environment receives with browser and agent user-agent strings |
| R2 | Declared discovery | UCP, A2A and PAP documents, sitemap, llms.txt |
| R3 | Catalog representation | Identifiers, variants and offers in sampled JSON-LD |
| R4 | Interaction surfaces | Declared MCP tools; checkout creation when authorized |
| R5 | Payment signals | Declared handlers, AP2 capability, HTTP 402 challenges |
| R6 | Trust and access signals | HTTPS, identity metadata, published keys |

Syndication and Personal Agent Protocol checks have no group; their IDs carry
the scope. [audit/README.md](audit/README.md) defines every result rule.

## Configure the scope

Agreed facts go in a JSON file that follows
[config.schema.json](scripts/contract/config.schema.json):

```json
{
  "environment": "staging",
  "market": "US",
  "product_urls": ["https://staging.example.com/products/trail-jacket"],
  "acp": {"api_base_url": "https://api.staging.example.com", "test_item_id": "test-item"}
}
```

It has no credential fields, and unknown members are rejected.

## Supply evidence

Some behavior cannot be seen from outside. `--evidence` accepts records from
people, test suites and integrations:

```json
{
  "schema": "example/records",
  "schema_version": "1.0",
  "records": [{
    "check_id": "syndication.exclusions",
    "kind": "observation",
    "observation": "fail",
    "reason": "Excluded item NF-204 is still listed.",
    "method": "live-integration",
    "statement": "Searched the destination for the 12 excluded identifiers.",
    "source": "destination listing export 2026-12-10",
    "recorded_at": "2026-12-10T09:00:00Z",
    "target": "Example Shopping US"
  }]
}
```

A `declaration` never changes a result. Records for another target, market or
environment are listed in the report but not used.

## Active tests

Default mode sends GET, OPTIONS and MCP `tools/list`. Other requests need both a
host you are authorized to test and the operations to send:

```bash
python scripts/readiness_audit.py https://staging.example.com --profile checkout-acp --config assessment.json \
  --active acp.checkout.create,acp.checkout.malformed --authorize-target api.staging.example.com
```

A created session can hold inventory or trigger automation, so prefer staging.
No operation completes a checkout, pays or approves.

## Outputs

- `readiness.json`: findings in [schema 2.0](scripts/contract/readiness-v2.schema.json)
- `READINESS.md`: the same report for people
- `history/`: every earlier report. Changes are listed only when target, scope
  and profile version match.

`python scripts/read_report.py report/readiness.json` prints open work by type.

## Skills

| Skill | Purpose |
| --- | --- |
| `readiness-audit` | Choose a scope, run the assessment and explain it |
| `readiness-quick-check` | Look at R1 and R2 for any public site |
| `readiness-fix-plan` | Separate fixes, prerequisites, tool work and verification, with owners |

```bash
claude --plugin-dir ./commerce-readiness
```

## Serve it over MCP

```bash
python scripts/mcp_server.py --host 0.0.0.0 --port 8765 --path /mcp
```

`readiness_audit` and `readiness_quick_check` return the version 2.0 report as
`structuredContent`, built by the same code as the command line. Check
`schema_version` before reading it.

The server fetches URLs that callers supply, so:

- Requests, redirects and advertised endpoints that resolve to non-public
  addresses are refused, and each exchange has a total time limit. `MCP_ALLOW_PRIVATE=1` is for local testing only.
- Active operations are refused unless the operator sets `READINESS_ALLOW_DEEP=1`
  and lists hosts in `READINESS_AUTHORIZED_TARGETS`.
- At most `MAX_CONCURRENT_AUDITS` assessments run at once (default 4). Put TLS and
  rate limiting on the proxy, and allow about 120 seconds per request.

## Stay current

```bash
python scripts/official_sources.py check
python scripts/check_baseline.py --latest
```

The first prints the current official documentation links and any version change. The
second compares the checkout baseline with the official schemas. A site that declares a
newer version than a check knows is reported as `unknown`, not as failing.

## Verify the plugin

```bash
python scripts/test_scoring.py
python scripts/test_payments.py
python scripts/test_mcp_server.py
```

The suites are offline. Everything the scripts need is under `scripts/`, so that
directory can be deployed alone. Sources and review triggers are in
[audit/source-baseline.md](audit/source-baseline.md).

## License

MIT
