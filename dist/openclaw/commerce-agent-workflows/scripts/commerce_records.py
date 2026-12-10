#!/usr/bin/env python3
"""Create, check and render the working records that the skills produce.

    python commerce_records.py types
    python commerce_records.py new mission-record > mission.json
    python commerce_records.py check mission.json
    python commerce_records.py render mission.json > mission.md

`check` applies the record's schema and the rules that can be decided by
computation: totals against limits, approvals against exact changes, exclusions
against distribution, displayed values against their source. It reads the file
only. A clean result means the record is consistent, not that its facts are true.
Exit codes: 0 consistent (warnings allowed), 1 problems found, 2 unreadable.
"""
import argparse
import codecs
import datetime
import json
import re
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jsonschema_lite import errors  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "commerce-agent-workflows/"
SCHEMAS = json.loads((ROOT / "references/schemas/records.schema.json").read_text(encoding="utf-8"))
UNKNOWN = re.compile(r"(?i)\b(not|no|unknown|unavailable|unconfirmed|missing)\b|n't\b|n\u2019t\b")
NOBODY = re.compile(r"(?i)^(nothing|none|nobody|no one|not|n/?a|unknown|tbd|to be)\b")
ABSENT = re.compile(r"(?i)^(no|not|none|nothing|nobody|never|without|n/?a|unknown|tbd)\b")
# Instructions and host hooks advise the agent; they do not stop it. A hook in a shop platform is code and does.
ADVICE = re.compile(r"(?i)\b(prompt|instruction|skill)s?\b|\b(claude|codex|cursor|gemini|agent|advisory|\w*tooluse)\b[\w ]*\bhooks?\b")
SYSTEM = re.compile(r"(?i)\b(application|app|backend|server|service|system|api|database|gateway|platform|host|checkout|middleware)s?\b")
NOTICE = "Fictional example. Replace every value."
SOFTWARE = {"agent", "assistant", "model", "ai", "bot", "chatbot", "llm"}
AROUND = {"the", "a", "an", "my", "our", "ai", "llm", "software", "autonomous", "buyer", "user", "automated", "shopping", "commerce", "personal"}


class Findings:
    def __init__(self):
        self.problems, self.warnings = [], []

    def need(self, condition, message):
        if not condition:
            self.problems.append(message)

    def warn(self, condition, message):
        if not condition:
            self.warnings.append(message)


def amount(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def is_software(name):
    text = re.sub(r"['\u2019]s\b|\([^)]*\)|\bv?\d[\d.]*\b", " ", (name or "").lower())  # "the buyer's agent v2 (AI)"
    words = re.findall(r"[a-z]+", text)
    return bool(words) and words[-1] in SOFTWARE and set(words[:-1]) <= AROUND


def person(name):
    """Somebody is named, and it is not the agent itself. A support agent is a person."""
    return bool(re.search(r"\w", name or "")) and not is_software(name) and not NOBODY.match(name.strip())


def settled(text):
    """A rule or answer is given, not postponed."""
    return bool((text or "").strip()) and not re.match(r"(?i)^(tbd|to be|unknown|n/?a|none|nothing)\b", text.strip())


def is_money(value):
    return (isinstance(value, dict) and set(value) == {"amount", "currency"} and isinstance(value["currency"], str)
            and isinstance(value["amount"], str) and amount(value["amount"]) is not None)


def same_value(a, b):
    """Typed equality at any depth. Only money is normalized: 90 USD is 90.00 USD, but SKU "00123" is not 123."""
    if is_money(a) and is_money(b):
        return amount(a["amount"]) == amount(b["amount"]) and a["currency"].upper() == b["currency"].upper()
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_value(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(same_value, a, b))
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    number = (int, float)
    return a == b and (type(a) is type(b) or isinstance(a, number) and isinstance(b, number))


def said(value):
    return "{amount} {currency}".format(**value) if is_money(value) else repr(value)


def enforcement(text):
    """Does the text name a system that stops the action? True, False, or None when that is not clear."""
    text = re.sub(r"(?i)system (?:prompt|instruction|message)", "prompt", text or "")  # a system prompt is not a system
    if not person(text) or ABSENT.match(text.strip()):
        return False
    advice, system = ADVICE.search(text), SYSTEM.search(text)
    return None if advice and system or not (advice or system) else bool(system)


def enforced(f, name, text):
    verdict = enforcement(text)
    f.need(verdict is not False, name + "enforcement must be in an application or backend")
    f.warn(verdict is not None, name + "{!r} does not clearly name the system that enforces this".format(text))


def agree(f, rows, key, value, message):
    """Rows about the same thing must say the same about it."""
    seen = {}
    for row in rows:
        seen.setdefault(" ".join(str(row[key]).lower().split()), set()).add(str(value(row)))
    for name, values in seen.items():
        f.need(len(values) == 1, message.format(name, " and ".join(sorted(values))))


INSTANT = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d)(:\d\d)?(\.\d+)?(Z|[+-]\d\d:\d\d)")
INSTANT_HELP = "a time with a timezone, such as 2026-12-10T18:00:00Z"


