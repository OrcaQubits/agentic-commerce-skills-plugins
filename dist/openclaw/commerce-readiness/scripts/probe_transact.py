#!/usr/bin/env python3
"""
R4 - Interaction surfaces, with the ACP results that share one session.

Default mode reads MCP tool declarations and never sends a checkout request.
Creating a checkout is an active operation: it needs an authorized target, the
enumerated operation, an agreed endpoint and a test item.

  ACP    POST {api_base_url}/checkout_sessions   (underscore)
  UCP    POST {rest endpoint}/checkout-sessions  (hyphen)

An unauthenticated 401 or 403 is blocked on a credential: it neither shows nor
disproves the checkout. This tool has no credential input; supply the result of
an authorized integration test with --evidence instead.
"""
import json
import uuid

from lib.catalog import load
from lib.declared import is_newer, newer_result
from lib.mcp_client import list_tools
from lib.probe import CANARY_PATH, distinct_surface, ucp_endpoints
from lib.report import http_evidence

ACP_SESSION = ("r4.acp-checkout", "r5.acp-payment-handlers")
ACP_CHECKS = ACP_SESSION + ("r6.acp-malformed-request",)
CHECKS = ("r4.mcp-tools", "r4.mcp-expected-tools", "r4.nlweb-ask", "r4.ucp-checkout") + ACP_CHECKS
# Field and status lists are data, compared with the official schemas by
# check_baseline.py, so a protocol release is an edit there and not here.
ACP, UCP = (load("protocols.json")[p]["checkout"] for p in ("acp", "ucp"))
KINDS = {"string": str, "array": list, "object": dict}


def _json_object(resp):
    try:
        value = json.loads(resp["body"])
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def session_violations(doc, expected):
    found = ["{} is missing".format(k) for k in expected["required"] if k not in doc]
    found += ["{} is not a{} {}".format(k, "n" if t[0] in "ao" else " non-empty", t) for k, t in expected["required"].items()
              if k in doc and not (isinstance(doc[k], KINDS[t]) and (t != "string" or doc[k]))]
    if isinstance(doc.get("status"), str) and doc["status"] not in expected["status"]:
        found.append("status {!r} is not defined".format(doc["status"]))
    return found


def _is_acp_error(doc):
    return isinstance(doc, dict) and all(isinstance(doc.get(k), str) and doc[k] for k in ("type", "code", "message"))


# ---------------------------------------------------------------- MCP
def _mcp(ctx, rec):
    configured = ctx.setting("mcp", "endpoint")
    advertised = ucp_endpoints(ctx.ucp_profile()[1]).get("mcp")
    agreed = configured or advertised
    evidence, result = [], None
    for url in [agreed] if agreed else [ctx.origin + "/mcp", ctx.origin + "/api/mcp"]:
        result = list_tools(ctx, url)
        listed = result.state == "listed"
        evidence.append(http_evidence(
            result.response, "{}: {}".format(url, "{} tools declared".format(len(result.tools)) if listed else result.detail),
            kind="declaration" if listed else "observation"))
        if listed:
            break
    if advertised and not configured:
        evidence.insert(0, {"kind": "declaration", "method": "document-inspection",
                            "statement": "The UCP profile advertises the MCP endpoint {}.".format(advertised),
                            "source": ctx.origin + "/.well-known/ucp", "recorded_at": evidence[0]["recorded_at"]})

    def add(observation, code, reason, blocked_by=()):
        rec.add("r4.mcp-tools", observation, code, reason, evidence, blocked_by)

    if result.state == "listed":
        names = ", ".join(t["name"] for t in result.tools[:12]) or "none"
        add("pass", "tools-declared", "{} tool(s) declared: {}{}. None was called.".format(
            len(result.tools), names, ", ..." if len(result.tools) > 12 else ""))
    elif not agreed and "mcp" in ctx.routes:
        add("blocked", "endpoint-not-agreed", "No MCP endpoint is configured or advertised, and conventional paths did "
            "not list tools.", ["mcp.endpoint in the assessment configuration"])
    elif not agreed:
        # A generic error or a 404 at a guessed path says nothing about MCP.
        add("not-applicable", "route-not-selected", "The mcp route was not selected, no endpoint is advertised, and "
            "conventional paths did not list tools.")
    elif result.state == "refused":
        add("blocked", "authorization-required", "The endpoint requires authorization ({}).".format(result.detail),
            ["an authorized MCP client"])
    elif result.state == "handshake":
        add("blocked", "protocol-prerequisite", "The endpoint answered with {}. It may need a session or another protocol "
            "version.".format(result.detail), ["an MCP client that completes this server's version or session requirements"])
    elif result.state in ("invalid", "no-method"):
        add("fail", "invalid-tool-list", "The agreed endpoint does not return a valid tool list: {}.".format(result.detail))
    elif result.state == "not-mcp" and result.response["status"] != 429:
        add("fail", "not-an-mcp-endpoint", "The agreed endpoint did not answer as MCP: {}.".format(result.detail))
    else:
        add("unknown", "not-observed", "The agreed endpoint could not be observed: {}.".format(result.detail))

    if rec.wants("r4.mcp-expected-tools"):
        _expected_tools(ctx, rec, result, evidence)


