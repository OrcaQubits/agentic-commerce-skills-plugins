# Sources reviewed

Reviewed 2026-12-10. These versions set the criteria in
`scripts/contract/checks.json`; they are not statements about any merchant.

| Source | Baseline | Used for |
| --- | --- | --- |
| [UCP overview](https://ucp.dev/2026-08-25/specification/overview/) and [profile schema](https://ucp.dev/2026-08-25/schemas/profile.json) | 2026-08-25 | Profile location, no redirects, required members, top-level `keys` |
| [UCP checkout schema](https://ucp.dev/2026-08-25/schemas/shopping/checkout.json) | 2026-08-25 | Required fields and statuses |
| [UCP identity linking](https://ucp.dev/2026-08-25/specification/common/identity-linking/) | 2026-08-25 | Authorization server discovery order |
| [ACP specification](https://github.com/agentic-commerce-protocol/agentic-commerce-protocol/tree/7fdd78df677a94dce04c770644b0fbbb1401272b/spec/2026-04-17) | 2026-04-17, commit `7fdd78d` | Session and error schemas |
| [ACP seller guide](https://www.agenticcommerce.dev/docs/getting-started/sellers) and [capability negotiation](https://www.agenticcommerce.dev/docs/concepts/capability-negotiation) | Retrieved 2026-12-10 | Capabilities are exchanged on checkout sessions |
| [OpenAI product feed schema](https://developers.openai.com/commerce/specs/file-upload/products) | Retrieved 2026-12-10 | Feed requirements are channel-specific |
| [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) and [tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) | 2026-07-28 | Request metadata, `tools/list` |
| [A2A specification](https://a2a-protocol.org/latest/specification/) | Retrieved 2026-12-10 | Agent card location |
| [Personal Agent Protocol](https://personalagentprotocol.org/docs/1.0/spec) | Core 1.0, Operations 3, UCP extension 1; repository commit `8e721e4` | `poppy.json` structure and acceptance cases |
| x402 and MPP | See `x402-agentic-payments/audit/source-baseline.md` in the source repository | Challenge structure |

## Differences worth knowing

- Version 1 looked for ACP discovery files, `/.well-known/ucp.json` and public feed
  paths on the merchant origin. They are not used. ACP is assessed through the agreed
  API base URL and the capabilities returned on checkout sessions.

## Keeping it current

```bash
python scripts/official_sources.py check     # has a protocol published a new version?
python scripts/check_baseline.py --latest    # do the checkout fields and statuses still match?
```

A weekly workflow runs both and reports changes. When a site declares a newer version
than a check knows, the finding is `unknown` with `newer-version`, not a failure.

Owner: the commerce-readiness maintainers. Review when either script reports a change,
when a live result contradicts a criterion, or every six months. Update
`scripts/contract/sources.json`, `protocols.json` and `checks.json`, the probe and its
fixtures together. Raise the profile version when a profile's checks change.
