#!/usr/bin/env python3
"""
R2 - Declared discovery.

Reads documents at locations their specifications define and records what they
declare. A declaration is not behavior, and one protocol's absence is not a gap
unless that route was selected.

  UCP   /.well-known/ucp               required for a UCP business; no redirect
  A2A   /.well-known/agent-card.json   one of several ways to obtain a card
  PAP   /.well-known/poppy.json        required for a PAP Company

ACP has no document here: capabilities are exchanged on checkout sessions at the
agreed API base URL, which the checkout-acp profile assesses.
"""
import re
from urllib.parse import urlparse

from lib.declared import record_document
from lib.report import http_evidence

CHECKS = ("r2.sitemap", "r2.llms-txt", "r2.ucp-profile", "r2.a2a-agent-card", "r2.pap-document")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _member(value, *keys):
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def ucp_violations(doc):
    inner = doc.get("ucp") if isinstance(doc, dict) else None
    if not isinstance(inner, dict):
        return ["the required ucp member is missing"]
    found = []
    if not (_text(inner.get("version")) and DATE.match(inner["version"])):
        found.append("ucp.version is not a dated version")
    for name in ("services", "capabilities"):
        registry = inner.get(name, {} if name == "capabilities" else None)
        if not isinstance(registry, dict):
            found.append("ucp.{} is missing or not an object".format(name))
        elif not all(isinstance(v, list) and all(isinstance(e, dict) for e in v) for v in registry.values()):
            found.append("ucp.{} entries are not lists of objects".format(name))
    if "payment_handlers" in inner and not isinstance(inner["payment_handlers"], dict):
        found.append("ucp.payment_handlers is not an object")
    elif "payment_handlers" not in inner and not found and inner["version"] >= "2026-08-25":
        found.append("ucp.payment_handlers is missing")
    return found


def card_violations(doc):
    if not isinstance(doc, dict):
        return ["the document is not an object"]
    return ([] if _text(doc.get("name")) else ["name is missing"]) + \
           ([] if isinstance(doc.get("skills"), list) else ["skills is missing"])


def pap_violations(doc, final_url):
    if not isinstance(doc, dict):
        return ["the document is not an object"]
    found, url = [], urlparse(final_url)
    organization = doc.get("organization") if isinstance(doc.get("organization"), dict) else {}
    version = doc.get("protocol_version")
    if not (isinstance(version, str) and re.match(r"^\d+\.\d+$", version)):
        found.append("protocol_version is not major.minor")
    if not _text(organization.get("name")):
        found.append("organization.name is missing")
    if str(organization.get("domain", "")).lower() != url.netloc.lower():
        found.append("organization.domain is not the serving host {}".format(url.netloc))
    if not any(isinstance(doc.get(channel), kind) for channel, kind in (("agent", dict), ("apis", list), ("web", dict))):
        found.append("none of agent, apis or web is declared")
    if url.scheme != "https" or url.path != "/.well-known/poppy.json" or url.query:
        found.append("the document was served from {}, not the HTTPS well-known path".format(final_url))
    return found


def _public_file(ctx, rec, check_id, path, valid, name):
    if not rec.wants(check_id):
        return
    r = ctx.get(ctx.origin + path)
    evidence = [http_evidence(r)]
    if r["status"] in (0, 401, 403, 429) or r["status"] >= 500:
        rec.add(check_id, "unknown", "not-observed", "{} could not be read.".format(path), evidence)
    elif r["status"] == 200 and valid(r):
        rec.add(check_id, "pass", "served", "{} serves {}.".format(path, name), evidence)
    else:
        rec.add(check_id, "fail", "not-served", "{} does not serve {} (HTTP {}).".format(path, name, r["status"]), evidence)


def probe(ctx, rec):
    _public_file(ctx, rec, "r2.sitemap", "/sitemap.xml",
                 lambda r: "<urlset" in r["body"] or "<sitemapindex" in r["body"], "a sitemap")
    _public_file(ctx, rec, "r2.llms-txt", "/llms.txt",
                 lambda r: len(r["body"].strip()) > 40 and "html" not in r["headers"].get("content-type", "")
                 and not r["body"].lstrip().startswith("<"), "a text document")
    if rec.wants("r2.ucp-profile"):
        record_document(ctx, rec, "r2.ucp-profile", ctx.ucp_profile()[0], ucp_violations, "UCP profile",
                        version=lambda value: _member(value, "ucp", "version"))
    if rec.wants("r2.a2a-agent-card"):
        record_document(ctx, rec, "r2.a2a-agent-card", ctx.document(ctx.origin + "/.well-known/agent-card.json"),
                        card_violations, "A2A agent card")
    if rec.wants("r2.pap-document"):
        doc = ctx.document(ctx.origin + "/.well-known/poppy.json")
        record_document(ctx, rec, "r2.pap-document", doc,
                        lambda value: pap_violations(value, doc.response["url"]), "poppy.json",
                        version=lambda value: _member(value, "protocol_version"))
