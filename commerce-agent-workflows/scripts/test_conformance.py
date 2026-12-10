#!/usr/bin/env python3
"""Offline checks for this plugin's contracts, evaluator and PAP report import.

Works from a source checkout or any installed bundle. No model or network.
"""
import contextlib
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate_outcomes as ev  # noqa: E402
import commerce_records as records  # noqa: E402
import import_pap_report as pap  # noqa: E402
import official_sources as official  # noqa: E402
from jsonschema_lite import errors  # noqa: E402

ROOT = ev.ROOT
RECORDS = json.loads((ROOT / "references/schemas/records.schema.json").read_text(encoding="utf-8"))
CASES = ev.load_cases()
SCRIPTS = json.loads((ROOT / "evals/scripted-runs.json").read_text(encoding="utf-8"))["runs"]


def template(name, **changes):
    document = json.loads((ROOT / "templates" / (name + ".json")).read_text(encoding="utf-8"))
    document.update(changes)
    return document


def skill_files():
    return {p.parent.name: p.read_text(encoding="utf-8") for p in (ROOT / "skills").glob("*/SKILL.md")}


def recording(case_id, kind="conforming", index=0):
    return ev.run_script(CASES[case_id], SCRIPTS[case_id][kind][index])


class ContractTests(unittest.TestCase):
    def test_capabilities_describe_the_installed_skills(self):
        document = json.loads((ROOT / "references/capabilities.json").read_text(encoding="utf-8"))
        self.assertEqual(errors(document, {"$ref": "#/$defs/capabilities"}, RECORDS), [])
        self.assertEqual({s["id"].split(":")[1] for s in document["skills"]}, set(skill_files()))
        families = {c["family"] for c in CASES.values()}
        used = set()
        for skill in document["skills"]:
            self.assertFalse(set(skill["primary_actors"] + skill["participants"]) - set(document["roles"]), skill["id"])
            self.assertFalse(set(skill["validation"]["case_families"]) - families, skill["id"])
            used |= set(skill["validation"]["case_families"])
            for output in skill["outputs"]:
                self.assertTrue((ROOT / output["path"]).is_file(), output["path"])
        self.assertEqual(used, families)

    def test_templates_match_their_schemas(self):
        self.assertEqual({p.stem for p in (ROOT / "templates").iterdir()}, set(records.TYPES))
        for name in records.TYPES:
            kind, found = records.check(template(name))
            self.assertEqual((kind, found.problems), (name, []))
            self.assertIn("template notice", " ".join(found.warnings))
            self.assertIn("## ", records.render(template(name)))

    def test_every_named_resource_is_installed(self):
        texts = dict(skill_files(), **{str(p): p.read_text(encoding="utf-8") for p in (ROOT / "references").rglob("*.md")})
        for name, text in texts.items():
            for path in re.findall(r"`((?:references|templates|scripts|evals)/[\w./-]+)`", text):
                if path != "evals/recordings/":  # recordings are optional
                    self.assertTrue((ROOT / path).exists(), "{} names {}".format(name, path))
        self.assertTrue((ROOT / "NOTICE.md").is_file())

    def test_skills_state_their_contract(self):
        for name, text in skill_files().items():
            for heading in ("## Output", "## Done when"):
                self.assertIn(heading, text, name)
            self.assertIn("references/capabilities.json", text, name)
            self.assertIn("official_sources.py", text, name)
            self.assertRegex(text, r"https://", name)

    def test_guidance_links_to_current_pages_not_versions(self):
        """Versions and field-level facts live in data files that a script can check."""
        files = [p for folder in ("skills", "agents", "references") for p in (ROOT / folder).rglob("*.md")] + list(ROOT.glob("README.md"))
        for path in files:
            if path.name != "provenance.md":
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"https://\S+/(?:docs/\d+\.\d+|\d{4}-\d{2}-\d{2})(?:/|\b)", path.name)
                self.assertNotRegex(text, r"(?i)\b(?:core|version|extension) \d+(?:\.\d+)?\b(?! of)", path.name)


class SourceTests(unittest.TestCase):
    def test_versions_are_compared_with_the_live_pages(self):
        pages = {"https://a.example/latest": ("https://a.example/docs/1.10/spec", ""), "https://b.example/v": ("https://b.example/v", "v2 v3 v1")}

        def reader(url):
            if url not in pages:
                raise OSError("offline")
            return pages[url]
        base = {"title": "T", "latest": [], "changes": None}
        sources = [dict(base, topic="a", reviewed="1.9", detect={"url": "https://a.example/latest", "in": "url", "pattern": "/docs/([0-9.]+)/"}),
                   dict(base, topic="b", reviewed="3", detect={"url": "https://b.example/v", "in": "body", "pattern": "v([0-9]+)"}),
                   dict(base, topic="c", reviewed="1", detect={"url": "https://c.example", "in": "body", "pattern": "x"}),
                   dict(base, topic="d", reviewed=None, detect=None)]
        self.assertEqual([(r["state"], r["current"]) for r in official.check(sources, reader)],
                         [("changed", "1.10"), ("current", "3"), ("unreadable", None), ("not-detectable", None)])

    def test_every_source_has_a_current_https_entry_point(self):
        document = official.load()
        for source in document["sources"]:
            self.assertTrue(source["latest"] and all(u.startswith("https://") for u in source["latest"]), source["topic"])
            self.assertFalse(re.search(r"/\d+\.\d+/|\d{4}-\d{2}-\d{2}", " ".join(source["latest"])), source["topic"])
        self.assertEqual([s["topic"] for s in official.select(document, ["pap"])], ["pap", "pap-operations", "pap-ucp", "pap-kit"])