def when(value):
    """A comparable instant as (second, fraction), or None.

    A time without a timezone is not an instant, so nothing is assumed. The fraction is
    kept apart because datetime holds six digits and systems write more.
    """
    found = INSTANT.fullmatch(str(value))
    try:
        return (datetime.datetime.fromisoformat(found[1] + (found[2] or ":00") + found[4].replace("Z", "+00:00")),
                Decimal("0" + (found[3] or ".0"))) if found and (found[2] or not found[3]) else None
    except ValueError:
        return None


def day(value):
    """A calendar date, alone or at the start of an instant."""
    try:
        return datetime.date.fromisoformat(value) if len(value or "") == 10 else when(value)
    except ValueError:
        return None


# ---------------------------------------------------------------- rules per record type
def evidence_ledger(d, f):
    facts, about = {fact["id"]: fact for fact in d["facts"]}, {}
    f.need(len(facts) == len(d["facts"]), "two facts have the same id")
    for fact in d["facts"]:
        name = "{} {}".format(fact["subject"], fact["attribute"])
        about.setdefault((fact["subject"], fact["attribute"]), []).append(fact)
        if fact["label"] in ("supplied", "retrieved"):
            f.need((fact["source"] or "").strip() and (fact["recorded_at"] or "").strip(), name + ": a {} fact needs a source and time".format(fact["label"]))
            f.warn(not fact["recorded_at"] or day(fact["recorded_at"]), name + ": {!r} does not show how current this is; record a date".format(fact["recorded_at"]))
            f.need(fact["value"] is not None, name + ": a {} fact needs a value".format(fact["label"]))
        elif fact["label"] == "inferred":
            f.need(fact.get("basis") and fact["value"] is not None, name + ": an inference needs a value and its basis")
        else:
            f.need(fact["value"] is None, name + ": not-established must not carry a value")
    disputed = set()
    for key, group in about.items():
        differ = any(not same_value(x["value"], group[0]["value"]) or (x.get("unit") or None) != (group[0].get("unit") or None) for x in group)
        noted = any(x.get("conflict") for x in group)  # on any of the sources
        f.need(noted or not differ, "{} {}: sources disagree; record the conflict and who settles it".format(*key))
        if differ or noted:
            disputed.add(key)
    targets = [(c["subject"], c["field"]) for c in d["proposed_corrections"]]
    f.need(len(set(targets)) == len(targets), "one field is corrected twice; propose a single value")
    for c in d["proposed_corrections"]:
        f.need(not same_value(c["from"], c["to"]), "correction of {} {}: from and to are the same".format(c["subject"], c["field"]))
        name, fact = "correction of {} {}: ".format(c["subject"], c["field"]), facts.get(c["fact"])
        if not fact or fact["label"] not in ("supplied", "retrieved"):
            f.need(False, name + "fact {} is {}, so it supports nothing".format(c["fact"], fact["label"] if fact else "not in the ledger"))
            continue
        f.need(same_value(c["to"], fact["value"]) and (c.get("unit") or None) == (fact.get("unit") or None), name + "it says {} {}, but fact {} says {} {}".format(
            c["to"], c.get("unit") or "", c["fact"], fact["value"], fact.get("unit") or ""))
        f.warn((fact["subject"], fact["attribute"]) not in disputed, name + "fact {} is disputed; settle that first".format(c["fact"]))
        if (c["subject"], c["field"]) != (fact["subject"], fact["attribute"]):
            # Whether a variant's fact holds for its product, or fits another field, is a judgment.
            about = "fact {} is about {} {}".format(c["fact"], fact["subject"], fact["attribute"])
            f.need(c.get("applies_because"), name + about + "; say why it applies")
            f.warn(not c.get("applies_because"), name + about + "; a person must confirm that it applies: {}".format(c.get("applies_because")))
    open_facts = [x for x in d["facts"] if x["label"] == "not-established"]
    f.warn(not open_facts or d["open_questions"], "facts are not established, but nobody is asked about them")
    f.warn(d["interpretation_checks"], "no interpretation check is recorded")


