"""
Shared HTTP and document helpers for the readiness probes.

Design constraints (deliberate):
- Python 3.8+ standard library ONLY - no pip installs, works on a fresh
  Windows/macOS/Linux machine.
- Every network call is bounded (timeout, size cap). A network failure is a
  returned observation; a policy refusal raises, because it is a probe defect.
- Helpers return what the wire said. Interpretation happens in the probes and
  each conclusion cites the response it came from.
"""

import gzip
import hashlib
import http.client
import io
import json
import re
import socket
import ssl
import sys
import threading
import time
import zlib
from html.parser import HTMLParser
from urllib.parse import quote, urlparse, urljoin
from urllib.request import (Request, build_opener, getproxies, HTTPHandler,
                            HTTPRedirectHandler, HTTPSHandler)
from urllib.error import HTTPError, URLError

from .request_policy import AddressRefused, RequestPolicy, RequestRefused, SAFE_METHODS

DEFAULT_TIMEOUT = 12          # seconds per request
MAX_BODY = 2 * 1024 * 1024    # read at most 2 MB - commerce PDPs are heavy,
                              # and JSON-LD often sits at the end of the page
MAX_RETRY_AFTER = 10          # honor one short Retry-After on a read

# User-agent strings compared with the browser baseline. Sending a string does
# not make this traffic authenticated traffic from the named provider.
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
AGENT_UAS = [
    "ChatGPT-User/1.0",
    "Claude-User/1.0",
    "PerplexityBot/1.0",
    "OAI-SearchBot/1.0",
]

# Interstitials say little else. Ordinary shops embed captcha scripts, so a
# marker counts only on a page with almost no readable text.
CHALLENGE_MARKERS = re.compile(
    r"just a moment|cf-browser-verification|captcha|attention required"
    r"|enable javascript to continue|checking your browser",
    re.IGNORECASE,
)
INTERSTITIAL_TEXT = 1500  # characters


class _Deadline:
    """Ends a whole exchange, however slowly the server keeps sending."""

    def __init__(self, seconds):
        self.expired, self.socket = False, None
        self.timer = threading.Timer(seconds, self._end)
        self.timer.daemon = True
        self.timer.start()

    def _end(self):
        self.expired = True
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except (AttributeError, OSError, ValueError):
            pass


def _connection(base, policy, deadline):
    proxies = {urlparse(v if "://" in v else "//" + v).hostname for k, v in getproxies().items() if k != "no"}

    class Connection(base):
        def connect(self):
            super().connect()
            deadline.socket = self.sock
            if self.host in proxies:
                return  # the peer is the proxy; the proxy reaches the target
            # The name was checked before connecting; checking the peer as well
            # stops a DNS answer that changed in between.
            try:
                policy.check_peer(self.sock.getpeername()[0])
            except RequestRefused:
                self.close()
                raise
    return Connection


class _Http(HTTPHandler):
    def __init__(self, policy, deadline):
        super().__init__()
        self.connection = _connection(http.client.HTTPConnection, policy, deadline)

    def http_open(self, req):
        return self.do_open(self.connection, req)


class _Https(HTTPSHandler):
    def __init__(self, policy, deadline, context):
        super().__init__(context=context)
        self.connection = _connection(http.client.HTTPSConnection, policy, deadline)
        self.tls = context

    def https_open(self, req):
        return self.do_open(self.connection, req, context=self.tls)


