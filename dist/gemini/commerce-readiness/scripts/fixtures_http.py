"""Offline transport for the readiness tests. Records exact methods and bodies."""
import hashlib
import json

from lib.probe import no_response
from readiness_audit import assess
from lib.request_policy import RequestPolicy

SITE = "https://shop.example"


def reply(status=200, body="", ctype="text/plain", headers=None, url=None):
    if not isinstance(body, str):
        body, ctype = json.dumps(body), "application/json"
    raw = body.encode("utf-8")
    return {"status": status, "headers": dict({"content-type": ctype}, **(headers or {})), "body": body, "url": url,
            "error": None, "timed_out": False, "truncated": False, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


HOME = reply(body="<!doctype html><title>Shop</title>" + "word " * 2000, ctype="text/html",
             headers={"strict-transport-security": "max-age=31536000"})
TIMEOUT = object()


class FakeSite:
    """routes: path or URL -> reply, TIMEOUT, or function(request) -> reply. Unknown paths answer 404."""

    def __init__(self, routes=None, home=HOME):
        self.routes = dict({"/": home}, **(routes or {}))
        self.calls = []

    def __call__(self, url, method="GET", headers=None, body=None, ua=None, follow_redirects=True, policy=None):
        self.calls.append({"method": method, "url": url, "body": body, "headers": headers or {}, "ua": ua})
        path = url[len(SITE):] if url.startswith(SITE + "/") else url
        answer = self.routes.get("{} {}".format(method, path), self.routes.get(path, reply(404, "not found")))
        answer = answer(self.calls[-1]) if callable(answer) else answer
        return no_response(url, "timed out", True) if answer is TIMEOUT else dict(answer, url=answer["url"] or url)

    def writes(self):
        """Every request that is neither a bodiless read nor MCP tools/list."""
        return [c for c in self.calls if not (c["method"] in ("GET", "HEAD", "OPTIONS") and c["body"] is None)
                and '"method": "tools/list"' not in (c["body"] or "")]


def run(routes=None, profile="public-survey", home=HOME, active=(), targets=(), **kwargs):
    """(findings by check id, report, site)"""
    site = FakeSite(routes, home)
    report = assess(SITE, profile, policy=RequestPolicy(active, targets), transport=site, **kwargs)
    return {f["check_id"]: f for f in report["findings"]}, report, site


def page(*jsonld, **kwargs):
    blocks = "".join('<script type="application/ld+json">{}</script>'.format(
        b if isinstance(b, str) else json.dumps(b)) for b in jsonld)
    return reply(body="<!doctype html><body>{}</body>".format(blocks), ctype="text/html", **kwargs)