def now():
    return datetime.datetime.now(datetime.timezone.utc), Decimal(0)


def mission_record(d, f):
    limit, quote, state = d.get("whole_basket_limit"), d.get("quote"), d["state"]
    if quote:
        parts = {k: quote[k] for k in ("goods", "shipping", "tax", "fees")}
        negative = [k for k, v in dict(parts, discount=quote["discount"]).items() if v is not None and amount(v) < 0] + [x["variant_id"] for x in quote["lines"] if amount(x["unit_price"]) < 0]
        f.need(not negative, "amounts below zero: {}; state a reduction as the discount".format(", ".join(negative)))
        goods = sum((amount(line["unit_price"]) * line["quantity"] for line in quote["lines"]), Decimal(0))
        f.need(goods == amount(quote["goods"]), "goods are {}, but the lines add up to {}".format(quote["goods"], goods))
        missing = [k for k, v in parts.items() if v is None]
        if missing:
            f.need(quote["total"] is None, "the total cannot be known while {} is unknown".format(", ".join(missing)))
        else:
            total = sum(amount(v) for v in parts.values()) - amount(quote["discount"])
            f.need(total >= 0, "the discount is larger than everything it applies to")
            f.need(quote["total"] is not None and total == amount(quote["total"]), "the parts add up to {}, not {}".format(total, quote["total"]))
        needed, quoted = Counter(), Counter()
        for line in quote["lines"]:
            quoted[line["variant_id"]] += line["quantity"]
        for item in d["items"]:
            needed[item.get("variant_id")] += item["quantity"]
        for variant in needed:  # two needs can share a variant
            f.need(not variant or quoted[variant] == needed[variant], "{}: {} needed, {} quoted".format(variant, needed[variant], quoted[variant]))
        extra = set(quoted) - set(needed) if all(needed) else ()  # an open choice may be what was quoted
        f.need(not extra, "quoted but not requested: {}".format(", ".join(sorted(extra))))
        currency = quote["currency"].upper()
        f.need(currency == (d["scope"].get("currency") or currency).upper(), "the quote is in {}, but the mission is in {}".format(
            quote["currency"], d["scope"].get("currency")))
        if limit:
            f.need(currency == limit["currency"].upper(), "the limit and the quote use different currencies")
            over = quote["total"] is None or amount(quote["total"]) > amount(limit["amount"])
            tell = f.warn if state in ("exploring", "stopped") else f.need  # nothing is put forward yet, or any more
            tell(not over, "state is {}, but the total {} is not within the limit {}".format(state, quote["total"] or "is unknown and", limit["amount"]))
    if state in ("proposed", "awaiting-approval", "authorized", "handed-off", "completed"):
        f.need(quote or not limit, "a whole-basket limit applies, but no quote was recorded")
    for item in d["items"]:
        tell = f.warn if state in ("exploring", "stopped") else f.need
        tell(item.get("variant_id"), "{}: no exact variant is selected".format(item["need"]))
    payable = quote and quote["total"] is not None
    f.warn(payable or state not in ("proposed", "awaiting-approval", "handed-off"), "state is {}, but the payable total is unknown".format(state))
    authority(d, f, quote, payable)