def _expected_tools(ctx, rec, result, evidence):
    check, expected = "r4.mcp-expected-tools", ctx.setting("mcp", "expected_tools")
    missing = sorted(set(expected or ()) - {t["name"] for t in result.tools})
    if not expected:
        _missing(rec, [check], "mcp.expected_tools in the assessment configuration")
    elif result.state != "listed":
        _missing(rec, [check], "r4.mcp-tools")
    elif not missing:
        rec.add(check, "pass", "agreed-tools-declared", "Every agreed tool is declared.", evidence)
    elif not result.complete:
        rec.add(check, "unknown", "list-incomplete", "{} not found in an incomplete tool list.".format(", ".join(missing)), evidence)
    else:
        rec.add(check, "fail", "agreed-tools-missing", "Not declared: {}.".format(", ".join(missing)), evidence)


# ---------------------------------------------------------------- active operations
def _surface(ctx, url):
    """What OPTIONS shows about an endpoint. Context only: it settles no criterion."""
    r = ctx.fetch(url, method="OPTIONS")
    baseline = ctx.fetch(ctx.origin + CANARY_PATH, method="OPTIONS")
    return http_evidence(r, "OPTIONS returned {}; {} the target's response to a nonexistent path.".format(
        "HTTP {}".format(r["status"]) if r["status"] else r["error"],
        "distinct from" if distinct_surface(r, baseline) else "not distinguishable from"))


def _authorized(ctx, rec, check_ids, operation, url):
    reason = ctx.policy.operation_reason(operation, url)
    if reason is None:
        return True
    evidence = [_surface(ctx, url)]
    for check_id in check_ids:
        rec.add(check_id, "blocked", "active-test-not-authorized", "Not run: this check sends an active request.",
                evidence, [reason])
    return False


def _missing(rec, check_ids, prerequisite):
    for check_id in check_ids:
        rec.add(check_id, "blocked", "prerequisite-missing", "Not run: {} is missing.".format(prerequisite),
                blocked_by=[prerequisite])


def _unusable(rec, check_ids, resp, evidence, server_errors=True):
    """Handle responses that cannot settle a criterion. True when handled.

    server_errors=False when a 5xx is itself the answer being tested.
    """
    if resp["status"] in (401, 403):
        result = ("blocked", "credential-required", "The endpoint requires authorization (HTTP {}).".format(resp["status"]),
                  evidence, ["an authorized integration test; supply its record with --evidence"])
    elif resp["status"] in (0, 429) or (server_errors and resp["status"] >= 500):
        result = ("unknown", "not-observed", "No usable response was received ({}).".format(
            "HTTP {}".format(resp["status"]) if resp["status"] else resp["error"]), evidence)
    else:
        return False
    for check_id in check_ids:
        rec.add(check_id, *result)
    return True