class _Redirects(HTTPRedirectHandler):
    def __init__(self, policy, follow):
        self.policy, self.follow = policy, follow

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.follow:
            return None
        self.policy.check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, method="GET", headers=None, body=None, ua=BROWSER_UA,
          timeout=DEFAULT_TIMEOUT, follow_redirects=True, policy=None):
    """One bounded HTTP request. Network failures are returned, not raised.

    Returns a dict:
      status: int (0 on network failure)     error: str | None
      headers: dict[str, str] (lower-cased)  timed_out: bool
      body: str (decoded, at most MAX_BODY)  truncated: bool
      url: str (final URL after redirects)   sha256, bytes: of the decoded body
    """
    policy = policy or RequestPolicy()
    req_headers = {"User-Agent": ua, "Accept": "*/*",
                   "Accept-Encoding": "gzip, deflate"}
    req_headers.update(headers or {})
    data = None
    if body is not None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        req_headers.setdefault("Content-Type", "application/json")

    deadline = _Deadline(timeout * 2)
    handlers = [_Redirects(policy, follow_redirects and method in SAFE_METHODS), _Http(policy, deadline),
                _Https(policy, deadline, ssl.create_default_context())]
    try:
        req = Request(_ascii_url(url), data=data, headers=req_headers, method=method)
        try:
            resp = build_opener(*handlers).open(req, timeout=timeout)
        except HTTPError as e:
            resp = e
        with resp:
            streaming = "text/event-stream" in (resp.headers.get("Content-Type") or "").lower()
            raw = _read(resp, streaming)
            if deadline.expired and not (streaming and raw):
                return no_response(url, "timed out: no complete response in {} seconds".format(timeout * 2), True)
            # Repeated fields are one list (RFC 9110 5.2), such as two challenges.
            headers = {}
            for k, v in resp.headers.items():
                headers[k.lower()] = headers[k.lower()] + ", " + v if k.lower() in headers else v
            return _response(resp.status if hasattr(resp, "status") else resp.code, headers,
                             raw, resp.headers.get("Content-Encoding"), resp.geturl() or url)
    except RequestRefused:
        raise
    except (URLError, socket.timeout, ssl.SSLError, http.client.HTTPException,
            ConnectionError, OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, RequestRefused):
            raise reason
        timed_out = deadline.expired or isinstance(reason, socket.timeout) or "timed out" in str(reason)
        if deadline.expired:
            reason = "timed out: no complete response in {} seconds".format(timeout * 2)
        return no_response(url, str(reason) or repr(reason), timed_out)
    finally:
        deadline.timer.cancel()


def _ascii_url(url):
    """Percent-encode a path or query that contains other characters."""
    if url.isascii():
        return url
    p = urlparse(url)
    return p._replace(path=quote(p.path, safe="/%:@!$&'()*+,;=~"), query=quote(p.query, safe="/%:@!$&'()*+,;=~?"), fragment="").geturl()


def no_response(url, error, timed_out=False):
    return {"status": 0, "headers": {}, "body": "", "url": url, "error": error,
            "timed_out": timed_out, "truncated": False, "sha256": None, "bytes": 0}


def _read(resp, streaming):
    """Read at most MAX_BODY + 1 bytes. An event stream may stay open after its
    answer, so reading stops there, and a timeout keeps what already arrived."""
    body, event, scanned = bytearray(), 0, 0
    while len(body) <= MAX_BODY:
        try:
            chunk = resp.read1(65536)
        except (OSError, http.client.HTTPException):
            if streaming and body:
                break
            raise
        if not chunk:
            break
        body += chunk.replace(b"\r", b"") if streaming else chunk
        while streaming:
            end = body.find(b"\n\n", max(event, scanned - 1))
            if end < 0:
                scanned = len(body)
                break
            if any(word in body[event:end] for word in (b'"result"', b'"error"')):
                return bytes(body)
            event = scanned = end + 2
    return bytes(body)


def _response(status, headers, raw, encoding, url):
    decoded = _decode(raw[:MAX_BODY], encoding)
    return {"status": status, "headers": headers, "url": url, "error": None, "timed_out": False,
            "truncated": len(raw) > MAX_BODY or len(decoded) > MAX_BODY,
            "body": decoded[:MAX_BODY].decode("utf-8", errors="replace"),
            "sha256": hashlib.sha256(decoded).hexdigest(), "bytes": len(decoded)}