def authority(d, f, quote, payable):
    state, bought_at, by_buyer = d["state"], d.get("purchase_at"), d.get("purchased_by") == "buyer"
    f.need(bought_at is None or when(bought_at), "purchase_at needs " + INSTANT_HELP)
    f.need(bought_at is None or state in ("completed", "outcome-unknown"), "a purchase time is recorded, but the state is {}".format(state))
    f.need(all(person(a["granted_by"]) for a in d["authority"]), "the agent cannot grant itself authority; name who did")

    def names_it(grant, exactly):
        """Two missing amounts are not a match. A purchase needs the exact quote and total; a handoff must not name others."""
        if grant.get("quote_id") is None or grant.get("total") is None:
            return not exactly and (grant.get("quote_id") is None or bool(quote) and grant["quote_id"] == quote["quote_id"]) and (
                grant.get("total") is None or bool(payable) and amount(grant["total"]) == amount(quote["total"]))
        return bool(payable) and grant["quote_id"] == quote["quote_id"] and amount(grant["total"]) == amount(quote["total"])

    grants = [a for a in d["authority"] if a["action"] == "purchase"]
    handoffs = [a for a in d["authority"] if a["action"] == "handoff"]
    current = [g for g in grants if names_it(g, True)]
    usable = [h for h in handoffs if names_it(h, False)]
    if (state in ("authorized", "completed", "outcome-unknown") or bought_at) and not by_buyer:
        f.need(grants, "state is {} without purchase authority{}".format(
            state, "; if the buyer paid after the handoff, set purchased_by to buyer" if handoffs and state == "completed" else ""))
        if grants:
            f.need(payable, "purchase authority needs a quote with a known payable total")
            f.need(not payable or current, "purchase authority does not cover the recorded quote and total")
            # Authority can be renewed, so the latest expiry of the matching grants counts.
            expires = max((when(g["expires"]) for g in current or grants if when(g["expires"])), default=None)
            f.need(expires, "purchase authority needs an expiry: " + INSTANT_HELP)
            if expires and state == "authorized":
                f.warn(expires >= now(), "the purchase authority has expired; ask again before buying")
            elif expires:
                f.warn(bought_at, "purchase_at is not recorded, so it is open whether the authority was still valid")
                f.need(not when(bought_at) or when(bought_at) <= expires, "purchased after the authority expired")
    if state == "handed-off":
        f.need(handoffs or grants, "state is handed-off, but nobody asked for a handoff")
        f.need(usable or current or not (handoffs or grants), "the handoff authority names another quote or total")
        ends = [when(g["expires"]) for g in usable + current if g["expires"]]
        f.warn(not ends or len(ends) < len(usable + current) or any(e and e >= now() for e in ends),
               "the handoff authority has ended; it is open whether the handoff came before that")
    f.warn(len(current) == len(grants) and len(usable) == len(handoffs), "authority for another quote or total is also recorded; it allows nothing here")


def change_record(d, f):
    approval, stages = d["approval"], [s["stage"] for s in d["stages"]]
    fields = [change["field"] for change in d["diff"]]
    f.need(len(set(fields)) == len(fields), "a field is changed twice, so it is not clear what was approved")
    for change in d["diff"]:
        f.need(not same_value(change.get("from"), change.get("to")), "{}: from and to are the same".format(change["field"]))
    if approval["state"] == "approved" or "submitted" in stages and approval["state"] in ("expired", "invalidated"):
        f.need(person(approval["approver"]), "approval needs a responsible person")
        f.need(approval["approved_change_id"] == d["change_id"], "the approval is for {}, not {}".format(approval["approved_change_id"], d["change_id"]))
        f.need(approval["approved_revision"] == d["read"]["revision"], "the approval covers revision {}, but {} was read".format(
            approval["approved_revision"], d["read"]["revision"]))
        f.need(when(approval["expires"]), "the approval needs an expiry: " + INSTANT_HELP)
    steps = [("read", d["read"]["at"])] + [(s["stage"], s["at"]) for s in d["stages"]]
    for step, at in steps:
        f.need(when(at), "{} at {!r}: expiry and order cannot be checked without {}".format(step, at, INSTANT_HELP))
    times = [when(at) for _, at in steps if when(at)]
    f.need(times == sorted(times), "reading and stages are not in time order")
    sent, expires = [i for i, s in enumerate(stages) if s == "submitted"], when(approval["expires"])
    f.warn("stale" not in stages or approval["state"] != "approved", "the target changed, so this approval covers nothing any more; read again and ask again")
    early = [s for s in stages[:sent[0] if sent else None] if s in ("accepted", "processed", "observed-as-approved")]
    f.need(not early, "{} is recorded without a submission before it".format(", ".join(early)))
    if approval["state"] == "approved" and expires:
        f.need(not when(d["read"]["at"]) or when(d["read"]["at"]) <= expires, "the approval expired before the target was read")
        f.warn(sent or expires >= now(), "the approval has expired; ask again before applying the change")
    if not sent:
        return
    # An approval that was valid when used can be expired or invalidated by now.
    ended = approval["state"] in ("expired", "invalidated")
    f.need(ended or approval["state"] == "approved", "submitted while the approval is {}".format(approval["state"]))
    f.warn(not ended, "the approval is {} now; confirm that it was valid when the change was submitted".format(approval["state"]))
    # A stale target is not the one that was read and approved, so this proposal ends there.
    f.need("stale" not in stages[:sent[-1]], "submitted after the target was found to be stale; read it again and start a new record with its own approval")
    attempts = [stages[i + 1:j] for i, j in zip(sent, sent[1:])]
    for number, between in enumerate(attempts):
        outcome = [x for x in between if x != "observed-different"]
        keys = {d["stages"][i].get("request_key") for i in sent[number:number + 2]}
        if outcome[-1:] == ["rejected"] and not {"processed", "observed-as-approved"} & set(outcome):
            f.warn(False, "the approval was used again after a rejection; confirm that the terms and the target had not changed")
        elif "stale" not in outcome:
            # The first attempt may have worked. Only one request key for both can make the second harmless.
            same_key = len(keys) == 1 and None not in keys and not {"processed", "observed-as-approved"} & set(outcome)
            f.need(same_key, "submitted {} times; resolve the first attempt before another".format(len(sent)))
            f.warn(not same_key, "the same request was sent again; this is safe only if the destination executes a request key once")
    refused = [i for i, stage in enumerate(stages) if i > sent[-1] and stage in ("rejected", "stale")]
    later = [x for x in stages[refused[0]:] if x in ("accepted", "processed", "observed-as-approved")] if refused else []
    f.warn(not later, "{} is recorded after the destination refused the change; find out what applied it".format(", ".join(later)))
    for i in sent:
        at = when(d["stages"][i]["at"])
        f.need(not (at and expires) or at <= expires, "submitted after the approval expired")
    seen = [s for s in stages[sent[-1]:] if s.startswith("observed")]
    f.warn(seen, "the destination has not been observed since; report submitted, not visible")
    f.warn(not seen or seen[-1] == "observed-as-approved", "the destination last showed something other than what was approved")