def _acp_headers(ctx):
    return {"API-Version": ctx.setting("acp", "api_version", ACP["version"]),
            "Idempotency-Key": str(uuid.uuid4()), "Request-Id": str(uuid.uuid4())}


def _acp_checkout(ctx, rec, url):
    if not _authorized(ctx, rec, ACP_SESSION, "acp.checkout.create", url):
        return
    item = ctx.setting("acp", "test_item_id")
    if not item:
        _missing(rec, ACP_SESSION, "acp.test_item_id in the assessment configuration")
        return
    headers = _acp_headers(ctx)
    resp = ctx.fetch(url, method="POST", headers=headers, operation="acp.checkout.create", body=json.dumps(
        {"line_items": [{"id": item}], "currency": ctx.setting("acp", "currency", "usd"),
         "capabilities": {"interventions": {"supported": []}}}))
    evidence = [http_evidence(resp, conditions={"api_version": headers["API-Version"]})]
    if _unusable(rec, ACP_SESSION, resp, evidence):
        return
    doc = _json_object(resp)
    if resp["status"] not in (200, 201) and _is_acp_error(doc):
        # The endpoint answered by the protocol; the test input may be the problem.
        rec.add("r4.acp-checkout", "blocked", "request-rejected", "The request was rejected with ACP error {!r}.".format(doc["code"]),
                evidence, ["an item and settings this endpoint accepts"])
        _missing(rec, ["r5.acp-payment-handlers"], "r4.acp-checkout")
        return
    if resp["status"] not in (200, 201) or doc is None:
        rec.add("r4.acp-checkout", "fail", "session-not-created",
                "The authorized request did not create a session (HTTP {}).".format(resp["status"]), evidence)
        _missing(rec, ["r5.acp-payment-handlers"], "r4.acp-checkout")
        return
    violations = session_violations(doc, ACP)
    if violations and is_newer(headers["API-Version"], "r4.acp-checkout"):
        rec.add("r4.acp-checkout", *newer_result(headers["API-Version"], violations), evidence)
    elif violations:
        rec.add("r4.acp-checkout", "fail", "schema-violation",
                "The session violates its schema: {}.".format("; ".join(violations[:5])), evidence)
    else:
        rec.add("r4.acp-checkout", "pass", "session-created", "A session with the required fields was created.", evidence)
    node = doc
    for key in ("capabilities", "payment", "handlers"):
        node = node.get(key) if isinstance(node, dict) else None
    handlers = node if isinstance(node, list) else []
    rec.add("r5.acp-payment-handlers", "pass" if handlers else "unknown", "handlers-negotiated" if handlers else "no-handlers",
            "{} payment handler(s) returned for the session.{}".format(len(handlers), "" if handlers else (
                " The schema allows this, so how this route takes payment is not established.")), evidence)


def _acp_malformed(ctx, rec, url):
    check = "r6.acp-malformed-request"
    if not _authorized(ctx, rec, [check], "acp.checkout.malformed", url):
        return
    resp = ctx.fetch(url, method="POST", headers=_acp_headers(ctx), operation="acp.checkout.malformed", body="{not json")
    evidence = [http_evidence(resp)]
    if _unusable(rec, [check], resp, evidence, server_errors=False):
        return
    if 400 <= resp["status"] < 500 and _is_acp_error(_json_object(resp)):
        rec.add(check, "pass", "structured-rejection", "Malformed input was rejected with a structured error.", evidence)
    else:
        rec.add(check, "fail", "rejection-not-conforming",
                "Malformed input did not get a 4xx ACP error (HTTP {}).".format(resp["status"]), evidence)