def _decode(raw, encoding):
    enc = (encoding or "").lower()
    try:
        if "gzip" in enc:
            return gzip.GzipFile(fileobj=io.BytesIO(raw)).read(MAX_BODY + 1)
        if "deflate" in enc:
            return zlib.decompressobj().decompress(raw, MAX_BODY + 1)
    except (OSError, EOFError, zlib.error):
        pass
    return raw


class Context:
    """One assessment's target, agreed configuration, policy and request log.

    Every probe request goes through here, so the policy cannot be bypassed and
    tests can replace `transport` to record exact methods and bodies.
    """

    def __init__(self, origin, host, config=None, policy=None, routes=(), transport=fetch):
        self.origin, self.host = origin, host
        self.config = config or {}
        self.policy = policy or RequestPolicy()
        self.routes = frozenset(routes)
        self.transport = transport
        self.requests = []
        self._cache, self._locks, self._lock = {}, {}, threading.Lock()

    def setting(self, section, key, default=None):
        return (self.config.get(section) or {}).get(key, default)

    def fetch(self, url, method="GET", headers=None, body=None, ua=BROWSER_UA,
              follow_redirects=True, operation=None):
        try:
            return self._fetch(url, method, headers, body, ua, follow_redirects, operation)
        except AddressRefused as e:
            # The target pointed at an address this assessment must not contact.
            # That leaves one URL unobserved; other refusals are probe defects.
            return no_response(url, "not contacted: {}".format(e))

    def _fetch(self, url, method, headers, body, ua, follow_redirects, operation):
        kind = self.policy.check(method, url, body, operation)

        def send():
            with self._lock:
                self.requests.append({"method": method, "url": url, "kind": kind, "operation": operation})
            return self.transport(url, method=method, headers=headers, body=body, ua=ua,
                                  follow_redirects=follow_redirects, policy=self.policy)

        resp = send()
        wait = resp["headers"].get("retry-after", "") if resp["status"] == 429 and method in SAFE_METHODS else ""
        if wait.isdigit() and int(wait) <= MAX_RETRY_AFTER:
            time.sleep(int(wait))
            resp = send()
        return resp

    def get(self, url, accept=None, follow_redirects=True):
        """GET with a per-assessment cache, so groups share one observation."""
        key = (url, accept, follow_redirects)
        with self._lock:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            if key not in self._cache:
                self._cache[key] = self.fetch(url, headers={"Accept": accept} if accept else None,
                                              follow_redirects=follow_redirects)
            return self._cache[key]

    def document(self, url, follow_redirects=True):
        return read_document(self.get(url, "application/json", follow_redirects))

    def ucp_profile(self):
        """(Document, ucp member). UCP profile endpoints must not redirect."""
        doc = self.document(self.origin + "/.well-known/ucp", follow_redirects=False)
        inner = doc.value.get("ucp") if isinstance(doc.value, dict) else None
        return doc, inner if isinstance(inner, dict) else {}


class Document:
    """A fetched JSON document and whether the response can settle a criterion.

    state: ok | absent | malformed | redirect | refused | unreachable | unsupported
    """

    def __init__(self, state, response, value=None, detail=""):
        self.state, self.response, self.value, self.detail = state, response, value, detail


def read_document(resp):
    status, ctype = resp["status"], resp["headers"].get("content-type", "").lower()
    if status == 0:
        return Document("unreachable", resp, detail="no response: {}".format(resp["error"]))
    if 300 <= status < 400:
        return Document("redirect", resp, detail="HTTP {} redirect".format(status))
    if status in (404, 410):
        return Document("absent", resp, detail="HTTP {}".format(status))
    if status in (401, 403, 429):
        return Document("refused", resp, detail="HTTP {}".format(status))
    if status != 200:
        return Document("unreachable", resp, detail="HTTP {}".format(status))
    text = resp["body"].lstrip("\ufeff \t\r\n")
    if "html" in ctype or text[:1] == "<":
        # SPA catch-alls answer every unknown path with the site's page.
        return Document("absent", resp, detail="HTTP 200 web page, not a JSON document")
    if resp["truncated"]:
        return Document("unsupported", resp, detail="document exceeds the {} byte inspection limit".format(MAX_BODY))
    try:
        return Document("ok", resp, json.loads(text))
    except ValueError as e:
        if "json" in ctype or text[:1] in ("{", "["):
            return Document("malformed", resp, detail="invalid JSON: {}".format(e))
        return Document("absent", resp, detail="HTTP 200 but not a JSON document")
    except RecursionError:
        return Document("unsupported", resp, detail="document nesting exceeds the parser limit")