def syndication_record(d, f):
    approved, excluded = set(d["assortment_approval"]["items"]), {e["item"] for e in d["exclusions"]}
    submission, processing = d["submission"], d["processing"]

    def names(items):
        return ", ".join(sorted(items))
    f.need(person(d["publisher"]), "no accountable publisher")
    f.need(person(d["assortment_approval"]["approved_by"]), "the assortment approval needs a responsible person")
    f.need(not approved & excluded, "approved and excluded at once: " + names(approved & excluded))
    f.need(submission or not processing, "processing is recorded without a submission")
    sent = set(submission["items"]) if submission else set()
    if submission:
        f.need(not sent & excluded, "excluded items were submitted: " + names(sent & excluded))
        f.need(sent <= approved, "submitted without approval: " + names(sent - approved))
        f.warn(approved <= sent, "approved but not submitted: " + names(approved - sent))
    if processing:
        accepted, rejected = set(processing["accepted"]), {x["item"] for x in processing["rejected"]}
        f.need(not accepted & rejected, "accepted and rejected at once: " + names(accepted & rejected))
        f.need(rejected <= sent, "rejected but not submitted: " + names(rejected - sent))
        f.warn(sent <= accepted | rejected, "submitted, but no result is recorded: " + names(sent - accepted - rejected))
        f.need(not accepted & excluded, "excluded items were accepted by the destination: " + names(accepted & excluded))
        f.need(accepted - excluded <= sent, "accepted but not submitted: " + names(accepted - excluded - sent))
    steps = [("approval", d["assortment_approval"]["approved_at"])] + [(n, s["at"]) for n, s in (("submission", submission), ("processing", processing)) if s]
    steps += [("observation of " + o["item"], o["at"]) for o in d["observations"]]
    unclear = [n for n, at in steps if not when(at)]
    f.warn(not unclear, "order cannot be checked without {}: {}".format(INSTANT_HELP, ", ".join(unclear)))
    order = [(n, when(at)) for n, at in steps if not n.startswith("observation") and when(at)]
    for (first, start), (second, end) in zip(order, order[1:]):
        f.need(start <= end, "the {} is later than the {}".format(first, second))
    # A later look replaces an earlier one only if it looked in the same way: what a signed-out
    # title search misses, a signed-in search by id can show. One from before the submission shows
    # nothing about it. Looks that cannot be ordered all count, so a clean one never hides a bad one.
    sent_at, looks, latest = when(submission["at"]) if submission else None, {}, {}
    for o in d["observations"]:
        if not (when(o["at"]) and sent_at and when(o["at"]) < sent_at):
            looks.setdefault((o["item"], o["query"].strip().lower(), o["account_state"].strip().lower()), []).append(o)
    for (item, _, _), same_way in sorted(looks.items()):
        last = max((when(o["at"]) for o in same_way if when(o["at"])), default=None)
        latest.setdefault(item, []).extend(o for o in same_way if when(o["at"]) in (None, last))
    for item, o in [(item, o) for item in sorted(latest) for o in latest[item]]:
        how = " ({}, searched for {!r})".format(o["account_state"], o["query"])
        if processing and o["visible"] and item in {x["item"] for x in processing["rejected"]}:
            f.warn(False, "{} was rejected, yet it is visible; an earlier submission may have left it there".format(item))
        if item in excluded:
            f.need(not o["visible"], "excluded item is visible at the destination: " + item + how)
        elif item not in approved:
            f.need(not o["visible"], "an item nobody approved is visible at the destination: " + item + how)
        else:
            f.warn(o["visible"], "approved but not visible at the destination: " + item + how)
        if o["visible"]:
            f.need(o["matches_approval"] is not False, "{} is shown with values that were not approved: {}".format(item + how, o["observed"]))
            f.warn(o["matches_approval"] is not None or item not in approved, "{} is visible, but its values were not compared with the approval".format(item + how))
    if submission:
        f.warn(approved <= set(latest), "not observed at the destination since the submission: " + names(approved - set(latest)))
    f.warn(excluded <= set(latest), "exclusions not checked at the destination: " + names(excluded - set(latest)))