def _ucp_checkout(ctx, rec):
    check = "r4.ucp-checkout"
    base = ctx.setting("ucp", "rest_endpoint") or ucp_endpoints(ctx.ucp_profile()[1]).get("rest")
    if not base:
        _missing(rec, [check], "a UCP REST endpoint")
        return
    url = base.rstrip("/") + "/checkout-sessions"
    if not _authorized(ctx, rec, [check], "ucp.checkout.create", url):
        return
    for key in ("platform_profile_url", "test_item_id"):
        if not ctx.setting("ucp", key):
            _missing(rec, [check], "ucp.{} in the assessment configuration".format(key))
            return
    headers = {"UCP-Agent": 'profile="{}"'.format(ctx.setting("ucp", "platform_profile_url")),
               "Idempotency-Key": str(uuid.uuid4()), "Request-Id": str(uuid.uuid4())}
    resp = ctx.fetch(url, method="POST", headers=headers, operation="ucp.checkout.create", body=json.dumps(
        {"line_items": [{"item": {"id": ctx.setting("ucp", "test_item_id")}, "quantity": 1}]}))
    evidence = [http_evidence(resp)]
    if _unusable(rec, [check], resp, evidence):
        return
    doc = _json_object(resp)
    meta = doc.get("ucp") if doc else None
    if isinstance(meta, dict) and meta.get("status") == "error" and isinstance(doc.get("messages"), list):
        rec.add(check, "blocked", "request-rejected", "The business returned a UCP error response instead of a checkout.",
                evidence, ["an item and settings this endpoint accepts"])
        return
    violations = (["HTTP {} without a checkout".format(resp["status"])] if resp["status"] not in (200, 201) or doc is None
                  else session_violations(doc, UCP))
    declared = meta.get("version") if isinstance(meta, dict) else None
    if violations and is_newer(declared, check):
        rec.add(check, *newer_result(declared, violations), evidence)
    elif violations:
        rec.add(check, "fail", "schema-violation",
                "The response violates the checkout schema: {}.".format("; ".join(violations[:5])), evidence)
    else:
        rec.add(check, "pass", "checkout-created", "A checkout with the required fields was created.", evidence)


def _nlweb(ctx, rec):
    check, url = "r4.nlweb-ask", ctx.setting("nlweb", "endpoint")
    if not url:
        _missing(rec, [check], "nlweb.endpoint in the assessment configuration")
        return
    if not _authorized(ctx, rec, [check], "nlweb.ask", url):
        return
    resp = ctx.fetch(url, method="POST", operation="nlweb.ask",
                     body=json.dumps({"query": "What do you sell?", "streaming": False}))
    evidence = [http_evidence(resp)]
    if _unusable(rec, [check], resp, evidence):
        return
    doc = _json_object(resp) or {}
    if resp["status"] == 200 and ("results" in doc or "answer" in doc):
        rec.add(check, "pass", "structured-answer", "The endpoint returned a structured result.", evidence)
    else:
        rec.add(check, "fail", "no-structured-answer",
                "The endpoint did not return a structured result (HTTP {}).".format(resp["status"]), evidence)


def probe(ctx, rec):
    if rec.wants("r4.mcp-tools", "r4.mcp-expected-tools"):
        _mcp(ctx, rec)
    if rec.wants("r4.nlweb-ask"):
        _nlweb(ctx, rec)
    if rec.wants("r4.ucp-checkout"):
        _ucp_checkout(ctx, rec)
    if rec.wants(*ACP_CHECKS):
        base = (ctx.setting("acp", "api_base_url") or "").rstrip("/")
        if not base:
            _missing(rec, ACP_CHECKS, "acp.api_base_url in the assessment configuration")
            return
        if rec.wants(*ACP_SESSION):
            _acp_checkout(ctx, rec, base + "/checkout_sessions")
        if rec.wants("r6.acp-malformed-request"):
            _acp_malformed(ctx, rec, base + "/checkout_sessions")