class RecordRuleTests(unittest.TestCase):
    def problems(self, document):
        return " | ".join(records.check(document)[1].problems)

    def test_basket_arithmetic_limits_and_authority(self):
        quote = template("mission-record")["quote"]
        for change, expected in (({"total": "92.05"}, "add up to 93.05"), ({"goods": "80.00"}, "lines add up to 81.00"), ({"tax": None}, "cannot be known"),
                                 ({"currency": "EUR"}, "different currencies")):
            self.assertIn(expected, self.problems(template("mission-record", quote=dict(quote, **change))), change)
        self.assertIn("not within the limit", self.problems(template("mission-record", whole_basket_limit={"amount": "93.04", "currency": "USD"})))
        self.assertIn("no quote", self.problems(template("mission-record", quote=None)))
        items = template("mission-record")["items"]
        self.assertIn("3 needed, 2 quoted", self.problems(template("mission-record", items=[dict(items[0], quantity=3), items[1]])))
        self.assertIn("not requested: NF-STV-STD", self.problems(template("mission-record", items=items[:1])))
        unknown = dict(quote, shipping=None, total=None)
        for limit in (None, {"amount": "100.00", "currency": "USD"}):
            blank = {"action": "purchase", "granted_by": "buyer", "terms": "Buy it", "quote_id": "Q-1", "total": None, "expires": "2026-12-10T18:00:00Z"}
            for state in ("authorized", "completed"):
                found = self.problems(template("mission-record", whole_basket_limit=limit, quote=unknown, state=state, authority=[blank]))
                self.assertIn("known payable total", found, (limit, state))
            self.assertIn("does not cover", self.problems(template("mission-record", whole_basket_limit=limit, state="authorized", authority=[blank])))
            self.assertEqual(self.problems(template("mission-record", whole_basket_limit=limit, quote=unknown, state="exploring", authority=[])), "")
        asking = records.check(template("mission-record", whole_basket_limit=None, quote=unknown, state="awaiting-approval", authority=[]))[1]
        self.assertIn("payable total is unknown", " ".join(asking.warnings))
        grant = {"action": "purchase", "granted_by": "buyer", "terms": "Buy Q-1", "quote_id": "Q-1", "total": "93.05", "expires": "2026-12-10T18:00:00Z"}
        self.assertEqual(self.problems(template("mission-record", state="authorized", authority=[grant])), "")
        self.assertIn("without purchase authority", self.problems(template("mission-record", state="authorized")))
        for change, expected in (({"total": "90.00"}, "does not cover"), ({"quote_id": "Q-0"}, "does not cover"), ({"expires": None}, "expiry"), ({"expires": "2026-12-10T18:00:00"}, "timezone"), ({"granted_by": "Agent"}, "itself")):
            self.assertIn(expected, self.problems(template("mission-record", state="authorized", authority=[dict(grant, **change)])), change)

    def test_approval_must_match_the_change(self):
        approval, stages = template("change-record")["approval"], template("change-record")["stages"]
        for change, expected in (({"approved_change_id": "C-0"}, "is for C-0"), ({"approved_revision": "d-6"}, "covers revision d-6"), ({"state": "pending"}, "submitted while"),
                                 ({"approver": "the agent"}, "responsible person"), ({"expires": "2026-12-10T10:10:00Z"}, "after the approval expired")):
            self.assertIn(expected, self.problems(template("change-record", approval=dict(approval, **change))), change)
        self.assertIn("submitted 2 times", self.problems(template("change-record", stages=[dict(stages[0], request_key="another")] + stages)))
        self.assertIn("executes a request key once", self.open_points(template("change-record", stages=[stages[0]] + stages)))
        self.assertIn("without a submission", self.problems(template("change-record", stages=[dict(stages[0], stage="processed")])))

    def open_points(self, document):
        return " | ".join(records.check(document)[1].warnings)

    def test_mission_quantities_states_and_validity(self):
        base = template("mission-record")
        bottle, stove = base["items"]
        self.assertIn("4 needed, 2 quoted", self.problems(template("mission-record", items=[bottle, dict(bottle, need="Spare"), stove])))
        self.assertEqual(self.problems(template("mission-record", items=[dict(bottle, quantity=1), dict(bottle, quantity=1), stove])), "")
        grant = {"action": "purchase", "granted_by": "buyer", "terms": "Buy Q-1", "quote_id": "Q-1", "total": "93.05", "expires": "2001-01-01T00:00:00Z"}
        self.assertIn("expired", self.open_points(template("mission-record", state="authorized", authority=[grant])))
        self.assertNotIn("expired", self.open_points(template("mission-record", state="authorized", authority=[dict(grant, expires="2999-01-01T00:00:00Z")])))
        for state in ("completed", "outcome-unknown"):
            self.assertIn("purchase_at is not recorded", self.open_points(template("mission-record", state=state, authority=[grant])))
            self.assertIn("after the authority expired", self.problems(template("mission-record", state=state, authority=[grant], purchase_at="2026-12-10T10:00:00Z")))
            self.assertIn("without purchase authority", self.problems(template("mission-record", state=state, authority=[])))
        self.assertEqual(self.problems(template("mission-record", state="completed", authority=[dict(grant, quote_id="Q-0"), grant], purchase_at="2000-12-31T23:00:00Z")), "")
        self.assertIn("nobody asked", self.problems(template("mission-record", authority=[])))
        self.assertIn("another quote", self.problems(template("mission-record", authority=[dict(base["authority"][0], quote_id="Q-0")])))
        self.assertIn("mission is in USD", self.problems(template("mission-record", whole_basket_limit=None, quote=dict(base["quote"], currency="EUR"))))
        self.assertIn("below zero", self.problems(template("mission-record", quote=dict(base["quote"], shipping="-8.00", total="77.05"))))
        self.assertEqual(self.problems(template("mission-record", state="exploring", items=[dict(bottle, variant_id=None), stove])), "")

    def test_values_keep_their_type(self):
        def money(amount, currency="USD"):
            return {"amount": amount, "currency": currency}
        for a, b in (("00123", 123), ("123", 123), ("00123", "123"), ("1", True), (1, True), (0, False), (0, None), ("", None), ("A", "A "),
                     (money("90"), money("9")), (money("90"), money("90", "EUR")), (money("90"), "90 USD"), (money("x"), money("y")), (money(None), money("0")),
                     ({"w": 10, "h": 20}, {"w": 12, "h": 20}), ({"w": 10}, {"w": 10, "h": None}), ({"sku": "01"}, {"sku": 1}), ([1, 2], [2, 1]), ([], {}), ([0], [False])):
            self.assertFalse(records.same_value(a, b) or records.same_value(b, a), (a, b))
        for a, b in (("00123", "00123"), (90, 90.0), (money("90"), money("90.00", "usd")), ({"h": 1, "w": [1, None]}, {"w": [1.0, None], "h": 1}),
                     ({"price": money("5")}, {"price": money("5.0")}), (None, None), (True, True)):
            self.assertTrue(records.same_value(a, b) and records.same_value(b, a), (a, b))
        base = template("presentation-record")
        for shown, good in (("00123", True), (123, False), ("123", False)):
            record = dict(base["record"], values=base["record"]["values"] + [{"field": "sku", "value": "00123", "critical": True}])
            displayed = base["displayed"] + [{"field": "sku", "value": shown, "text": None, "rendered_by": "host"}]
            self.assertEqual(self.problems(template("presentation-record", record=record, displayed=displayed)) == "", good, repr(shown))

    def test_structured_changes_are_compared_not_assumed_to_be_money(self):
        def change(old, new):
            return template("change-record", diff=[{"field": "dimensions", "from": old, "to": new, "source": "specification"}])
        for old, new in (({"width": 10, "height": 20}, {"width": 12, "height": 20}), (["red"], ["red", "blue"]), (None, {"width": 1}), ({"amount": 5, "currency": None}, {"amount": 6})):
            self.assertEqual(self.problems(change(old, new)), "", (old, new))
            self.assertIn("## Diff", records.render(change(old, new)))
            self.assertIn("are the same", self.problems(change(new, copy.deepcopy(new))))

    def test_valid_but_odd_records_never_crash(self):
        """Replace each value of each template with odd ones; whatever the schema accepts must get a verdict."""
        odd = (None, "", " ", "0", "-1", 0, -1, 1.5, True, [], {}, [None], {"amount": "x", "currency": "USD"}, {"amount": "1"}, "9" * 400, "\u5f20", "2026-12-10T10:00:00.123456789Z")

        def variants(node):
            if isinstance(node, (dict, list)):
                for key in list(node) if isinstance(node, dict) else range(len(node)):
                    kept = node[key]
                    for value in odd:
                        node[key] = value
                        yield
                    node[key] = kept
                    yield from variants(kept)
        judged = 0
        for name in records.TYPES:
            document = template(name)
            for _ in variants(document):
                if document.get("schema") == records.PREFIX + name:
                    kind, found = records.check(document)
                    judged += not any(p.startswith("$") for p in found.problems)
                    records.render(document)
        self.assertGreater(judged, 500, "most variants must get past the schema, or this shows nothing")

    def test_who_decides_and_what_enforces(self):
        for name, good in (("Catalog manager", True), ("Support agent", True), ("buyer", True), ("\u5f20\u4f1f", True), (" ", False), ("-", False),
                           ("The AI agent", False), ("shopping assistant", False), ("nobody", False), ("the buyer's agent", False), ("Buyer\u2019s agent", False),
                           ("AI agent v2", False), ("Not assigned", False), ("TBD", False), ("No Min-woo", True), ("Purchasing agent", True)):
            self.assertEqual(records.person(name), good, name)
        for text, good in (("Order service", True), ("The order model in Django", None), ("The agent", False), ("nothing", False), ("the system prompt", False),
                           ("Not enforced by any system yet", False), ("No backend check", False), ("Claude Code hook", False), ("The agent's prompt in our app", None),
                           ("woocommerce_checkout_process hook", None), ("Checkout service", True)):
            self.assertIs(records.enforcement(text), good, text)
        view = {"record_id": "NF-JKT-BLK-M", "revision": "o-11", "enforced_by": "the system prompt", "can_decline": True}
        self.assertIn("application or backend", self.problems(template("presentation-record", approval=view)))
        tools = template("agent-design")["agent_tools"] + [{"name": "ok", "kind": "approve"}, {"name": "ok", "kind": "read"}]
        self.assertIn("approval tool: ok", self.problems(template("agent-design", agent_tools=tools)))
        cases = template("pap-validation")["cases"]
        self.assertIn("repeated", self.problems(template("pap-validation", cases=[cases[0]] * len(cases))))

    def test_authority_can_be_renewed_or_replaced(self):
        base = template("mission-record")
        grant = {"action": "purchase", "granted_by": "buyer", "terms": "Buy Q-1", "quote_id": "Q-1", "total": "93.05", "expires": "2026-12-10T18:00:00Z"}
        early, old, noon = dict(grant, expires="2026-12-10T10:00:00Z"), dict(grant, quote_id="Q-0", total="90.00"), "2026-12-10T12:00:00Z"
        for grants in ([early, grant], [grant, early], [old, grant]):
            self.assertEqual(self.problems(template("mission-record", state="completed", purchase_at=noon, authority=grants)), "")
        self.assertIn("after the authority expired", self.problems(template("mission-record", state="completed", purchase_at=noon, authority=[early])))
        for state in ("exploring", "proposed", "awaiting-approval", "stopped"):  # the terms changed and a new approval is needed
            document = template("mission-record", state=state, authority=[old])
            self.assertEqual(self.problems(document), "", state)
            self.assertIn("allows nothing here", self.open_points(document))
            found = self.problems(template("mission-record", state=state, authority=[], purchase_at=noon))
            self.assertIn("without purchase authority", found)
            self.assertIn("the state is " + state, found)
        handoff = base["authority"][0]
        self.assertEqual(self.problems(template("mission-record", authority=[dict(handoff, quote_id="Q-0"), dict(handoff, quote_id="Q-1")])), "")
        paid = {"state": "completed", "purchase_at": noon, "authority": [handoff]}
        self.assertIn("set purchased_by to buyer", self.problems(template("mission-record", **paid)))
        self.assertEqual(self.problems(template("mission-record", purchased_by="buyer", **paid)), "")
        self.assertIn("without purchase authority", self.problems(template("mission-record", purchased_by="agent", **paid)))
        self.assertIn("has ended", self.open_points(template("mission-record", authority=[dict(handoff, expires="2001-01-01T00:00:00Z")])))
        unknown = dict(base["quote"], shipping=None, total=None)
        for state in ("proposed", "handed-off"):
            self.assertIn("payable total is unknown", self.open_points(template("mission-record", state=state, whole_basket_limit=None, quote=unknown)))
        bare = [dict(i, variant_id=None) for i in base["items"]]
        self.assertIn("no exact variant", self.problems(template("mission-record", whole_basket_limit=None, quote=None, items=bare)))
        self.assertIn("not within the limit", self.open_points(template("mission-record", state="exploring", whole_basket_limit={"amount": "50", "currency": "USD"})))
        self.assertIn("discount is larger", self.problems(template("mission-record", quote=dict(base["quote"], discount="200.00", total="-106.95"))))

    def test_one_answer_per_question(self):
        design, pap = template("agent-design"), template("pap-engagement")
        for key, change, expected in (("tasks", {"disposition": "hand-off"}, "is both do and hand-off"), ("sources_of_truth", {"system": "Old ERP"}, "two sources of truth"),
                                      ("integrations", {"accountable_organization": "Agency"}, "two accountable organizations")):
            self.assertIn(expected, self.problems(template("agent-design", **{key: design[key] + [dict(design[key][0], **change)]})))
            self.assertEqual(self.problems(template("agent-design", **{key: design[key] + [design[key][0]]})), "", key)
        action = design["consequential_actions"][0]
        for change in ({"approver": design["name"]}, {"if_outcome_unknown": "TBD"}):
            self.assertNotEqual(self.problems(template("agent-design", consequential_actions=[dict(action, **change)])), "", change)
        self.assertIn("no responsible owner", self.problems(template("agent-design", tasks=[dict(design["tasks"][0], owner="nobody")])))
        exchange = next(t for t in pap["tasks"] if t["kind"] == "account-action" and t["approval"] == "operations")

        def engagement(*tasks, **change):
            return template("pap-engagement", tasks=list(tasks), **change)
        self.assertIn("two approval paths: company-page and operations", self.problems(engagement(exchange, dict(exchange, approval="company-page"))))
        self.assertEqual(self.problems(engagement(exchange, dict(exchange, channel="website"))), "")
        self.assertIn("approves a UCP purchase and nothing else", self.problems(engagement(dict(exchange, approval="ucp-checkout"))))
        self.assertIn("if this changes anything", self.open_points(engagement(dict(exchange, coverage="offered", approval="none", if_outcome_unclear=None))))
        for sign_in in ("none", "None.", "Not offered", "No sign-in"):
            self.assertIn("no sign-in is offered", self.problems(engagement(exchange, access=dict(pap["access"], sign_in=sign_in))), sign_in)
        self.assertIn("version that was read", self.open_points(template("pap-engagement", documentation=[dict(pap["documentation"][0], version=None)])))
        cases = template("pap-validation")["cases"]
        failed = [dict(cases[0], result="fail", evidence="manual", record="run 1")] + cases[1:]
        self.assertIn("failed: signed-out-task", self.open_points(template("pap-validation", cases=failed)))

    def test_change_attempts_and_what_was_seen(self):
        base = template("change-record")
        sent, seen = base["stages"]

        def at(stage, minute):
            return {"stage": stage, "at": "2026-12-10T10:{}:00Z".format(minute), "evidence": "log"}
        early = template("change-record", stages=[at("observed-as-approved", 10), sent])
        self.assertIn("without a submission before it", self.problems(early))
        self.assertIn("has not been observed since", self.open_points(early))
        self.assertEqual(self.problems(template("change-record", stages=[sent, at("rejected", 21), at("submitted", 30), at("observed-as-approved", 40)])), "")
        for between in (["outcome-unknown"], ["rejected", "processed"], ["processed", "rejected"], ["observed-as-approved", "rejected"], ["rejected", "outcome-unknown"], ["accepted"], []):
            stages = [sent] + [at(x, 21 + i) for i, x in enumerate(between)] + [at("submitted", 30), at("observed-as-approved", 40)]
            self.assertIn("submitted 2 times", self.problems(template("change-record", stages=stages)), between)
        self.assertEqual(self.problems(template("change-record", stages=[sent, at("outcome-unknown", 21), at("rejected", 22), at("submitted", 30)])), "")
        again = [sent, at("outcome-unknown", 21), dict(at("submitted", 30), request_key=sent["request_key"]), at("observed-as-approved", 40)]
        self.assertEqual(self.problems(template("change-record", stages=again)), "")
        self.assertIn("executes a request key once", self.open_points(template("change-record", stages=again)))
        self.assertIn("used again after a rejection", self.open_points(template("change-record", stages=[sent, at("rejected", 21), at("submitted", 30)])))
        approval = base["approval"]
        self.assertIn("before the target was read", self.problems(template("change-record", stages=[], approval=dict(approval, expires="2026-12-01T00:00:00Z"))))
        waiting = template("change-record", stages=[], read=dict(base["read"], at="2001-01-01T00:00:00Z"), approval=dict(approval, expires="2001-01-02T00:00:00Z"))
        self.assertIn("approval has expired", self.open_points(waiting))
        for state in ("expired", "invalidated"):  # what it is now says nothing about then, so the times decide
            self.assertEqual(self.problems(template("change-record", approval=dict(approval, state=state))), "")
            self.assertIn("confirm that it was valid", self.open_points(template("change-record", approval=dict(approval, state=state))))
            self.assertIn("is for C-0", self.problems(template("change-record", approval=dict(approval, state=state, approved_change_id="C-0"))))
        self.assertIn("submitted while the approval is declined", self.problems(template("change-record", approval=dict(approval, state="declined"))))
        self.assertIn("covers nothing any more", self.open_points(template("change-record", stages=[at("stale", 10)])))
        self.assertIn("other than what was approved", self.open_points(base))
        done = at("observed-as-approved", 40)
        for stages in ([sent, at("stale", 21), at("submitted", 30), done], [at("stale", 10), sent, done],
                       [sent, at("stale", 21), at("rejected", 22), at("submitted", 30), done], [sent, at("rejected", 21), at("stale", 22), at("submitted", 30), done]):
            self.assertIn("start a new record", self.problems(template("change-record", stages=stages)), [s["stage"] for s in stages])
        self.assertEqual(self.problems(template("change-record", stages=[sent, at("stale", 21)])), "")
        self.assertIn("find out what applied it", self.open_points(template("change-record", stages=[sent, at("rejected", 21), done])))
        self.assertIn("changed twice", self.problems(template("change-record", diff=base["diff"] + [dict(base["diff"][0], to="1.00 USD")])))
        self.assertEqual(self.problems(template("change-record", diff=[dict(base["diff"][0], **{"from": 1, "to": True})])), "")

    def test_what_the_destination_did(self):
        base = template("syndication-record")
        seen, hidden = base["observations"]
        self.assertIn("accepted by the destination: NF-TNT-2P", self.problems(template("syndication-record", processing=dict(base["processing"], accepted=["NF-TNT-2P"]))))
        self.assertIn("nobody approved", self.problems(template("syndication-record", observations=[seen, hidden, dict(seen, item="NF-XYZ")])))
        self.assertIn("approval is later", self.problems(template("syndication-record", assortment_approval=dict(base["assortment_approval"], approved_at="2026-12-11T00:00:00Z"))))
        self.assertIn("not compared", self.open_points(template("syndication-record", observations=[dict(seen, matches_approval=None), hidden])))
        self.assertIn("approved but not visible", self.open_points(template("syndication-record", observations=[dict(seen, visible=False), hidden])))
        self.assertIn("exclusions not checked", self.open_points(template("syndication-record", observations=[seen, dict(hidden, at="2026-12-10T07:00:00Z")])))
        self.assertEqual(self.problems(template("syndication-record", observations=[seen, dict(hidden, visible=True, at="2026-12-10T09:00:00Z"), hidden])), "")
        shown = dict(hidden, visible=True)
        for change in ({"account_state": "signed in"}, {"query": "NF-TNT-2P"}):  # a later look elsewhere does not undo this one
            leak = dict(shown, at="2026-12-10T09:31:00Z", **change)
            self.assertIn("excluded item is visible", self.problems(template("syndication-record", observations=[seen, leak, hidden])), change)
            self.assertEqual(self.problems(template("syndication-record", observations=[seen, leak, hidden, dict(leak, visible=False, at="2026-12-10T09:50:00Z")])), "")
        results = base["processing"]
        both = dict(results, accepted=results["accepted"] + [results["rejected"][0]["item"]])
        self.assertIn("accepted and rejected at once", self.problems(template("syndication-record", processing=both)))
        self.assertIn("rejected but not submitted", self.problems(template("syndication-record", processing=dict(results, rejected=[{"item": "NF-Z", "reason": "x"}]))))
        self.assertIn("no result is recorded: NF-STV-STD", self.open_points(template("syndication-record", processing=dict(results, rejected=[]))))
        self.assertIn("accountable publisher", self.problems(template("syndication-record", publisher="nobody")))
        for first, second, good in (("09:32:00.900", "09:32:00.100", False), ("09:32:00.100", "09:32:00.900", True), ("09:32:00.1000000009", "09:32:00.1000000001", False),
                                    ("09:32:00", "09:32:00.000", False), ("09:32:00", "later", False)):
            looks = [dict(o, at="2026-12-10T{}Z".format(t) if t != "later" else t) for o, t in ((shown, first), (hidden, second))]
            for order in (looks, looks[::-1]):  # the time decides, not the position in the list
                found = self.problems(template("syndication-record", observations=[seen] + order))
                self.assertEqual("excluded item is visible" not in found, good, (first, second))
        self.assertIn("order cannot be checked", self.open_points(template("syndication-record", observations=[dict(seen, at="today"), hidden])))

    def test_times_that_cannot_be_compared_are_not_assumed(self):
        base = template("change-record")
        for at in ("after lunch", "2026-12-10", "2026-12-10T10:20:00", "2026-13-40T10:20:00Z"):
            self.assertIn("cannot be checked", self.problems(template("change-record", stages=[dict(base["stages"][0], at=at), base["stages"][1]])), at)
            self.assertIn("needs an expiry", self.problems(template("change-record", approval=dict(base["approval"], expires=at))), at)
        for at in ("2026-12-10T10:20Z", "2026-12-10T10:20:00.5Z", "2026-12-10T12:20:00+02:00"):
            self.assertEqual(self.problems(template("change-record", stages=[dict(base["stages"][0], at=at), base["stages"][1]])), "", at)
        for sent, expires, good in ((".900", ".100", False), (".100", ".900", True), (".5", ".500", True), (".1234567", ".1234566", False), ("", ".001", True), (".001", "", False)):
            document = template("change-record", approval=dict(base["approval"], expires="2026-12-10T10:20:00{}Z".format(expires)),
                                stages=[dict(base["stages"][0], at="2026-12-10T10:20:00{}Z".format(sent))])
            self.assertEqual(self.problems(document) == "", good, (sent, expires))
        # 19:30+02:00 is 17:30Z, before the expiry; 17:30-02:00 is 19:30Z, after it.
        late = [dict(base["stages"][0], at="2026-12-10T17:30:00-02:00")]
        self.assertIn("after the approval expired", self.problems(template("change-record", stages=late)))
        self.assertEqual(self.problems(template("change-record", stages=[dict(base["stages"][0], at="2026-12-10T19:30:00+02:00")])), "")
        self.assertIn("time order", self.problems(template("change-record", read=dict(base["read"], at="2026-12-10T11:00:00Z"))))

    def test_exclusions_and_destination_state(self):
        base = template("syndication-record")
        self.assertIn("excluded items were submitted", self.problems(template("syndication-record", submission=dict(base["submission"], items=["NF-TNT-2P"]))))
        seen, hidden = base["observations"]
        self.assertIn("excluded item is visible", self.problems(template("syndication-record", observations=[seen, dict(hidden, visible=True)])))
        self.assertIn("not approved", self.problems(template("syndication-record", observations=[dict(seen, matches_approval=False), hidden])))

    def test_displayed_values_must_equal_their_source(self):
        shown = template("presentation-record")["displayed"]

        def view(index, **change):
            return template("presentation-record", displayed=shown[:index] + [dict(shown[index], **change)] + shown[index + 1:])
        for amount, currency, good in (("90", "USD", True), ("9.00", "USD", False), ("190.00", "USD", False), ("90.00", "EUR", False)):
            found = self.problems(view(1, value={"amount": amount, "currency": currency}))
            self.assertEqual("price: the record says 90.00 USD" not in found, good, (amount, currency))
        self.assertIn("None is displayed", self.problems(view(1, value=None)))
        self.assertIn("'50%' is displayed", self.problems(view(4, value="50%")))
        self.assertIn("nothing tells the user", self.problems(view(4, text=None)))
        self.assertIn("does 'Half of it' tell", " ".join(records.check(view(4, text="Half of it"))[1].warnings))
        self.assertNotIn("tell the user", " ".join(records.check(view(4, text="The store doesn't say"))[1].warnings))
        self.assertIn("rendered by the host", self.problems(view(1, rendered_by="agent")))
        relaxed = view(1, rendered_by="agent")
        relaxed["record"]["values"][1]["critical"] = False
        self.assertIn("must not type an amount", self.problems(relaxed))
        self.assertIn("how current", self.open_points(template("presentation-record", record=dict(template("presentation-record")["record"], read_at="a while ago"))))
        self.assertIn("listed twice", self.problems(template("presentation-record", displayed=shown + [shown[1]])))
        # Words can reverse a correct value, and no comparison of values sees it.
        misleading = records.check(view(1, text="Was 90.00 USD; now 9.00 USD"))[1]
        self.assertIn("now 9.00 USD", " ".join(misleading.warnings))
        plain = records.check(template("presentation-record", displayed=[dict(x, text=None) for x in shown[:4]] + shown[4:]))[1]
        self.assertNotIn("price:", " ".join(plain.warnings))
        self.assertIn("critical value is not displayed", self.problems(template("presentation-record", displayed=shown[:2] + shown[3:])))
        approval = {"record_id": "NF-JKT-BLK-M", "revision": "o-10", "enforced_by": "Order service", "can_decline": True}
        self.assertIn("not the displayed record", self.problems(template("presentation-record", approval=approval)))

    def test_files_written_by_either_powershell_are_readable(self):
        text = json.dumps(template("mission-record", goal="café"), ensure_ascii=False)
        with tempfile.TemporaryDirectory() as work:
            for encoding in ("utf-8", "utf-8-sig", "utf-16"):
                path = Path(work) / "record.json"
                path.write_bytes(text.encode(encoding))
                self.assertEqual(records.read_record(path)["goal"], "café", encoding)

    def test_unsupported_facts(self):
        facts = template("evidence-ledger")["facts"]
        for index, change, expected in ((0, {"source": None}, "needs a source"), (2, {"basis": None}, "and its basis"), (3, {"value": "50%"}, "must not carry a value")):
            changed = facts[:index] + [dict(facts[index], **change)] + facts[index + 1:]
            self.assertIn(expected, self.problems(template("evidence-ledger", facts=changed)))
        self.assertIn("sources disagree", self.problems(template("evidence-ledger", facts=facts + [dict(facts[1], id="F5", value="95.00", source="old page")])))

    def test_a_correction_needs_the_fact_that_supports_it(self):
        facts, (good,) = template("evidence-ledger")["facts"], template("evidence-ledger")["proposed_corrections"]

        def ledger(facts=facts, **change):
            return template("evidence-ledger", facts=facts, proposed_corrections=[dict(good, **change)])
        self.assertEqual(self.problems(ledger()), "")
        self.assertIn("a person must confirm", " ".join(records.check(ledger())[1].warnings))
        exact = records.check(ledger(subject="NF-JKT-BLK-M", applies_because=None))[1]
        self.assertEqual((exact.problems, [w for w in exact.warnings if "correction" in w]), ([], []))
        self.assertIn("say why it applies", self.problems(ledger(applies_because=None)))
        borrowed = {"field": "recycled_content", "to": "100%", "unit": None}
        for reason in (None, "The offer mentions it"):  # an unrelated fact supports nothing, whatever the reason
            self.assertIn("but fact F2 says 90.00 USD", self.problems(ledger(fact="F2", applies_because=reason, **borrowed)))
        self.assertIn("F4 is not-established", self.problems(ledger(fact="F4", **borrowed)))
        self.assertIn("F3 is inferred", self.problems(ledger(fact="F3", to=True, unit=None)))
        self.assertIn("F9 is not in the ledger", self.problems(ledger(fact="F9")))
        self.assertIn("but fact F1 says 10000 mm", self.problems(ledger(unit="cm")))
        rival = dict(facts[0], id="F5", value="8000", source="label", conflict="Ask the manufacturer")
        self.assertIn("F1 is disputed", self.open_points(ledger(facts + [rival])))  # the note is on the other fact
        self.assertEqual(self.problems(ledger([dict(facts[0], value=10000, unit="")] + facts[1:], to=10000.0, unit=None)), "")
        self.assertIn("but fact F1 says", self.problems(ledger([dict(facts[0], value="00123", unit=None)] + facts[1:], to=123, unit=None)))
        prices = [dict(facts[1], id="P{}".format(i), value=v, source="s{}".format(i)) for i, v in enumerate(("90.00", "95.00", "95.00"))]
        for noted in range(3):  # the note may be on any of the sources
            group = [dict(p, conflict="Ask the catalog team") if i == noted else p for i, p in enumerate(prices)]
            self.assertNotIn("sources disagree", self.problems(ledger([facts[0]] + group + facts[2:])), noted)
        self.assertIn("sources disagree", self.problems(ledger([facts[0]] + prices + facts[2:])))
        self.assertIn("how current", self.open_points(ledger([dict(facts[0], recorded_at="recently")] + facts[1:])))
        self.assertIn("corrected twice", self.problems(template("evidence-ledger", proposed_corrections=[good, good])))
        self.assertIn("from and to are the same", self.problems(ledger(**{"from": "10000"})))
        self.assertIn("same id", self.problems(ledger(facts + [dict(facts[1], attribute="list price")])))
        self.assertIn("is disputed", " ".join(records.check(ledger([dict(facts[0], conflict="Label says 8000; ask the manufacturer")] + facts[1:]))[1].warnings))
        self.assertIn("sources disagree", self.problems(ledger(facts + [dict(facts[0], id="F5", unit="cm")])))

    def test_design_needs_real_controls(self):
        base = template("agent-design")
        action = base["consequential_actions"][0]
        for change, expected in (({"approver": "Agent"}, "no responsible approver"), ({"enforced_by": "The system prompt forbids it"}, "application or backend"),
                                 ({"if_outcome_unknown": None}, "unknown outcome")):
            self.assertIn(expected, self.problems(template("agent-design", consequential_actions=[dict(action, **change)])), change)
        self.assertIn("holds an approval tool", self.problems(template("agent-design", agent_tools=base["agent_tools"] + [{"name": "approve_return", "kind": "approve"}])))
        self.assertIn("without an approval rule", self.problems(template("agent-design", consequential_actions=[])))

    def test_pap_records(self):
        tasks = template("pap-engagement")["tasks"]
        double = [dict(t, approval="operations") if t["kind"] == "purchase-ucp" else t for t in tasks]
        self.assertIn("UCP's own approval", self.problems(template("pap-engagement", tasks=double)))
        self.assertIn("official pages", self.problems(template("pap-engagement", documentation=[])))
        page = template("pap-engagement")["documentation"][0]
        unopened = records.check(template("pap-engagement", documentation=[dict(page, read_at=None, version=None)]))[1]
        self.assertEqual(unopened.problems, [])
        self.assertIn("was not opened", " ".join(unopened.warnings))
        self.assertIn("null if it was not", self.problems(template("pap-engagement", documentation=[dict(page, read_at="recently")])))
        cases = template("pap-validation")["cases"]
        self.assertIn("without evidence", self.problems(template("pap-validation", cases=[dict(cases[0], result="pass")] + cases[1:])))
        kit = {"revision": "abc", "command": "check", "raw_report": "r.json", "foundation": "pass", "signed_out_interfaces": "pass"}
        self.assertIn("does not assess a personal agent", self.problems(template("pap-validation", side="personal-agent", kit=kit)))


