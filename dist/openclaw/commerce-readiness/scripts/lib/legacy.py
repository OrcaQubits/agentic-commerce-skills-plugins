"""Read a version 1 score.json without reinterpreting it.

Version 1 recorded weighted booleans. False covered a demonstrated failure, a
timeout, an absent optional document and a skipped test alike, so it is not a
version 2 observation. Raw values are kept and labelled with their model.
"""
MODEL = "commerce-readiness score.json v1: weighted boolean checks with pass/partial/fail thresholds"
# Version 1 check-name prefixes and the version 2 checks that now cover the topic.
SUCCESSORS = (
    ("browser baseline", ["r1.baseline-fetch"]), ("agent fetcher UAs", ["r1.named-ua-fetch"]),
    ("robots.txt", ["r1.robots-rules"]), ("UCP profile", ["r2.ucp-profile"]), ("ACP discovery", ["r4.acp-checkout"]),
    ("A2A agent card", ["r2.a2a-agent-card"]), ("llms.txt", ["r2.llms-txt"]), ("sitemap.xml", ["r2.sitemap"]),
    ("product feed", ["syndication.submission-accepted", "syndication.destination-state"]),
    ("product URL", ["r3.product-markup"]), ("product page carries", ["r3.product-markup"]),
    ("Offer ", ["r3.offer-fields"]), ("ACP ", ["r4.acp-checkout"]), ("UCP ", ["r4.ucp-checkout"]),
    ("MCP endpoint", ["r4.mcp-tools"]), ("NLWeb", ["r4.nlweb-ask"]), ("payment handlers", ["r5.ucp-payment-handlers"]),
    ("AP2 mandate", ["r5.ap2-capability"]), ("HTTP 402", ["r5.payment-challenge"]),
    ("OAuth", ["r6.identity-metadata"]), ("webhook signing keys", ["r6.ucp-signing-keys"]),
    ("http://", ["r6.https-redirect"]), ("HSTS", ["r6.hsts"]), ("malformed request", ["r6.acp-malformed-request"]),
)


def is_legacy(doc):
    return isinstance(doc, dict) and "schema" not in doc and isinstance(doc.get("modules"), list) and "scoreboard" in doc


def _successors(name):
    if "delegate_payment" in name:
        return []  # hosted by the payment provider; no merchant-origin check replaces it
    return next((ids for prefix, ids in SUCCESSORS if name.startswith(prefix)), [])


def read_legacy(doc):
    if not is_legacy(doc):
        raise ValueError("not a version 1 score.json")
    values = []
    for module in doc["modules"]:
        for check in module.get("checks", []):
            values.append({
                "legacy_module": module.get("id"), "legacy_name": check.get("name"), "legacy_pass": check.get("pass"),
                "legacy_weight": check.get("weight"), "legacy_evidence": check.get("evidence"),
                "interpretation": ("legacy true: the v1 rule matched; its criterion may differ from the v2 check"
                                   if check.get("pass") else
                                   "legacy skipped test" if check.get("weight") == 0 else
                                   "legacy false: not a demonstrated failure; reassess before acting"),
                "v2_checks_to_run": _successors(str(check.get("name")))})
    return {"schema": "commerce-readiness/legacy-import", "schema_version": "1.0", "source_model": MODEL,
            "host": doc.get("host"), "tested_at": doc.get("tested_at"), "values": values, "raw": doc}