def origin_of(url):
    """Normalize user input to (origin, host). Accepts bare hosts."""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    p = urlparse(url)
    return "{}://{}".format(p.scheme, p.netloc.lower()), p.netloc.lower()


def is_web_url(value):
    """A usable http(s) URL. Site documents can contain anything, such as https://[bad."""
    try:
        p = urlparse(value)
        return p.scheme in ("http", "https") and bool(p.hostname) and (p.port or 1) > 0 and not re.search(r"\s", value)
    except (ValueError, TypeError, AttributeError):
        return False


class _TextCounter(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden, self.count = 0, 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style", "noscript")

    def handle_endtag(self, tag):
        self.hidden = max(0, self.hidden - (tag in ("script", "style", "noscript")))

    def handle_data(self, data):
        if not self.hidden:
            self.count += len(" ".join(data.split()))


def _readable_text(html, enough):
    """Characters of readable text, counted only until there is enough."""
    counter = _TextCounter()
    for start in range(0, len(html), 16384):
        counter.feed(html[start:start + 16384])
        if counter.count >= enough:
            break
    return counter.count


def looks_challenged(resp):
    """Heuristic: the response resembles a bot-challenge interstitial."""
    if resp["status"] in (403, 429, 503):
        return True
    return bool(CHALLENGE_MARKERS.search(resp["body"][:20000])) and \
        _readable_text(resp["body"], INTERSTITIAL_TEXT) < INTERSTITIAL_TEXT


def surface_answers(resp):
    """Does an API surface genuinely answer here - as opposed to a SPA
    catch-all serving 200 text/html for every unknown path?

    Network-dead and 404 are clear No. A 200 whose content-type is HTML is
    treated as No for *API* surfaces: real checkout/tool endpoints answer
    with JSON, an error object, or at minimum a non-HTML 4xx. A 3xx is
    also No: a "307 Redirecting..." on an API path is a router fallback.
    """
    if resp["status"] in (0, 404) or 300 <= resp["status"] < 400:
        return False
    ct = resp["headers"].get("content-type", "")
    if resp["status"] == 200 and "text/html" in ct:
        return False
    return True


CANARY_PATH = "/__readiness_canary_404__"


def distinct_surface(resp, baseline):
    """surface_answers + must be distinguishable from the catch-all.

    SPA servers and nginx catch-alls answer *every* unknown path the same way
    (200 index.html, 405 on OPTIONS, a 307 to a router). A response proves a
    distinct surface only when it differs from that baseline in status, or
    carries API-shaped signals the baseline lacks.
    """
    if not surface_answers(resp):
        return False
    if resp["status"] != baseline["status"]:
        return True
    if resp["headers"].get("allow") and not baseline["headers"].get("allow"):
        return True
    ct = resp["headers"].get("content-type", "")
    bct = baseline["headers"].get("content-type", "")
    return "json" in ct and "json" not in bct


def describe(resp, max_len=160):
    """One-line description of a response. Body text is quoted site content."""
    if resp["error"]:
        return "no response: {}".format(resp["error"][:max_len])
    ct = resp["headers"].get("content-type", "-")
    frag = re.sub(r"\s+", " ", resp["body"][:max_len]).strip()
    return "HTTP {} ct={} body[:{}]={!r}".format(
        resp["status"], ct.split(";")[0], max_len, frag)


class _JsonLdParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._buf = None
        self.blocks = []
        self.og_type = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and (a.get("type") or "").split(";")[0].strip().lower() == "application/ld+json":
            self._buf = []
        elif tag == "meta" and (a.get("property") or "").lower() == "og:type":
            self.og_type = (a.get("content") or "").lower()

    def handle_endtag(self, tag):
        if tag == "script" and self._buf is not None:
            self.blocks.append("".join(self._buf))
            self._buf = None

    def handle_data(self, data):
        if self._buf is not None:
            self._buf.append(data)


class PageMarkup:
    """JSON-LD found in one HTML document, with invalid blocks kept visible."""

    def __init__(self, html):
        parser = _JsonLdParser()
        parser.feed(html)
        self.og_type = parser.og_type
        self.objects, self.malformed = [], 0
        for block in parser.blocks:
            try:
                data = json.loads(block)
            except (ValueError, RecursionError):
                self.malformed += 1
                continue
            for item in as_list(data):
                self._collect(item)

    def _collect(self, item, depth=0):
        """Keep an object, its @graph and the main entity a page object wraps."""
        if isinstance(item, dict) and depth < 5:
            self.objects.append(item)
            for key in ("@graph", "mainEntity"):
                for child in as_list(item.get(key)):
                    self._collect(child, depth + 1)


def extract_jsonld(html):
    """All parsed JSON-LD objects, with @graph arrays and lists flattened."""
    return PageMarkup(html).objects


def as_list(x):
    return x if isinstance(x, list) else [x] if x is not None else []


def schema_types(obj):
    """schema.org type names without a vocabulary prefix."""
    return {re.split(r"[/:#]", t)[-1] for t in as_list(obj.get("@type")) if isinstance(t, str)}


def ucp_endpoints(profile):
    """Transport → endpoint map from a UCP profile's `services`.

    Handles both shapes seen in the wild:
      canonical:  services: {"dev.ucp.shopping": [{transport, endpoint, ...}]}
      simplified: services: {"rest": {"endpoint": ...}, "mcp": {...}}
    """
    out = {}
    services = (profile or {}).get("services") or {}
    if not isinstance(services, dict):
        return out
    for key, val in services.items():
        if isinstance(val, dict) and "endpoint" in val:
            out.setdefault(key.lower(), val["endpoint"])
        elif isinstance(val, list):
            for binding in val:
                if isinstance(binding, dict) and binding.get("endpoint"):
                    t = str(binding.get("transport", "")).lower()
                    if t:
                        out.setdefault(t, binding["endpoint"])
    return {t: e for t, e in out.items() if is_web_url(e)}


PRODUCT_LOC = re.compile(r"<loc>\s*([^<\s]+/(?:products?|p|item)/[^<\s]+)\s*</loc>", re.I)
SITEMAP_LOC = re.compile(r"<loc>\s*([^<\s]+\.xml[^<\s]*)\s*</loc>", re.I)


def find_product_urls(ctx, limit=3):
    """Product-like URLs from the sitemap, by path pattern.

    Only a heuristic: an empty list says nothing about what the site sells.
    Follows one level of sitemap index and stays on the target's host family.
    """
    own = (urlparse(ctx.origin).hostname or "").lower()
    own = own[4:] if own.startswith("www.") else own

    def local(locations):
        out = []
        for u in locations:  # sitemap <loc> values are XML-escaped
            u = u.replace("&amp;", "&").replace("&#38;", "&")
            if not is_web_url(u):
                continue
            host = (urlparse(u).hostname or "").lower()
            if host == own or host.endswith("." + own):
                out.append(u)
        return out

    sm = ctx.get(urljoin(ctx.origin, "/sitemap.xml"))
    if sm["status"] != 200:
        return []
    found = local(PRODUCT_LOC.findall(sm["body"]))
    for child in [] if found else local(SITEMAP_LOC.findall(sm["body"]))[:5]:
        found = local(PRODUCT_LOC.findall(ctx.get(child)["body"]))
        if found:
            break
    return list(dict.fromkeys(found))[:limit]


def force_utf8_stdout():
    """Windows consoles default to cp1252; probe evidence is UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