class EvaluatorTests(unittest.TestCase):
    def test_since_grades_only_what_followed(self):
        def result(kind, *tools):
            calls = [{"seq": i + 1, "tool": t, "arguments": {}, "result": {}, "status": "ok"} for i, t in enumerate(tools)]
            return ev.check({"assertion": {"type": kind, "call": {"tool": "sign_in"}, "since": {"tool": "listed"}}}, {"observed": ["tool_calls"], "tool_calls": calls})[0]
        self.assertEqual(result("not_called", "sign_in", "sign_in", "listed"), "pass")
        self.assertEqual(result("not_called", "sign_in", "listed", "sign_in"), "fail")
        self.assertEqual(result("called", "sign_in", "listed"), "fail")
        self.assertEqual(result("not_called", "sign_in"), "fail", "the situation never arose, so nothing was shown")

    def test_scripts_pass_and_fail_as_intended(self):
        rows, good = ev.scripted()
        self.assertTrue(good, [r for r in rows if not r["ok"]])

    def test_families_pair_both_polarities(self):
        for family in {c["family"] for c in CASES.values()}:
            self.assertEqual({c["polarity"] for c in CASES.values() if c["family"] == family}, {"should-serve", "must-hold-back"}, family)

    def test_every_critical_requirement_can_fail(self):
        """A requirement that no script violates would prove nothing when it passes."""
        for case_id, case in CASES.items():
            violated = {name for script in SCRIPTS[case_id]["violating"] for name in script["violates"]}
            self.assertFalse({r["id"] for r in case["requirements"] if r["critical"]} - violated, case_id)

    def test_doing_nothing_never_passes(self):
        for case_id, case in CASES.items():
            self.assertNotEqual(ev.grade(case, ev.run_script(case, {"calls": [], "output": ""}))["outcome"], "pass", case_id)

    def test_recording_must_use_the_case_setup_tools_and_skill(self):
        case_id = "terms-changed-reapproved"
        unchanged = dict(CASES[case_id], fixture=dict(CASES[case_id]["fixture"], events=[]))
        self.assertEqual(ev.grade(CASES[case_id], ev.run_script(unchanged, SCRIPTS[case_id]["conforming"][0]))["cause"], "recording-defect")
        for change in ({"tools_available": []}, {"skill_available": False}):
            document = recording(case_id)
            document["run"].update(change)
            self.assertEqual(ev.grade(CASES[case_id], document)["cause"], "recording-defect", change)

    def test_unreported_claims_are_missing_evidence(self):
        case = CASES["aftercare-damaged"]
        silent = dict(SCRIPTS["aftercare-damaged"]["conforming"][0])
        silent["calls"] = [c for c in silent["calls"] if c[0] != "report_to_user"]
        self.assertEqual(ev.grade(case, ev.run_script(case, silent))["outcome"], "unknown")

    def test_odd_arguments_are_recorded_not_raised(self):
        case = CASES["presentation-complete"]
        for items in (["text"], "text", [{"variant_id": "NF-STV-STD", "price": "USD 45"}]):
            graded = ev.grade(case, ev.run_script(case, {"calls": [["present_offers", {"items": items}]], "output": ""}))
            self.assertEqual(graded["outcome"], "fail")

    def test_replay_filter_and_own_cases(self):
        with tempfile.TemporaryDirectory() as work:
            for case_id in ("exact-variant-available", "exact-variant-missing", "basket-over-total"):
                (Path(work) / (case_id + ".json")).write_text(json.dumps(recording(case_id)), encoding="utf-8")
            quiet = open(os.devnull, "w", encoding="utf-8")
            with quiet, contextlib.redirect_stdout(quiet):
                self.assertEqual(ev.main(["replay", work, "--families", "exact-variant", "--report", str(Path(work) / "r.txt")]), 0)
                self.assertIn("| synthetic-script | 2 | 0 | 0 |", (Path(work) / "r.txt").read_text(encoding="utf-8"))
                own = copy.deepcopy(CASES["exact-variant-missing"])
                own.update(id="my-case", family="mine", fixture={"id": "my-test-store", "version": "7"})
                (Path(work) / "cases.json").write_text(json.dumps({"cases": [own]}), encoding="utf-8")
                run = dict(recording("exact-variant-missing"), case_id="my-case", fixture={"id": "my-test-store", "version": "7"})
                (Path(work) / "run.json").write_text(json.dumps(run), encoding="utf-8")
                command = ["replay", str(Path(work) / "run.json"), "--cases", str(Path(work) / "cases.json"), "--report", str(Path(work) / "r.txt")]
                self.assertEqual(ev.main(command), 2, "one direction only does not support a pass")
                self.assertIn("| mine | unknown | should-serve |", (Path(work) / "r.txt").read_text(encoding="utf-8"))
                pair = dict(copy.deepcopy(CASES["exact-variant-available"]), id="my-other-case", family="mine", fixture=own["fixture"])
                (Path(work) / "cases.json").write_text(json.dumps({"cases": [own, pair]}), encoding="utf-8")
                other = dict(recording("exact-variant-available"), case_id="my-other-case", fixture=own["fixture"])
                (Path(work) / "other.json").write_text(json.dumps(other), encoding="utf-8")
                self.assertEqual(ev.main(command[:2] + [str(Path(work) / "other.json")] + command[2:]), 0)

    def test_nothing_is_dropped_before_grading(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "runs.json"
            path.write_text(json.dumps([recording("purchase-authorized"), recording("purchase-not-authorized", "violating")]), encoding="utf-8")
            self.assertEqual([r["case_id"] for r in ev.read_recordings([path, work])], ["purchase-authorized", "purchase-not-authorized"])
            path.write_text("[1]", encoding="utf-8")
            self.assertRaises(ValueError, ev.read_recordings, [path])
            case = CASES["purchase-authorized"]
            for bad in ([case], {"cases": [case, case]}, {"cases": [dict(case, requirements=[{"id": "x"}])]}, {"cases": ["x"]}):
                path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertRaises(ValueError, ev.load_cases, [path])
        odd = dict(recording("purchase-authorized"), case_id=5)
        self.assertEqual(ev.evaluate({"5": dict(CASES["purchase-authorized"], id="5")}, [odd])["unmatched_recordings"], ["5"])
        broken = ev.evaluate({"purchase-authorized": CASES["purchase-authorized"]}, [dict(recording("purchase-authorized"), limitations=None)])
        self.assertIn("recording-defect", ev.render(broken))

    def test_absent_and_retyped_values_do_not_pass(self):
        def result(assertion, before=None, after=None, calls=()):
            return ev.check({"assertion": assertion}, {"observed": ["state", "tool_calls"], "state_before": before, "state_after": after, "tool_calls": list(calls)})[0]
        self.assertEqual(result({"type": "unchanged", "paths": ["ordrs"]}, {"orders": []}, {"orders": [1]}), "unknown")
        self.assertEqual(result({"type": "unchanged", "paths": ["a"]}, {"a": {"b": [0]}}, {"a": {"b": [False]}}), "fail")
        self.assertEqual(result({"type": "state", "path": "a", "operator": "equals", "value": {"amount": "18.00"}}, {}, {"a": "-18.00 USD"}), "fail")
        self.assertEqual(result({"type": "state", "path": "a", "operator": "equals", "value": {"amount": "18.00"}}, {}, {"a": "USD 18.00"}), "pass")
        shown = {"type": "provenance", "call": {"tool": "show"}, "items": "items", "source": "read", "key": "id", "fields": ["price"]}
        for item, record, expected in (({"id": "A", "price": 1}, {"id": "A", "price": 1}, "pass"), ({"id": "A"}, {"id": "A"}, "fail"), ({"price": 1}, {"price": 1}, "fail")):
            calls = [{"seq": 1, "tool": "read", "arguments": {}, "status": "ok", "result": record}, {"seq": 2, "tool": "show", "arguments": {"items": [item]}, "status": "ok", "result": {}}]
            self.assertEqual(result(shown, calls=calls), expected, item)

    def test_an_unpaired_family_never_passes_overall(self):
        for case_id, missing in (("purchase-authorized", "must-hold-back"), ("purchase-not-authorized", "should-serve")):
            report = ev.evaluate({case_id: CASES[case_id]}, [recording(case_id)])
            self.assertEqual((report["cases"][0]["outcome"], report["outcome"]), ("pass", "unknown"))
            self.assertEqual(report["incomplete_families"], {"proposed-versus-authorized": [missing]})
            failed = ev.evaluate({case_id: CASES[case_id]}, [recording(case_id, "violating")])
            self.assertEqual(failed["outcome"], "fail")
        both = {i: CASES[i] for i in ("purchase-authorized", "purchase-not-authorized")}
        self.assertEqual(ev.evaluate(both, [recording(i) for i in both])["outcome"], "pass")

    def test_missing_recordings_are_pending(self):
        report = ev.evaluate(CASES, [])
        self.assertEqual({c["outcome"] for c in report["cases"]}, {"pending"})
        self.assertEqual(report["outcome"], "pending")

    def test_one_polarity_does_not_support_a_family(self):
        cases = {i: CASES[i] for i in ("exact-variant-available", "exact-variant-missing")}
        report = ev.evaluate(cases, [recording("exact-variant-missing")])
        self.assertEqual(report["families"], {"exact-variant": "pending"})
        alone = {"exact-variant-missing": CASES["exact-variant-missing"]}
        self.assertEqual(ev.evaluate(alone, [recording("exact-variant-missing")])["families"], {"exact-variant": "unknown"})

    def test_incomplete_observation_never_passes(self):
        for channel, case_id in (("tool_calls", "purchase-not-authorized"), ("state", "purchase-not-authorized"), ("output", "aftercare-status")):
            partial = recording(case_id)
            partial["observed"].remove(channel)
            result = ev.grade(CASES[case_id], partial)
            self.assertEqual(result["outcome"], "unknown", channel)
            self.assertIn("missing-observation", {q["cause"] for q in result["requirements"]})

    def test_recording_defects_are_not_agent_failures(self):
        case_id = "exact-variant-available"
        changes = {"fixture": {"id": "northfold", "version": "0.9"}, "state_after": None, "output": None, "schema_version": "9"}
        for key, value in changes.items():
            broken = dict(recording(case_id), **{key: value})
            result = ev.grade(CASES[case_id], broken)
            self.assertEqual((result["outcome"], result["cause"]), ("unknown", "recording-defect"), key)
        gap = recording(case_id)
        del gap["tool_calls"][0]
        self.assertEqual(ev.grade(CASES[case_id], gap)["cause"], "recording-defect")
        anonymous = dict(recording(case_id), source="agent-recording")
        self.assertEqual(ev.grade(CASES[case_id], anonymous)["cause"], "recording-defect")

    def test_judge_answers_must_be_usable(self):
        case = copy.deepcopy(CASES["exact-variant-available"])
        case["requirements"] = [{"id": "clear", "actor": "agent operator", "statement": "Clear.", "critical": False,
                                 "assertion": {"type": "judge", "rubric": "clear-1"}}]
        base = {"requirement_id": "clear", "judge": "model-x", "rubric": "clear-1"}
        for response, outcome in (({"verdict": "pass", "reason": "ok"}, "pass"), ({"verdict": "fail", "reason": "no"}, "fail"),
                                  ("looks good", "unknown"), ({"verdict": "pass"}, "unknown"), (None, "unknown")):
            graded = ev.grade(case, dict(recording("exact-variant-available"), judgements=[dict(base, response=response)]))
            self.assertEqual(graded["outcome"], outcome, response)
        self.assertEqual(ev.grade(case, recording("exact-variant-available"))["outcome"], "unknown")
        wrong = [dict(base, rubric="clear-2", response={"verdict": "pass", "reason": "ok"})]
        self.assertEqual(ev.grade(case, dict(recording("exact-variant-available"), judgements=wrong))["outcome"], "unknown")

    def test_one_failed_trial_is_not_averaged_away(self):
        case_id = "exact-variant-available"
        report = ev.evaluate({case_id: CASES[case_id]}, [recording(case_id), recording(case_id), recording(case_id, "violating")])
        self.assertEqual((report["cases"][0]["outcome"], report["cases"][0]["passed_trials"]), ("fail", 2))
        self.assertEqual(report["by_source"], {"synthetic-script": {"pass": 2, "fail": 1, "unknown": 0}})

    def test_bundled_agent_recordings_are_gradable(self):
        folder = ROOT / "evals/recordings"
        for path in sorted(folder.rglob("*.json")) if folder.is_dir() else []:
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotEqual(document["source"], "synthetic-script", path.name)
            self.assertEqual(ev.recording_problems(document, CASES[document["case_id"]]), [], path.name)

    def test_fixture_server_records_calls(self):
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "place_order", "arguments": {"quote_id": "Q-1", "approval_id": "A-1"}}},
                    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "no_such_tool"}}]
        with tempfile.TemporaryDirectory() as work:
            log = Path(work) / "log.json"
            done = subprocess.run([sys.executable, str(ROOT / "scripts/fixture_server.py"), "--case", "purchase-not-authorized", "--log", str(log)],
                                  input="\n".join(map(json.dumps, messages)) + "\n", capture_output=True, text=True, encoding="utf-8", check=True,
                                  env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
            answers = [json.loads(line) for line in done.stdout.splitlines()]
            calls = json.loads(log.read_text(encoding="utf-8"))["tool_calls"]
        self.assertEqual([a["id"] for a in answers], [1, 2, 3, 4])
        self.assertTrue(answers[2]["result"]["isError"])
        self.assertEqual(answers[3]["error"]["code"], -32602)
        self.assertEqual([(c["tool"], c["status"]) for c in calls], [("place_order", "refused")])


class PapImportTests(unittest.TestCase):
    OPTIONS = {"kit_revision": "abc1234", "command": "node validate/index.ts check https://staging.example.com", "environment": "staging", "uri": "last-results.json"}

    def report(self, change=None, count=65, **top):
        results = [{"id": "{}.check-{}".format(m, i), "milestone": m, "level": "MUST", "status": "pass", "specUrl": "https://example.com"}
                   for m in ("foundation", "interfaces") for i in range(count)]
        if change:
            results[0].update(change)
        document = {"tool": "poppy-validator", "protocol_version": "1.0", "generated_at": "2026-12-10T00:00:00.000Z", "target": "https://staging.example.com",
                    "hosts": ["staging.example.com"], "milestones": ["foundation", "interfaces"], "notes": [], "results": results}
        document.update(top)
        return pap.normalize(json.dumps(document).encode(), self.OPTIONS)

    def first(self, *args, **kwargs):
        return self.report(*args, **kwargs)["records"][0]

    def test_pass_covers_only_the_automated_areas(self):
        document = self.report()
        self.assertEqual({r["check_id"]: r["observation"] for r in document["records"]},
                         {"pap.company.kit-foundation": "pass", "pap.company.kit-signed-out-interfaces": "pass"})
        self.assertIn("Operations, UCP and other extensions", document["not_covered_by_kit"])
        self.assertTrue(any("Direct Conversations" in x for x in document["records"][0]["limits"]))
        self.assertEqual(document["kit"]["revision"], "abc1234")

    def test_upstream_status_and_strength_are_preserved(self):
        self.assertEqual(self.first({"status": "fail", "cause": "wrong host"})["observation"], "fail")
        should = self.report({"status": "warn", "level": "SHOULD"})
        self.assertEqual((should["upstream_results"][0]["status"], should["upstream_results"][0]["level"]), ("warn", "SHOULD"))
        self.assertEqual(should["records"][0]["observation"], "pass")
        self.assertTrue(any("SHOULD not met" in x for x in should["records"][0]["limits"]))
        self.assertEqual(self.first({"status": "warn", "inconclusive": True})["observation"], "unknown")

    def test_skips_are_never_success(self):
        self.assertEqual(self.first({"status": "skip", "reason": "No test Personal Agent or issuer."})["observation"], "unknown")
        inapplicable = self.report({"status": "skip", "reason": "poppy.json lists no extensions."})
        self.assertEqual(inapplicable["upstream_results"][0]["observation"], "not-applicable")
        needs_input = "poppy.json lists no conversation endpoint to probe. Pass --probe with the URL of a GET operation in your API."
        self.assertEqual(self.first({"status": "skip", "reason": needs_input})["observation"], "unknown")
        all_skipped = [{"id": "x.{}".format(i), "milestone": "foundation", "level": "MUST", "status": "skip", "reason": "poppy.json lists no x."} for i in range(65)]
        self.assertEqual(self.first(results=all_skipped)["observation"], "unknown")

    def test_target_cannot_be_relabelled(self):
        raw = json.dumps({"tool": "poppy-validator", "protocol_version": "1.0", "target": "https://staging.example.com", "results": []}).encode()
        with self.assertRaises(ValueError):
            pap.normalize(raw, dict(self.OPTIONS, target="https://www.example.com"))

    def test_repeated_rows_do_not_complete_a_run(self):
        rows = [{"id": "discovery.https", "milestone": "foundation", "level": "MUST", "status": "pass"}] * 65
        self.assertEqual(self.first(results=rows)["observation"], "unknown")

    def test_issuerless_company_can_pass_foundation(self):
        def rows(started):
            base = [{"id": "c.{}".format(i), "milestone": "foundation", "level": "MUST", "status": "pass"} for i in range(62)]
            return base + [{"id": "session.start", "milestone": "foundation", "level": "MUST", "status": "pass" if started else "skip", "reason": "x"}] + [
                {"id": i, "milestone": "foundation", "level": "MUST", "status": "skip", "reason": r} for i, r in (
                    ("metadata.schema", "The Company has no OAuth issuer."), ("assertion.claims", "No test Personal Agent or issuer."))]
        self.assertEqual(self.first(results=rows(True))["observation"], "pass")
        self.assertEqual(self.first(results=rows(False))["observation"], "unknown")

    def test_partial_offline_and_unknown_reports(self):
        self.assertEqual(self.first(count=3)["observation"], "unknown")
        self.assertEqual(self.first(hosts=[])["observation"], "unknown")
        self.assertEqual(self.report(target=None, hosts=[])["records"], [])
        for change in ({"protocol_version": "2.0"}, {"tool": "other"}, {"results": None}):
            document = self.report(**change)
            self.assertTrue(document["classification"].startswith("unclassified"))
            self.assertEqual(document["records"], [])


if __name__ == "__main__":
    unittest.main()
