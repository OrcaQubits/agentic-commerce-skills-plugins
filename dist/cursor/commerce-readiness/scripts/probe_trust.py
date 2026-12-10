#!/usr/bin/env python3
"""
R6 - Trust and access signals.

Transport headers, identity metadata and published keys. The authorization
server is resolved from the configuration or from what the target advertises;
the merchant origin is only its default when UCP's discovery rule says so.
Published keys never show that a signature is produced or verified.

The malformed-checkout test is an active operation and lives with the other
checkout requests in probe_transact.py.
"""
import re
from urllib.parse import urlparse

from lib.declared import needs_profile
from lib.probe import is_web_url
from lib.report import http_evidence

CHECKS = ("r6.https-redirect", "r6.hsts", "r6.identity-metadata", "r6.ucp-signing-keys")
PRIVATE_JWK = ("d", "p", "q", "dp", "dq", "qi", "oth", "k")
REQUIRED_JWK = {"EC": ("crv", "x", "y"), "OKP": ("crv", "x")}
CURVE_ALG = {"P-256": "ES256", "P-384": "ES384", "Ed25519": "EdDSA"}


def _redirect(ctx, rec):
    check, origin = "r6.https-redirect", urlparse(ctx.origin)
    if origin.port not in (None, 443, 80):
        rec.add(check, "not-applicable", "non-default-port",
                "The target uses port {}, so there is no paired plain HTTP listener to test.".format(origin.port))
        return
    r = ctx.fetch("http://{}/".format(origin.hostname), follow_redirects=False)
    evidence, redirected = [http_evidence(r)], 300 <= r["status"] < 400
    if redirected and r["headers"].get("location", "").startswith("https://"):
        rec.add(check, "pass", "redirected", "Plain HTTP is redirected to HTTPS.", evidence)
    elif redirected or r["status"] == 200:
        rec.add(check, "fail", "served-over-http",
                "Plain HTTP returned HTTP {} without a redirect to HTTPS.".format(r["status"]), evidence)
    else:
        rec.add(check, "unknown", "not-observed", "Plain HTTP neither served content nor redirected.", evidence)


def _hsts(ctx, rec):
    check, r = "r6.hsts", ctx.get(ctx.origin + "/")
    value = r["headers"].get("strict-transport-security")
    evidence = [http_evidence(r, "strict-transport-security: {}".format(value or "absent"))]
    if r["status"] == 0:
        rec.add(check, "unknown", "not-observed", "The origin did not answer.", evidence)
    elif not r["url"].startswith("https://"):
        rec.add(check, "fail", "not-https", "The origin is served over plain HTTP.", evidence)
    elif re.search(r"(?i)(?:^|;)\s*max-age\s*=\s*\"?0*[1-9]", value or ""):
        rec.add(check, "pass", "header-present", "The header is present with a positive max-age.", evidence)
    else:
        rec.add(check, "fail", "not-enabled" if value else "header-absent",
                "The header {}.".format("does not enable HSTS" if value else "is absent"), evidence)


def metadata_url(issuer, name="oauth-authorization-server"):
    """RFC 8414 section 3.1: insert the well-known segment before the issuer path."""
    p = urlparse(issuer)
    return "{}://{}/.well-known/{}{}".format(p.scheme, p.netloc, name, p.path.rstrip("/"))


def _document_evidence(doc):
    return http_evidence(doc.response, kind="declaration" if doc.state == "ok" else "observation")


def _issuer(ctx, evidence):
    """(issuer, how it was found), or (None, result) with a (observation, code, reason, blocked_by) result."""
    configured = ctx.setting("identity", "issuer")
    if configured:
        return configured, "configured"
    ask = ["identity.issuer in the assessment configuration"]
    doc = ctx.document(ctx.origin + "/.well-known/oauth-protected-resource")
    evidence.append(_document_evidence(doc))
    if doc.state == "malformed":
        return None, ("fail", "malformed-document", "The protected resource metadata is not valid JSON.", [])
    if doc.state not in ("ok", "absent"):
        return None, ("unknown", "not-observed", "The protected resource metadata could not be read ({}).".format(doc.detail), [])
    servers = doc.value.get("authorization_servers") if isinstance(doc.value, dict) else None
    if isinstance(servers, list) and len(servers) > 1:
        return None, ("blocked", "issuer-not-selected", "Several authorization servers are advertised.", ask)
    if isinstance(servers, list) and servers:
        if is_web_url(servers[0]):
            return servers[0], "advertised"
        return None, ("fail", "invalid-issuer", "The advertised authorization server is not a valid URL.", [])
    capabilities = ctx.ucp_profile()[1].get("capabilities")
    if doc.state == "absent" and isinstance(capabilities, dict) and "dev.ucp.common.identity_linking" in capabilities:
        return ctx.origin, "UCP default for a single-host deployment"
    if "identity" in ctx.routes:
        return None, ("blocked", "issuer-not-agreed", "No authorization server is configured or advertised.", ask)
    return None, ("not-applicable", "route-not-selected",
                  "Account access was not selected and no authorization server is advertised.", [])