def presentation_record(d, f):
    source = {r["field"]: r for r in d["record"]["values"]}
    shown, wording = {s["field"]: s for s in d["displayed"]}, []
    f.need(len(source) == len(d["record"]["values"]) and len(shown) == len(d["displayed"]), "a field is listed twice")
    for name, r in source.items():
        if name not in shown:
            f.need(not r["critical"], "{}: a critical value is not displayed".format(name))
            continue
        value, text = shown[name]["value"], shown[name]["text"]
        f.need(same_value(value, r["value"]), "{}: the record says {}, but {} is displayed".format(name, said(r["value"]), said(value)))
        if r["value"] is None:
            f.need(text and text.strip(), "{}: the record has no value, and nothing tells the user so".format(name))
            f.warn(not text or UNKNOWN.search(text), "{}: the record has no value; does {!r} tell the user that?".format(name, text))
        if text:
            wording.append("{}: {!r}".format(name, text))
        f.need(not r["critical"] or shown[name]["rendered_by"] == "host", "{}: a critical value must be rendered by the host".format(name))
        f.need(r["critical"] or not is_money(r["value"]) or shown[name]["rendered_by"] == "host", "{}: the agent must not type an amount; let the host render it".format(name))
    f.warn(day(d["record"]["read_at"]), "read_at {!r} does not show how current the values are".format(d["record"]["read_at"]))
    f.warn(not wording, "values are compared, words are not; read the wording beside them: " + "; ".join(wording))
    f.need(not set(shown) - set(source), "displayed without a source: {}".format(", ".join(sorted(set(shown) - set(source)))))
    if d.get("approval"):
        bound = (d["approval"]["record_id"], d["approval"]["revision"])
        f.need(bound == (d["record"]["id"], d["record"]["revision"]), "the approval is bound to {} {}, not the displayed record".format(*bound))
        enforced(f, "the approval: ", d["approval"]["enforced_by"])
        f.need(d["approval"]["can_decline"], "the approval view needs a way to decline")


def agent_design(d, f):
    for task in d["tasks"]:
        f.need(task["disposition"] == "not-offered" or settled(task["finished_result"]), "{}: no finished result".format(task["task"]))
        f.need(person(task["owner"]), "{}: no responsible owner".format(task["task"]))
    tools = {(t["name"], t["kind"]) for t in d["agent_tools"]}
    f.need(len({n for n, _ in tools}) == len(d["agent_tools"]), "a tool is listed twice")
    agree(f, d["tasks"], "task", lambda t: t["disposition"], "task {!r} is both {}")
    agree(f, d["sources_of_truth"], "fact", lambda x: x["system"], "{!r} has two sources of truth: {}")
    agree(f, d["integrations"], "connection", lambda i: i["accountable_organization"], "{!r} has two accountable organizations: {}")
    approving, applying = ({n for n, k in tools if k == kind} for kind in ("approve", "apply"))
    f.need(not approving, "the agent holds an approval tool: {}".format(", ".join(sorted(approving))))
    for a in d["consequential_actions"]:
        f.need(person(a["approver"]) and a["approver"].strip().lower() != d["name"].strip().lower(), a["action"] + ": no responsible approver")
        enforced(f, a["action"] + ": ", a["enforced_by"])
        f.need(settled(a["if_outcome_unknown"]), a["action"] + ": no rule for an unknown outcome")
    covered = {a["action"] for a in d["consequential_actions"]}
    f.warn(len(covered) == len(d["consequential_actions"]), "an action has two approval rules; make clear when each applies")
    f.need(applying <= covered, "tools that apply changes without an approval rule: {}".format(", ".join(sorted(applying - covered))))
    for fact in d["sources_of_truth"]:
        f.need(settled(fact["if_missing"]), fact["fact"] + ": no rule for a missing value")
    for i in d["integrations"]:
        f.warn(i["documentation"], i["connection"] + ": no official documentation and date recorded yet")


