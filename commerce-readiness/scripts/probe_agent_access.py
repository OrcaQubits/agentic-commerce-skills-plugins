#!/usr/bin/env python3
"""
R1 - Fetch access.

Compares what this test environment receives with a browser user-agent string
and with the strings agent fetchers use. It is not authenticated traffic from
those providers: a site can admit a verified agent and refuse this probe, or
the reverse. Thin bodies and challenge wording are recorded as heuristics.

Blocking *training* crawlers (GPTBot, CCBot) in robots.txt is a separate policy
choice and is not assessed here.
"""
import re

from lib.probe import AGENT_UAS, BROWSER_UA, DEFAULT_TIMEOUT, looks_challenged
from lib.report import http_evidence

CHECKS = ("r1.baseline-fetch", "r1.named-ua-fetch", "r1.robots-rules")


def root_disallowed(text, token):
    """RFC 9309: merge every group for the agent, or for *; the longest match wins."""
    groups, agents, in_rules = {}, [], False
    for line in text.lstrip("\ufeff").splitlines():
        field, _, value = line.split("#")[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            agents = [] if in_rules else agents
            agents.append(value.split("/")[0].strip().lower())
            in_rules = False
            groups.setdefault(agents[-1], [])
        elif field in ("allow", "disallow"):
            in_rules = True
            for agent in agents:
                groups[agent].append((field, value))
    best = (0, "allow")
    for field, pattern in groups.get(token.lower(), groups.get("*", [])):
        anchored = pattern.endswith("$")
        expression = "".join(".*" if c == "*" else re.escape(c) for c in (pattern[:-1] if anchored else pattern)) + ("$" if anchored else "")
        if pattern and re.match(expression, "/"):
            best = max(best, (len(pattern), field), key=lambda r: (r[0], r[1] == "allow"))
    return best[1] == "disallow"


def _named_agents(ctx, rec, base, base_ok):
    if not base_ok:
        rec.add("r1.named-ua-fetch", "unknown", "no-baseline",
                "Without a served browser baseline there is nothing to compare the named user-agents with.")
        return
    served, refused, unclear, evidence = [], [], [], []
    for ua in AGENT_UAS:
        name = ua.split("/")[0]
        r = ctx.fetch(ctx.origin + "/", ua=ua)
        thin = len(base["body"]) > 5000 and len(r["body"]) < len(base["body"]) * 0.2
        if r["status"] in (401, 403):
            refused.append(name)
        elif r["status"] == 200 and not thin and not looks_challenged(r):
            served.append(name)
        else:
            unclear.append(name)
        signal = "; heuristic signal: " + ("challenge wording or status" if looks_challenged(r) else "much smaller body") \
            if name in unclear and r["status"] else ""
        evidence.append(http_evidence(r, "{}: {}{}".format(
            ua, "HTTP {}".format(r["status"]) if r["status"] else "no response: " + r["error"], signal),
            conditions={"user_agent": ua, "baseline_status": base["status"]}))
    if refused:
        rec.add("r1.named-ua-fetch", "fail", "named-agents-refused",
                "Requests from this environment were refused for {} while the browser string was served.".format(
                    ", ".join(refused)), evidence, blocks_dependents=len(refused) == len(AGENT_UAS))
    elif unclear:
        rec.add("r1.named-ua-fetch", "unknown", "heuristic-signal",
                "Responses for {} differ from the baseline in ways that do not establish a protection decision.".format(
                    ", ".join(unclear)), evidence)
    else:
        rec.add("r1.named-ua-fetch", "pass", "served-like-baseline",
                "Every named user-agent string was served like the browser baseline from this environment.", evidence)


def _robots(ctx, rec):
    r = ctx.get(ctx.origin + "/robots.txt")
    evidence = [http_evidence(r)]
    if r["status"] == 0 or r["status"] >= 500 or r["status"] == 429:
        rec.add("r1.robots-rules", "unknown", "robots-unavailable",
                "robots.txt could not be read, so the stated crawler policy is unknown.", evidence)
        return
    disallowed = []
    if r["status"] == 200 and "html" not in r["headers"].get("content-type", ""):
        disallowed = [name for name in (ua.split("/")[0] for ua in AGENT_UAS) if root_disallowed(r["body"], name)]
    if disallowed:
        rec.add("r1.robots-rules", "fail", "root-disallowed",
                "robots.txt disallows / for {}. This may be intended policy.".format(", ".join(disallowed)), evidence)
    else:
        rec.add("r1.robots-rules", "pass", "not-disallowed",
                "No robots.txt rule disallows / for the named user-agents." if r["status"] == 200 else
                "No robots.txt rules were served (HTTP {}), so nothing is disallowed.".format(r["status"]), evidence)


def probe(ctx, rec):
    if rec.wants("r1.baseline-fetch", "r1.named-ua-fetch"):
        base = ctx.get(ctx.origin + "/")
        base_ok = base["status"] == 200 and not looks_challenged(base)
        conditions = {"user_agent": BROWSER_UA, "deadline_seconds": DEFAULT_TIMEOUT}
        evidence = [http_evidence(base, conditions=conditions)]
        if base_ok:
            rec.add("r1.baseline-fetch", "pass", "served", "The browser user-agent string was served.", evidence)
        elif base["status"] == 200:
            rec.add("r1.baseline-fetch", "unknown", "heuristic-signal",
                    "HTTP 200 was returned, but wording resembles a challenge page.", evidence)
        else:
            rec.add("r1.baseline-fetch", "fail", "not-served",
                    "No HTTP 200 content within {} seconds: {}. Catalog, authorization and payment behavior remain "
                    "unobserved.".format(DEFAULT_TIMEOUT, "HTTP {}".format(base["status"]) if base["status"] else base["error"]),
                    evidence)
        if rec.wants("r1.named-ua-fetch"):
            _named_agents(ctx, rec, base, base_ok)
    if rec.wants("r1.robots-rules"):
        _robots(ctx, rec)