def _identity(ctx, rec):
    evidence = []
    issuer, how = _issuer(ctx, evidence)

    def add(observation, code, reason, blocked_by=()):
        rec.add("r6.identity-metadata", observation, code, reason, evidence, blocked_by)

    if issuer is None:
        add(*how)
        return
    doc = ctx.document(metadata_url(issuer))
    evidence.append(_document_evidence(doc))
    if doc.response["status"] == 404:  # UCP: only a 404 permits the OpenID Connect fallback
        doc = ctx.document(issuer.rstrip("/") + "/.well-known/openid-configuration")
        evidence.append(_document_evidence(doc))
    if doc.state in ("unreachable", "refused", "redirect", "unsupported"):
        add("unknown", "not-observed", "Metadata for the issuer ({}) could not be read ({}).".format(how, doc.detail))
    elif doc.state != "ok" or not isinstance(doc.value, dict):
        add("fail", "metadata-missing", "The issuer ({}) publishes no usable metadata.".format(how))
    elif doc.value.get("issuer") != issuer:
        add("fail", "issuer-mismatch", "Metadata names issuer {!r}, not {!r}.".format(doc.value.get("issuer"), issuer))
    elif not isinstance(doc.value.get("token_endpoint"), str):
        add("fail", "token-endpoint-missing", "Metadata names no token endpoint.")
    else:
        add("pass", "metadata-published", "The issuer ({}) publishes matching metadata.".format(how))


def key_problems(keys):
    if not isinstance(keys, list):
        return ["keys is not an array"]
    found = []
    for index, key in enumerate(keys):
        if not isinstance(key, dict):
            found.append("keys[{}] is not an object".format(index))
            continue
        private = [m for m in PRIVATE_JWK if m in key]
        if private:
            found.append("keys[{}] exposes private key members ({}); rotate this key".format(index, ", ".join(private)))
        kty, crv, alg = (key.get(m) if isinstance(key.get(m), str) else None for m in ("kty", "crv", "alg"))
        missing = [m for m in ("kid", "kty") + REQUIRED_JWK.get(kty, ()) if not isinstance(key.get(m), str)]
        if missing:
            found.append("keys[{}] lacks {}".format(index, ", ".join(missing)))
        if crv in CURVE_ALG and "alg" in key and alg != CURVE_ALG[crv]:
            found.append("keys[{}] pairs {} with the wrong alg".format(index, crv))
    return found


def _keys(ctx, rec):
    check, doc = "r6.ucp-signing-keys", ctx.ucp_profile()[0]
    if needs_profile(ctx, rec, check, doc):
        return
    keys = doc.value.get("keys")  # top level, beside the ucp member
    summary = "{} entries".format(len(keys)) if isinstance(keys, list) else "absent" if keys is None else "invalid"
    evidence = [http_evidence(doc.response, "top-level keys: " + summary, kind="declaration")]
    if keys is None or keys == []:
        rec.add(check, "unknown", "optional-keys-absent", "The profile publishes no keys. UCP requires them only when the "
                "business signs messages, which this probe cannot see.", evidence)
        return
    problems = key_problems(keys)
    if problems:
        rec.add(check, "fail", "invalid-keys", "; ".join(problems[:4]) + ".", evidence)
    else:
        rec.add(check, "pass", "public-keys-published", "{} public key(s) published.".format(len(keys)), evidence)


def probe(ctx, rec):
    for check, run in zip(CHECKS, (_redirect, _hsts, _identity, _keys)):
        if rec.wants(check):
            run(ctx, rec)