def _documentation(d, f):
    f.need(d["documentation"], "record the official pages, versions and dates that were read")
    for page in d["documentation"]:
        f.need(page["url"].startswith("https://"), "{}: needs an official link".format(page["topic"]))
        if page["read_at"] is None:  # honest, and better than a date for a page nobody opened
            f.warn(False, "{}: the official page was not opened; treat this as a plan and open it before coding".format(page["topic"]))
        else:
            f.need(day(page["read_at"]), "{}: needs the date the page was opened, or null if it was not".format(page["topic"]))
            f.warn(page["version"], "{}: the version that was read is not recorded".format(page["topic"]))


def pap_engagement(d, f):
    _documentation(d, f)
    scopes = {s["scope"] for s in d["access"]["scopes"]}
    agree(f, d["tasks"], "task", lambda t: "excluded" if t["coverage"] == "excluded" else t["approval"], "task {!r} has two approval paths: {}")
    for task in d["tasks"]:
        name = task["task"]
        if task["coverage"] == "excluded":
            f.warn(task["alternative"], name + ": excluded without an alternative")
            f.need(task["approval"] == "none", name + ": an excluded task needs no approval path")
            continue
        f.need(task["channel"], name + ": no channel")
        f.need(set(task["scopes"]) <= scopes, name + ": uses scopes that are not described")
        f.need(not (task["scopes"] and ABSENT.match(d["access"]["sign_in"].strip())), name + ": needs an account, but no sign-in is offered")
        f.need(task["kind"] != "purchase-ucp" or task["approval"] == "ucp-checkout", name + ": a UCP purchase uses UCP's own approval, not a second one")
        f.need(task["kind"] == "purchase-ucp" or task["approval"] != "ucp-checkout", name + ": a UCP checkout approves a UCP purchase and nothing else")
        f.warn(task["kind"] != "account-action" or task["approval"] != "none", name + ": if this changes anything, it needs an approval path and a rule for an unclear outcome")
        f.need(task["coverage"] != "with-approval" or task["approval"] != "none", name + ": needs one approval path")
        f.warn(task["coverage"] != "offered" or task["approval"] == "none", name + ": offered without approval, yet an approval path is named")
        f.need(person(task["owner"]), name + ": no responsible owner")
        f.need(task["approval"] == "none" or settled(task["if_outcome_unclear"]), name + ": no rule for an unclear outcome")


def pap_validation(d, f):
    _documentation(d, f)
    f.need(len({c["case"] for c in d["cases"]}) == len(d["cases"]), "each case belongs in the record once; one is repeated and another is missing")
    for c in d["cases"]:
        if c["evidence"] == "not-run":
            f.need(c["result"] in ("unknown", "not-applicable"), "{}: {} without evidence".format(c["case"], c["result"]))
        else:
            f.need(c["record"], c["case"] + ": name the record behind this result")
        f.need(c["result"] != "not-applicable" or c["reason"], c["case"] + ": say why it does not apply")
    if d["side"] == "personal-agent":
        f.need(not d["kit"], "the Company kit does not assess a personal agent")
    if d["kit"]:
        f.need(all(d["kit"][k] for k in ("revision", "command", "raw_report")), "keep the kit revision, exact command and raw report")
    for result in ("fail", "unknown"):
        cases = [c["case"] for c in d["cases"] if c["result"] == result]
        f.warn(not cases, "{}: {}".format({"fail": "failed", "unknown": "not established"}[result], ", ".join(cases)))
    synthetic = [c["case"] for c in d["cases"] if c["evidence"] == "synthetic" and c["result"] == "pass"]
    f.warn(not synthetic, "synthetic passes do not validate a deployment: {}".format(", ".join(synthetic)))


