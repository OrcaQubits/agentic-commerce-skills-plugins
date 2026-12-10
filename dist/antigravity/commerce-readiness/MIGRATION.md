# Migrate from 1.x to 2.0

Version 2.0 replaces weighted scores with scoped findings. A 1.x `false` could
mean a defect, a timeout, an optional document or a skipped test, so results
cannot be converted automatically.

| 1.x | 2.0 |
| --- | --- |
| `score.json` | `readiness.json`, with `schema_version: "2.0"` |
| `scoreboard.weighted.pct`, Pass/Partial/Fail modules | `summary.counts`, `completion_coverage` and `check_pass_rate` |
| `modules[].checks[].pass` | `findings[].observation` |
| `fix_skill` on every gap | `next_action` with a type, an owner and an optional skill |
| `priority`, impact and complexity | Removed; order by required failures and `blocked_by` |
| Failed access blocks R2 to R5 | Only passes on the public-page route become `blocked` |
| `--deep` | `--active <operations>` with `--authorize-target <host>` |
| `--modules` | `--groups`; `--modules` still works |
| `python probe_<name>.py <url>` | `readiness_audit.py <url> --groups <id>` |
| MCP `deep: true` with `READINESS_ALLOW_DEEP=1` | Also needs `operations` and `READINESS_AUTHORIZED_TARGETS` |

Behavior that changed because 1.x was wrong:

- Default mode sent a malformed checkout POST. It is now an active operation.
- A refused user-agent pointed to a WebMCP skill. It now goes to the site-protection owner.
- UCP signing keys were searched for inside the `ucp` member. They are read from the top level.
- A price of 0 counted as missing.
- ACP discovery files were expected on the merchant origin. They are no longer read; give the agreed
  `acp.api_base_url` instead.
- ACP checkout tests used fields and statuses that the 2026-04-17 schema does not define.
- Repeated HTTP headers were reduced to the last one, which could hide a payment challenge.

Keep old reports. Version 2.0 does not modify `score.json`, and it moves an
older `READINESS.md` to `history/`. To read one:

```bash
python scripts/read_report.py report/score.json
```

MCP consumers should check `structuredContent.schema_version` and pin a release
until they read version 2.0.
