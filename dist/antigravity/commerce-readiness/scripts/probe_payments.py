#!/usr/bin/env python3
"""
R5 - Payment signals.

Reads declared payment support and the structure of HTTP 402 challenges. It
never signs, submits or settles a payment, and no result here establishes
credential release, mandate enforcement or settlement.
"""
from lib.declared import needs_profile
from lib.payment_challenges import classify_response
from lib.report import http_evidence

CHECKS = ("r5.ucp-payment-handlers", "r5.ap2-capability", "r5.payment-challenge")
CHALLENGE_PATHS = ("/api/paid", "/api/premium", "/paid", "/x402", "/api")
FIX = {"x402": "x402-agentic-payments:x402-http-payments", "mpp": "stripe-mpp:mpp-server-middleware"}


def _handlers(ctx, rec, doc, inner):
    check = "r5.ucp-payment-handlers"
    if needs_profile(ctx, rec, check, doc):
        return
    registry = inner.get("payment_handlers")
    valid = isinstance(registry, dict) and all(isinstance(v, list) for v in registry.values())
    evidence = [http_evidence(doc.response, "payment_handlers: {}".format(
        (", ".join(sorted(registry)) or "empty") if valid else "absent" if registry is None else "invalid"), kind="declaration")]
    if registry is not None and not valid:
        rec.add(check, "fail", "schema-violation", "payment_handlers is not a registry of handler lists.", evidence)
    elif registry and any(registry.values()):
        rec.add(check, "pass", "declared", "{} payment handler name(s) declared.".format(len(registry)), evidence)
    else:
        rec.add(check, "unknown", "not-declared-in-profile",
                "The profile declares no handler. A checkout may still negotiate one.", evidence)


def _ap2(ctx, rec, doc, inner):
    check = "r5.ap2-capability"
    if needs_profile(ctx, rec, check, doc):
        return
    capabilities = inner.get("capabilities") if isinstance(inner.get("capabilities"), dict) else {}
    # The capability moved namespace between UCP versions; the last label is stable.
    names = sorted(n for n in capabilities if n.startswith("dev.ucp.") and n.split(".")[-1] == "ap2_mandate")
    evidence = [http_evidence(doc.response, "AP2 capability: {}".format(", ".join(names) or "not declared"), kind="declaration")]
    if names:
        rec.add(check, "pass", "declared", "The profile declares {}.".format(", ".join(names)), evidence)
    elif "ap2" in ctx.routes:
        rec.add(check, "fail", "not-declared", "AP2 was selected, but the profile does not declare its capability.", evidence)
    else:
        rec.add(check, "not-applicable", "route-not-selected", "AP2 was not selected and the profile does not declare it.", evidence)


def _challenge(ctx, rec):
    check, agreed = "r5.payment-challenge", ctx.setting("payments", "challenge_urls")
    observed, evidence, unread, nonconforming = [], [], [], []
    for url in agreed or [ctx.origin + path for path in CHALLENGE_PATHS]:
        r = ctx.get(url)
        found = classify_response(r["status"], r["headers"], r["body"])
        observed += found
        if r["status"] in (0, 429) or r["status"] >= 500:
            unread.append(url)
        elif not any(f["status"] == "valid" for f in found):
            nonconforming.append(url)
        # An unrelated 402 must not hide a valid later endpoint: keep scanning.
        if found or agreed:
            evidence.append(http_evidence(r, "HTTP {}{}".format(r["status"], "".join(
                "; {protocol} {status} ({detail})".format(**f) for f in found)), conditions={"payment_challenges": found}))
    limits = [] if agreed else ["Sampled conventional paths only; finding nothing there does not establish absence elsewhere."]
    protocols = {f["protocol"] for f in observed} & set(FIX)
    skill = FIX[protocols.pop()] if len(protocols) == 1 else None
    valid = sorted({f["protocol"] for f in observed if f["status"] == "valid"})
    malformed = [f for f in observed if f["status"] == "malformed"]

    def add(observation, code, reason, blocked_by=()):
        rec.add(check, observation, code, reason, evidence, blocked_by, limits, skill)

    if agreed and nonconforming:
        add("fail", "challenge-not-conforming", "No supported, valid challenge from {}.".format(", ".join(nonconforming)))
    elif agreed and unread:
        add("unknown", "not-observed", "{} of {} agreed resources could not be observed.".format(len(unread), len(agreed)))
    elif malformed:
        add("fail", "malformed-challenge", "A 402 response carries an invalid challenge: {}.".format(malformed[0]["detail"]))
    elif valid:
        add("pass", "valid-envelope", "A structurally valid {} challenge was observed. Payment was not attempted.".format(
            " and ".join(valid)))
    elif "http-402" in ctx.routes:
        add("blocked", "resource-not-agreed", "No supported challenge was found on conventional paths.",
            ["payments.challenge_urls in the assessment configuration"])
    elif observed:
        add("unknown", "unrecognized-402", "HTTP 402 was returned without a supported challenge: {}.".format(observed[0]["detail"]))
    elif unread:
        add("unknown", "not-observed", "{} conventional path(s) could not be observed.".format(len(unread)))
    else:
        add("not-applicable", "route-not-selected", "The http-402 route was not selected and conventional paths returned no challenge.")


def probe(ctx, rec):
    if rec.wants("r5.ucp-payment-handlers", "r5.ap2-capability"):
        doc, inner = ctx.ucp_profile()
        if rec.wants("r5.ucp-payment-handlers"):
            _handlers(ctx, rec, doc, inner)
        if rec.wants("r5.ap2-capability"):
            _ap2(ctx, rec, doc, inner)
    if rec.wants("r5.payment-challenge"):
        _challenge(ctx, rec)