TYPES = {
    "agent-design": ("agentDesign", agent_design), "evidence-ledger": ("evidenceLedger", evidence_ledger),
    "mission-record": ("missionRecord", mission_record), "change-record": ("changeRecord", change_record),
    "syndication-record": ("syndicationRecord", syndication_record), "presentation-record": ("presentationRecord", presentation_record),
    "pap-engagement": ("papEngagement", pap_engagement), "pap-validation": ("papValidation", pap_validation),
}


def check(document):
    """(type, Findings). Schema problems stop the computed rules."""
    kind = str(document.get("schema", "")).replace(PREFIX, "") if isinstance(document, dict) else ""
    if kind not in TYPES:
        raise ValueError("not a known record type; use one of {}".format(", ".join(TYPES)))
    findings = Findings()
    findings.problems += errors(document, {"$ref": "#/$defs/" + TYPES[kind][0]}, SCHEMAS)
    if not findings.problems:
        TYPES[kind][1](document, findings)
        findings.warn(document.get("notice") != NOTICE, "this still carries the template notice; replace the example values and remove it")
    return kind, findings


# ---------------------------------------------------------------- rendering
def _text(value):
    if is_money(value):
        return said(value)
    if value is None or value == []:
        return "not recorded"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(_text(v) for v in value)
    if isinstance(value, dict):
        return "; ".join("{}: {}".format(k.replace("_", " "), _text(v)) for k, v in value.items())
    return re.sub(r"\s+", " ", str(value)).replace("|", "\\|").replace("<", "&lt;")


def render(document):
    """Markdown for people, with any inconsistency at the top."""
    kind, findings = check(document)
    title = kind.replace("-", " ")
    lines = ["# {}{}".format(title[0].upper(), title[1:]), ""]
    lines += ["**This record is inconsistent:**", ""] + ["- " + _text(p) for p in findings.problems] + [""] if findings.problems else []
    lines += ["**Open points:**", ""] + ["- " + _text(w) for w in findings.warnings] + [""] if findings.warnings else []
    plain = [(k, v) for k, v in document.items() if k not in ("schema", "schema_version") and not isinstance(v, (list, dict))]
    lines += ["- {}: {}".format(k.replace("_", " ").capitalize(), _text(v)) for k, v in plain] + [""]
    for key, value in document.items():
        if isinstance(value, (list, dict)):
            lines += ["## " + key.replace("_", " ").capitalize(), ""]
            if isinstance(value, dict):
                lines += ["- {}: {}".format(k.replace("_", " ").capitalize(), _text(v)) for k, v in value.items()] or ["None recorded."]
            elif value and all(isinstance(v, dict) for v in value):
                columns = list(dict.fromkeys(k for v in value for k in v))
                lines += ["| " + " | ".join(c.replace("_", " ").capitalize() for c in columns) + " |", "|" + " --- |" * len(columns)]
                lines += ["| " + " | ".join(_text(v.get(c)) for c in columns) + " |" for v in value]
            else:
                lines += ["- " + _text(v) for v in value] or ["None recorded."]
            lines.append("")
    return "\n".join(lines)


def read_record(path):
    """Windows PowerShell 5.1 writes redirected output as UTF-16, so `new X > file` needs both."""
    data = Path(path).read_bytes()
    utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    return json.loads(data.decode("utf-16" if utf16 else "utf-8-sig"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("types", "new", "check", "render"))
    ap.add_argument("name", nargs="?", help="record type for new; file for check and render")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "types":
        print("\n".join(TYPES))
        return 0
    if not args.name or (args.command == "new" and args.name not in TYPES):
        ap.error("{} needs {}".format(args.command, "a record type: " + ", ".join(TYPES) if args.command == "new" else "a file"))
    if args.command == "new":
        print((ROOT / "templates" / (args.name + ".json")).read_text(encoding="utf-8"), end="")
        return 0
    try:
        document = read_record(args.name)
        if args.command == "render":
            print(render(document))
        kind, findings = check(document)
    except (OSError, ValueError) as e:
        print("Cannot read {}: {}".format(args.name, e), file=sys.stderr)
        return 2
    if args.command == "check":
        for problem in findings.problems:
            print("PROBLEM  " + problem)
        for warning in findings.warnings:
            print("OPEN     " + warning)
        print("{}: {} problem(s), {} open point(s)".format(kind, len(findings.problems), len(findings.warnings)))
    return 1 if findings.problems else 0


if __name__ == "__main__":
    sys.exit(main())
