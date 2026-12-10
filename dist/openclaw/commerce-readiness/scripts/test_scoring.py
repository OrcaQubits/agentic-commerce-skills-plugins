#!/usr/bin/env python3
"""Offline regressions for result classification, scope, safety and reporting.

The file keeps its 1.x name because deployment builds run it by path.
Run: python scripts/test_scoring.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_baseline  # noqa: E402
import probe_catalog  # noqa: E402
import probe_trust  # noqa: E402
import read_report  # noqa: E402
import readiness_audit  # noqa: E402
from fixtures_http import HOME, SITE, TIMEOUT, page, reply, run  # noqa: E402
from lib.catalog import CHECKS, GROUPS, OPERATIONS, PROFILES, InputError, report_errors, validate_supplied  # noqa: E402
from lib.jsonschema_lite import errors  # noqa: E402
from lib.legacy import read_legacy  # noqa: E402
from probe_agent_access import root_disallowed  # noqa: E402
from lib.probe import distinct_surface, extract_jsonld, fetch, origin_of, surface_answers, ucp_endpoints  # noqa: E402
from lib.redact import redact  # noqa: E402
from lib.report import MARKER, headline, render_markdown, write_report  # noqa: E402
from lib.request_policy import AddressRefused, RequestPolicy, RequestRefused, address_reason  # noqa: E402

PRODUCT = {"@type": "Product", "sku": "A-1", "offers": {"price": "10.00", "priceCurrency": "USD", "availability": "InStock"}}
UCP = {"ucp": {"version": "2026-08-25", "services": {"dev.ucp.shopping": [
    {"transport": "rest", "endpoint": "https://api.shop.example/ucp"}]}, "payment_handlers": {"com.example.pay": [{"id": "p"}]}}}
ACP_SESSION = {"id": "cs_1", "status": "not_ready_for_payment", "currency": "usd", "line_items": [], "totals": [],
               "fulfillment_options": [], "messages": [], "links": [],
               "capabilities": {"payment": {"handlers": [{"id": "card"}]}}}
ACP_CONFIG = {"acp": {"api_base_url": "https://api.shop.example", "test_item_id": "test-item"}}
PRODUCT_CONFIG = {"product_urls": [SITE + "/products/a"]}
NOW = "2026-12-10T00:00:00Z"


def record(check_id, **kwargs):
    base = {"check_id": check_id, "kind": "observation", "observation": "pass", "reason": "Observed.", "method": "live-integration",
            "statement": "Recorded result.", "source": "test run 1", "recorded_at": NOW, "target": SITE}
    base.update(kwargs)
    return {k: v for k, v in base.items() if v is not None}


class ParserTests(unittest.TestCase):
    def test_surface_guards(self):
        def mk(status, **headers):
            return {"status": status, "headers": {k.replace("_", "-"): v for k, v in headers.items()}}
        for response in (mk(404), mk(0), mk(307, content_type="text/plain"), mk(200, content_type="text/html; charset=utf-8")):
            self.assertFalse(surface_answers(response))
        for response in (mk(200, content_type="application/json"), mk(405, content_type="text/html"), mk(401)):
            self.assertTrue(surface_answers(response))
        wallpaper = mk(405, content_type="text/html")  # nginx answering OPTIONS on any path
        self.assertFalse(distinct_surface(mk(405, content_type="text/html"), wallpaper))
        self.assertTrue(distinct_surface(mk(401), wallpaper))
        self.assertTrue(distinct_surface(mk(405, allow="POST", content_type="text/html"), wallpaper))
        self.assertTrue(distinct_surface(mk(405, content_type="application/json"), wallpaper))
        self.assertFalse(distinct_surface(mk(307), mk(404)))

    def test_ucp_endpoints_and_origin(self):
        self.assertEqual(ucp_endpoints(UCP["ucp"]), {"rest": "https://api.shop.example/ucp"})
        self.assertEqual(ucp_endpoints({"services": {"mcp": {"endpoint": "https://y/mcp"}}}), {"mcp": "https://y/mcp"})
        for empty in ({}, {"services": None}, {"services": {"x": [{"transport": "rest", "endpoint": 5}]}}):
            self.assertEqual(ucp_endpoints(empty), {})
        self.assertEqual(origin_of("shop.example.com/store?x=1"), ("https://shop.example.com", "shop.example.com"))
        self.assertEqual(origin_of("http://a.b"), ("http://a.b", "a.b"))

    def test_jsonld_flattening_skips_broken_blocks(self):
        html = page({"@graph": [{"@type": "Product"}, {"@type": "BreadcrumbList"}]}, [{"@type": "Offer"}], "{broken")["body"]
        self.assertEqual([o.get("@type") for o in extract_jsonld(html)], [None, "Product", "BreadcrumbList", "Offer"])

    def test_schema_validator_is_strict(self):
        self.assertTrue(errors(True, {"type": "integer"}))
        self.assertTrue(errors(1, {"const": True}))
        with self.assertRaises(ValueError):
            errors({}, {"oneOf": []})


class CatalogContractTests(unittest.TestCase):
    def test_profiles_reference_known_checks_once(self):
        for profile in PROFILES.values():
            ids = [c["id"] for c in profile["checks"]]
            self.assertEqual(len(ids), len(set(ids)), profile["id"])
            self.assertFalse(set(ids) - set(CHECKS), profile["id"])
            self.assertTrue(profile["limits"], profile["id"])
        used = {c["id"] for p in PROFILES.values() for c in p["checks"]}
        self.assertEqual(used, set(CHECKS))

    def test_every_executable_check_has_exactly_one_probe(self):
        owners = [c for module in readiness_audit.PROBES.values() for c in module.CHECKS]
        self.assertEqual(sorted(owners), sorted(c for c in CHECKS if CHECKS[c]["execution"] != "supplied"))
        for check in CHECKS.values():
            self.assertEqual(check["execution"] == "active", check["operation"] is not None, check["id"])
            self.assertIn(check["operation"], list(OPERATIONS) + [None])
            self.assertFalse(set(check["depends_on"]) - set(CHECKS))

    def test_official_requirements_have_locators(self):
        for check in CHECKS.values():
            if check["requirement"]["basis"] == "official-requirement":
                self.assertTrue(check["requirement"]["url"].startswith("https://"), check["id"])

    def test_access_remediation_is_not_a_protocol(self):
        self.assertIsNone(CHECKS["r1.named-ua-fetch"]["remediation"]["skill"])
        self.assertIn("site-protection", CHECKS["r1.named-ua-fetch"]["owner"])


class RequestPolicyTests(unittest.TestCase):
    def test_default_mode_sends_no_active_commerce_request(self):
        rich = {"/.well-known/ucp": reply(body=UCP), 
                "/products/a": page(PRODUCT)}
        config = dict(PRODUCT_CONFIG, ucp={"test_item_id": "t", "platform_profile_url": "https://agent.example/p"},
                      nlweb={"endpoint": SITE + "/ask"}, mcp={"endpoint": SITE + "/mcp", "expected_tools": ["x"]}, **ACP_CONFIG)
        for profile in PROFILES:
            with self.subTest(profile=profile):
                _, report, site = run(rich, profile, config=config)
                self.assertEqual(site.writes(), [])
                self.assertEqual(report["execution"]["mode"], "default")
                self.assertEqual(report["execution"]["active_requests"], [])

    def test_policy_reads_the_body_rather_than_a_label(self):
        policy = RequestPolicy()
        self.assertEqual(policy.check("POST", SITE + "/mcp", '{"jsonrpc":"2.0","method":"tools/list"}'), "read-only-rpc")
        for body in ('{"jsonrpc":"2.0","method":"tools/call"}', "{not json", "{}", None):
            with self.assertRaises(RequestRefused):
                policy.check("POST", SITE + "/mcp", body)
        for method in ("PUT", "DELETE", "PATCH"):
            with self.assertRaises(RequestRefused):
                policy.check(method, SITE + "/")
        with self.assertRaises(RequestRefused):
            policy.check("GET", SITE + "/", body="{}")

    def test_active_mode_needs_operation_and_target(self):
        for operations, targets in ((["acp.checkout.create"], []), ([], ["shop.example"]), (["pay.now"], ["shop.example"])):
            with self.assertRaises(ValueError):
                RequestPolicy(operations, targets)
        policy = RequestPolicy(["acp.checkout.create"], ["https://api.shop.example/x"])
        self.assertEqual(policy.check("POST", "https://api.shop.example:443/c", "{}", "acp.checkout.create"), "active")
        for url, operation in (("https://other.example/c", "acp.checkout.create"), ("https://api.shop.example/c", "ucp.checkout.create")):
            with self.assertRaises(RequestRefused):
                policy.check("POST", url, "{}", operation)

    def test_advertised_endpoint_cannot_redirect_authorization(self):
        services = {"dev.ucp.shopping": [{"transport": "rest", "endpoint": "https://victim.example"}]}
        found, _, site = run({"/.well-known/ucp": reply(body={"ucp": dict(UCP["ucp"], services=services)})}, "checkout-ucp",
                             config={"ucp": {"test_item_id": "t", "platform_profile_url": "https://agent.example/p"}},
                             active=["ucp.checkout.create"], targets=["shop.example"])
        self.assertEqual(site.writes(), [])
        self.assertEqual(found["r4.ucp-checkout"]["observation"], "blocked")
        self.assertIn("victim.example", found["r4.ucp-checkout"]["blocked_by"][0])

    def test_private_addresses(self):
        for address in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "::1", "::ffff:127.0.0.1", "fe80::1%eth0"):
            self.assertTrue(address_reason(address), address)
        self.assertIsNone(address_reason("1.1.1.1"))
        policy = RequestPolicy(block_private=True)
        for url in ("http://127.0.0.1/", "http://[::1]/", "file:///etc/passwd"):
            with self.assertRaises(AddressRefused):
                policy.check_url(url)

    def test_private_advertised_endpoint_leaves_one_check_unknown(self):
        site_doc = {"resource": SITE, "authorization_servers": ["https://127.0.0.1"]}
        from fixtures_http import FakeSite
        site = FakeSite({"/.well-known/oauth-protected-resource": reply(body=site_doc)})
        policy = RequestPolicy(block_private=True)
        with patch("socket.getaddrinfo", side_effect=lambda h, *a, **k: [(0, 0, 0, "", ("127.0.0.1" if h == "127.0.0.1" else "1.1.1.1", 0))]):
            report = readiness_audit.assess(SITE, policy=policy, transport=site)
        found = {f["check_id"]: f for f in report["findings"]}
        self.assertEqual(report["tool_errors"], [])
        self.assertEqual(found["r6.identity-metadata"]["observation"], "unknown")
        self.assertFalse(any("127.0.0.1" in c["url"] for c in site.calls))


class ClassificationTests(unittest.TestCase):
    def assertResult(self, finding, observation, code=None):
        self.assertEqual((finding["observation"], finding["reason_code"] if code else None), (observation, code), finding["reason"])

    def test_tool_failure_is_not_a_site_failure(self):
        with patch.object(probe_catalog, "find_product_urls", side_effect=RuntimeError("boom")):
            found, report, _ = run()
        self.assertResult(found["r3.product-markup"], "unknown", "tool-error")
        self.assertEqual(found["r3.product-markup"]["next_action"]["type"], "test-tool-fix")
        self.assertEqual(report["tool_errors"][0]["component"], "catalog")
        self.assertIn("boom", report["tool_errors"][0]["error"])
        self.assertResult(found["r1.baseline-fetch"], "pass")

    def test_malformed_output_is_a_site_failure(self):
        broken = reply(body='{"ucp": ', ctype="application/json")
        found, report, _ = run({"/.well-known/ucp": broken})
        self.assertResult(found["r2.ucp-profile"], "fail", "malformed-document")
        self.assertEqual(report["tool_errors"], [])
        found, _, _ = run({"/.well-known/ucp": reply(body={"ucp": {"version": "2026-08-25"}})})
        self.assertResult(found["r2.ucp-profile"], "fail", "schema-violation")

    def test_unsupported_response_is_a_tool_gap(self):
        found, _, _ = run({"/.well-known/ucp": dict(reply(body=UCP), truncated=True)})
        self.assertResult(found["r2.ucp-profile"], "unknown", "unsupported-response")
        self.assertEqual(found["r2.ucp-profile"]["next_action"]["type"], "test-tool-fix")

    def test_timeout_fails_reachability_only(self):
        routes = {path: TIMEOUT for path in ("/sitemap.xml", "/robots.txt", "/llms.txt", "/.well-known/ucp",
                                             "/.well-known/agent-card.json", "/.well-known/oauth-protected-resource", "/products/a",
                                             "http://shop.example/")}
        found, _, _ = run(routes, home=TIMEOUT, config=PRODUCT_CONFIG)
        self.assertResult(found["r1.baseline-fetch"], "fail", "not-served")
        failures = [i for i, f in found.items() if f["observation"] == "fail"]
        self.assertEqual(failures, ["r1.baseline-fetch"])
        for check in ("r3.product-markup", "r2.ucp-profile", "r5.ucp-payment-handlers", "r6.identity-metadata", "r1.named-ua-fetch"):
            self.assertResult(found[check], "unknown")

    def test_guessed_or_unselected_document_is_not_a_gap(self):
        found, _, _ = run()
        for check in ("r2.ucp-profile", "r2.a2a-agent-card", "r2.pap-document", "r4.mcp-tools", "r5.payment-challenge"):
            self.assertResult(found[check], "not-applicable", "route-not-selected")
        catch_all = reply(body="<!doctype html>app", ctype="text/html")
        found, _, _ = run({"/.well-known/ucp": catch_all, "/llms.txt": catch_all})
        self.assertResult(found["r2.ucp-profile"], "not-applicable")
        self.assertResult(found["r2.llms-txt"], "fail")

    def test_selected_route_uses_the_official_rule(self):
        found, _, _ = run(config={"routes": ["ucp", "a2a"]})
        self.assertResult(found["r2.ucp-profile"], "fail", "not-published")
        self.assertResult(found["r2.a2a-agent-card"], "unknown", "optional-document-absent")
        redirect = reply(301, headers={"location": "https://www.shop.example/.well-known/ucp"})
        found, _, _ = run({"/.well-known/ucp": redirect}, config={"routes": ["ucp"]})
        self.assertResult(found["r2.ucp-profile"], "fail")

    def test_acp_uses_only_the_agreed_base_url(self):
        found, _, _ = run(profile="checkout-acp")
        self.assertEqual(found["r4.acp-checkout"]["blocked_by"], ["acp.api_base_url in the assessment configuration"])
        self.assertFalse([c for p in PROFILES for c in run(profile=p)[2].calls if "acp" in c["url"]])
        found, _, _ = run({"https://api.shop.example/checkout_sessions": lambda c: reply(201, ACP_SESSION) if c["method"] == "POST" else reply(405)},
                          "checkout-acp", config=ACP_CONFIG, active=["acp.checkout.create"], targets=["api.shop.example"])
        self.assertResult(found["r4.acp-checkout"], "pass")
        self.assertResult(found["r5.acp-payment-handlers"], "pass")
        self.assertResult(found["r6.acp-malformed-request"], "blocked", "active-test-not-authorized")

    def test_missing_credential_is_blocked_but_rejection_can_pass(self):
        url, both = "https://api.shop.example/checkout_sessions", ["acp.checkout.create", "acp.checkout.malformed"]
        found, _, site = run({url: reply(401, {"error": "unauthorized"})}, "checkout-acp", config=ACP_CONFIG, active=both, targets=["api.shop.example"])
        self.assertResult(found["r4.acp-checkout"], "blocked", "credential-required")
        self.assertEqual([c["body"] == "{not json" for c in site.writes()], [False, True])

        def validating(call):
            if call["body"] == "{not json":
                return reply(400, {"type": "invalid_request", "code": "invalid_json", "message": "Invalid JSON"})
            return reply(201, dict(ACP_SESSION, status="ready"))
        found, report, _ = run({url: validating}, "checkout-acp", config=ACP_CONFIG, active=both, targets=["api.shop.example"])
        self.assertResult(found["r6.acp-malformed-request"], "pass")
        self.assertResult(found["r4.acp-checkout"], "fail", "schema-violation")
        self.assertEqual([r["operation"] for r in report["execution"]["active_requests"]], both)

    def test_ucp_checkout_uses_the_declared_endpoint(self):
        checkout = {"ucp": {}, "id": "c", "line_items": [], "status": "incomplete", "currency": "USD", "totals": [], "links": []}
        config = {"ucp": {"test_item_id": "t", "platform_profile_url": "https://agent.example/ucp"}}
        found, _, site = run({"/.well-known/ucp": reply(body=UCP), "https://api.shop.example/ucp/checkout-sessions": reply(201, checkout)},
                             "checkout-ucp", config=config, active=["ucp.checkout.create"], targets=["api.shop.example"])
        self.assertResult(found["r4.ucp-checkout"], "pass")
        self.assertEqual(site.writes()[0]["headers"]["UCP-Agent"], 'profile="https://agent.example/ucp"')

    def test_expected_unauthorized_mcp_is_a_prerequisite(self):
        found, _, _ = run({"/mcp": reply(401)}, "mcp-interface", config={"mcp": {"endpoint": SITE + "/mcp", "expected_tools": ["a"]}})
        self.assertResult(found["r4.mcp-tools"], "blocked", "authorization-required")
        self.assertEqual(found["r4.mcp-expected-tools"]["blocked_by"], ["r4.mcp-tools"])


class AccessTests(unittest.TestCase):
    ROUTES = {"/sitemap.xml": reply(body="<urlset></urlset>"), "/products/a": page(PRODUCT), "/.well-known/ucp": reply(body=UCP)}

    def test_refusal_blocks_only_the_public_page_route(self):
        def guarded(call):
            return HOME if call["ua"].startswith("Mozilla") else reply(403, "denied")
        found, report, _ = run(dict(self.ROUTES, **{"/": guarded}), config=PRODUCT_CONFIG)
        self.assertEqual(found["r1.named-ua-fetch"]["observation"], "fail")
        self.assertIsNone(found["r1.named-ua-fetch"]["next_action"]["skill"])
        for check in ("r2.sitemap", "r3.product-markup", "r3.offer-fields"):
            self.assertEqual((found[check]["observation"], found[check]["blocked_by"]), ("blocked", ["r1.named-ua-fetch"]))
            self.assertTrue([e for e in found[check]["evidence"] if e["kind"] == "observation"], "browser evidence is retained")
        for check in ("r2.ucp-profile", "r5.ucp-payment-handlers", "r6.hsts"):
            self.assertEqual(found[check]["observation"], "pass", check)
        self.assertEqual(found["r2.llms-txt"]["observation"], "fail", "a demonstrated failure is never hidden by a blocker")
        supplied = [record(c["id"], target="Destination A") for c in PROFILES["syndication"]["checks"]]
        feed = readiness_audit.assess("Destination A", "syndication", supplied=supplied)
        self.assertEqual(feed["summary"]["counts"]["pass"], 8, "feed access does not depend on page fetching")

    def test_partial_refusal_does_not_block_the_route(self):
        found, _, _ = run(dict(self.ROUTES, **{"/": lambda c: reply(403) if "Perplexity" in c["ua"] else HOME}), config=PRODUCT_CONFIG)
        self.assertEqual(found["r1.named-ua-fetch"]["observation"], "fail")
        self.assertEqual(found["r3.product-markup"]["observation"], "pass")

    def test_thin_or_challenge_like_pages_are_heuristics(self):
        for odd in (reply(body="short", ctype="text/html"), reply(503, "Just a moment"), reply(429)):
            found, _, _ = run({"/": lambda c: HOME if c["ua"].startswith("Mozilla") else odd})
            self.assertEqual((found["r1.named-ua-fetch"]["observation"], found["r1.named-ua-fetch"]["reason_code"]), ("unknown", "heuristic-signal"))

    def test_robots_groups(self):
        blocked = reply(body="User-agent: *\nAllow: /\n\nUser-agent: Claude-User\nUser-agent: OAI-SearchBot\nDisallow: /")
        found, _, _ = run({"/robots.txt": blocked})
        self.assertEqual(found["r1.robots-rules"]["observation"], "fail")
        self.assertIn("Claude-User, OAI-SearchBot", found["r1.robots-rules"]["reason"])
        for harmless in (reply(404), reply(body="User-agent: GPTBot\r\nDisallow: /\r\n"), reply(body="User-agent: *\nDisallow: /cart")):
            found, _, _ = run({"/robots.txt": harmless})
            self.assertEqual(found["r1.robots-rules"]["observation"], "pass")
        found, _, _ = run({"/robots.txt": reply(503)})
        self.assertEqual(found["r1.robots-rules"]["observation"], "unknown")


class CatalogTests(unittest.TestCase):
    def catalog(self, *pages, **kwargs):
        urls = ["{}/products/{}".format(SITE, i) for i in range(len(pages))]
        found, _, _ = run({"/products/{}".format(i): p for i, p in enumerate(pages)}, "public-catalog", config={"product_urls": urls}, **kwargs)
        return {k[3:]: v for k, v in found.items() if k.startswith("r3.")}

    def test_no_sample_says_nothing_about_the_assortment(self):
        found, _, _ = run()
        self.assertEqual(found["r3.product-markup"]["observation"], "blocked")
        self.assertIn("does not show what the site sells", found["r3.product-markup"]["reason"])

    def test_pattern_sample_without_markup_is_uncertain(self):
        sitemap = reply(body="<urlset><loc>{0}/products/all?a=1&amp;b=2</loc><loc>https://evil.example/products/x</loc></urlset>".format(SITE))
        found, _, site = run({"/sitemap.xml": sitemap, "/products/all?a=1&b=2": page()})
        self.assertEqual((found["r3.product-markup"]["observation"], found["r3.product-markup"]["reason_code"]), ("unknown", "sample-uncertain"))
        self.assertFalse([c for c in site.calls if "evil" in c["url"]])
        self.assertEqual(self.catalog(page())["product-markup"]["observation"], "fail")

    def test_zero_price_variants_and_prefixed_types(self):
        group = {"@type": "https://schema.org/ProductGroup", "productGroupID": "G", "hasVariant": [
            {"@type": "Product", "sku": "S", "offers": {"price": 0, "priceCurrency": "USD", "availability": "InStock"}},
            {"@type": "Product", "sku": "M", "offers": [{"priceSpecification": {"price": 5, "priceCurrency": "USD"}, "availability": "OutOfStock"}]}]}
        found = self.catalog(page(group))
        self.assertEqual([found[k]["observation"] for k in ("product-markup", "identifiers", "offer-fields", "offer-consistency")],
                         ["pass", "pass", "pass", "not-applicable"])
        self.assertIn("Sample: 1 page(s) from explicit product_urls.", found["identifiers"]["limits"])

    def test_missing_identifiers_association_and_fields(self):
        anonymous = {"@type": "Product", "offers": {"price": "5"}}
        orphan = dict(PRODUCT, inProductGroupWithID="other")
        found = self.catalog(page({"@type": "ProductGroup", "productGroupID": "G", "hasVariant": []}, anonymous, orphan))
        self.assertEqual(found["identifiers"]["observation"], "fail")
        self.assertIn("matches no group", found["identifiers"]["reason"])
        self.assertIn("lacks currency, availability", found["offer-fields"]["reason"])

    def test_conflicting_repeated_offer(self):
        other = dict(PRODUCT, offers=dict(PRODUCT["offers"], price="12"))
        self.assertEqual(self.catalog(page(PRODUCT, other))["offer-consistency"]["observation"], "fail")
        same = dict(PRODUCT, offers=dict(PRODUCT["offers"], price=10, availability="https://schema.org/InStock"))
        self.assertEqual(self.catalog(page(PRODUCT, same))["offer-consistency"]["observation"], "pass")

    def consistency(self, *offers):
        base = PRODUCT["offers"]
        found = self.catalog(page(dict(PRODUCT, offers=[dict(base, **o) for o in offers])))["offer-consistency"]
        return found["observation"]

    def test_prices_under_different_conditions_are_not_contradictory(self):
        low, high = {"minValue": 1, "maxValue": 9}, {"@type": "QuantitativeValue", "minValue": "10"}
        for a, b in (({"eligibleQuantity": low}, {"eligibleQuantity": high}),
                     ({"priceCurrency": "USD"}, {"priceCurrency": "EUR"}),
                     ({}, {"validForMemberTier": {"@type": "MemberProgramTier", "name": "Gold"}}),
                     ({"seller": {"name": "A"}}, {"seller": {"name": "B"}}),
                     ({"priceValidUntil": "2026-12-31"}, {"validFrom": "2027-01-01T00:00:00Z"})):
            self.assertEqual(self.consistency(dict(a, price="100"), dict(b, price="90")), "not-applicable", (a, b))
        specs = [{"price": "90", "priceCurrency": "USD"}, {"price": "100", "priceCurrency": "USD", "priceType": "https://schema.org/StrikethroughPrice"}]
        self.assertEqual(self.consistency({"price": None, "priceSpecification": specs}), "not-applicable")
        tiers = [{"price": p, "priceCurrency": "USD", "eligibleQuantity": q} for p, q in (("100", low), ("90", high))]
        self.assertEqual(self.consistency({"price": None, "priceSpecification": tiers}), "not-applicable")

    def test_prices_under_the_same_conditions_still_conflict(self):
        tier = {"minValue": 10, "unitCode": "C62"}
        for a, b in (({}, {}), ({"eligibleQuantity": tier}, {"eligibleQuantity": {"minValue": "10.0"}}), ({}, {"sku": PRODUCT["sku"]}),
                     ({"eligibleQuantity": "some"}, {"eligibleQuantity": "some"}),
                     ({"priceValidUntil": "2026-12-31"}, {"priceValidUntil": "2026-12-31T23:59:59Z"})):
            self.assertEqual(self.consistency(dict(a, price="100"), dict(b, price="90")), "fail", (a, b))
            self.assertEqual(self.consistency(dict(a, price="90"), dict(b, price="90.00")), "pass", (a, b))

    def test_conditions_that_cannot_be_compared_stay_unknown(self):
        for a, b in (({"eligibleQuantity": {"minValue": 1, "maxValue": 10}}, {"eligibleQuantity": {"minValue": 5}}),
                     ({}, {"eligibleQuantity": {"minValue": 10}}),
                     ({"eligibleQuantity": {"maxValue": 9}}, {"eligibleQuantity": "by the pallet"}),
                     ({"eligibleQuantity": {"maxValue": 9}}, {"eligibleQuantity": {"minValue": 10, "unitText": "box"}}),
                     ({"priceValidUntil": "2027-06-01"}, {"priceValidUntil": "soon"})):
            self.assertEqual(self.consistency(dict(a, price="100"), dict(b, price="90")), "unknown", (a, b))
        many = [{"price": str(i), "eligibleQuantity": {"minValue": i, "maxValue": i}} for i in range(1, 400)]
        self.assertEqual(self.consistency(*many), "unknown")

    def specified(self, *specs, **offer):
        return self.consistency(dict({"price": None, "priceSpecification": [dict({"priceCurrency": "USD"}, **x) for x in specs]}, **offer))

    def test_charges_tax_and_components_are_not_second_prices(self):
        for a, b in (({"price": "119", "valueAddedTaxIncluded": True}, {"price": "100", "valueAddedTaxIncluded": False}),
                     ({"price": "100"}, {"@type": "DeliveryChargeSpecification", "price": "5"}),
                     ({"price": "30", "priceComponentType": "Subscription"}, {"price": "99", "priceComponentType": "ActivationFee"})):
            self.assertEqual(self.specified(a, b), "not-applicable", (a, b))
        tiers = [{"price": p, "priceSpecification": {"price": p, "eligibleQuantity": q}} for p, q in (("10", {"maxValue": 9}), ("8", {"minValue": 10}))]
        self.assertEqual(self.consistency(*tiers), "not-applicable")
        self.assertEqual(self.specified({"price": "8", "eligibleQuantity": {"minValue": 10}}, price="10"), "not-applicable")
        self.assertEqual(self.specified({"price": "12"}, price="10"), "fail")
        morning = {"price": "8", "validFrom": "2026-12-10T00:00:00Z", "validThrough": "2026-12-10T11:59:59Z"}
        self.assertEqual(self.consistency(morning, {"price": "9", "validFrom": "2026-12-10T13:00:00+01:00"}), "not-applicable")
        ends = {"price": "8", "validThrough": "2026-12-10T12:00:00.100Z"}
        self.assertEqual(self.consistency(ends, {"price": "9", "validFrom": "2026-12-10T12:00:00.2Z"}), "not-applicable")
        self.assertEqual(self.consistency(ends, {"price": "9", "validFrom": "2026-12-10T12:00:00.05Z"}), "unknown")
        self.assertEqual(self.consistency(ends, {"price": "9", "validThrough": "2026-12-10T12:00:00.1Z"}), "fail")

    def test_spelling_and_gaps_are_not_conflicts(self):
        for a, b, expected in (({"availability": None}, {}, "pass"), ({"price": None}, {}, "not-applicable"), ({"availability": ["https://schema.org/InStock"]}, {}, "pass"),
                               ({"availability": "In stock"}, {"availability": "schema:InStock"}, "pass"), ({"price": "1,299.00"}, {"price": 1299}, "pass"),
                               ({"priceCurrency": "usd"}, {"price": "12"}, "fail"), ({"priceCurrency": None}, {"price": "12"}, "unknown"),
                               ({"seller": "ACME"}, {"price": "12", "seller": {"@type": "Organization", "name": "Acme"}}, "fail"),
                               ({"eligibleRegion": "US"}, {"price": "12", "eligibleRegion": {"@type": "Country", "name": "US"}}, "fail"),
                               ({"itemCondition": "NewCondition"}, {"price": "12"}, "unknown"), ({"seller": "Acme"}, {"price": "12"}, "unknown")):
            self.assertEqual(self.consistency(a, b), expected, (a, b))

    def test_one_item_under_several_identifiers(self):
        offer, dearer = PRODUCT["offers"], dict(PRODUCT["offers"], price="12")

        def pair(a, b):
            return self.catalog(page(dict({"@type": "Product"}, **a)), page(dict({"@type": "Product"}, **b)))["offer-consistency"]["observation"]
        code = "4006381333931"
        self.assertEqual(pair({"gtin13": code, "offers": offer}, {"gtin": "0" + code, "offers": dearer}), "fail")
        self.assertEqual(pair({"sku": "A", "gtin13": code, "offers": offer}, {"gtin13": code, "offers": dearer}), "fail")
        self.assertEqual(pair({"sku": "A", "offers": dict(offer, sku="B")}, {"sku": "B", "offers": dearer}), "fail")
        self.assertEqual(pair({"sku": "A", "offers": dict(offer, sku="B")}, {"sku": "A", "offers": dearer}), "not-applicable")
        self.assertEqual(pair({"mpn": "M", "brand": "X", "offers": offer}, {"mpn": "M", "brand": "Y", "offers": dearer}), "not-applicable")
        self.assertEqual(pair({"mpn": "M", "brand": "X", "offers": offer}, {"mpn": "M", "brand": "X", "offers": dearer}), "unknown")
        both = {"@type": "AggregateOffer", "lowPrice": 10, "priceCurrency": "USD", "availability": "InStock", "offers": [{"price": 10}, {"price": 12}]}
        self.assertEqual(pair({"sku": "A", "offers": both}, {"sku": "Z", "offers": offer}), "fail")

    def test_hostile_markup_is_bounded_and_hides_nothing(self):
        deep = "x"
        for _ in range(200):
            deep = {"a": deep}
        started = time.time()
        self.assertEqual(self.consistency({"seller": deep}, {"seller": deep, "price": "12"}), "unknown")
        many = {"price": None, "category": ["c{}".format(i) for i in range(4000)], "priceSpecification": [{"price": 1}] * 4000}
        self.assertEqual(self.consistency(many), "unknown")
        self.assertLess(time.time() - started, 20)
        for odd in ("1e1000000", "NaN", "sNaN", True, {}, [[]], "9" * 5000):
            conflict = dict(PRODUCT, offers=[PRODUCT["offers"], dict(PRODUCT["offers"], price="12")])
            found = self.catalog(page(conflict, dict(PRODUCT, sku="Z", offers=dict(PRODUCT["offers"], price=odd))))
            self.assertEqual(found["offer-consistency"]["observation"], "fail", repr(odd)[:40])

    def test_invalid_markup_and_unreadable_pages(self):
        self.assertEqual(self.catalog(page(PRODUCT, "{broken"))["product-markup"]["reason_code"], "malformed-markup")
        partial = self.catalog(page(PRODUCT), reply(429))
        self.assertEqual((partial["product-markup"]["observation"], partial["offer-fields"]["observation"]), ("unknown", "unknown"))
        self.assertEqual(self.catalog(reply(403))["offer-fields"]["observation"], "blocked")
        captcha = page(PRODUCT)
        captcha["body"] += "<script src=captcha.js></script>"
        self.assertEqual(self.catalog(captcha)["product-markup"]["observation"], "pass")


class InterfaceAndTrustTests(unittest.TestCase):
    TOOL = {"name": "search", "inputSchema": {"type": "object"}}
    CONFIG = {"mcp": {"endpoint": SITE + "/mcp", "expected_tools": ["search"]}}

    def mcp(self, answer):
        found, _, site = run({"/mcp": answer}, "mcp-interface", config=self.CONFIG)
        return found, site

    def test_tool_list_as_json_or_event_stream(self):
        message = {"jsonrpc": "2.0", "id": 1, "result": {"tools": [self.TOOL]}}
        stream = "event: message\ndata: {}\n\n".format(json.dumps(message))
        for answer in (reply(body=message), reply(body=stream, ctype="text/event-stream")):
            found, site = self.mcp(answer)
            self.assertEqual([f["observation"] for f in found.values()], ["pass", "pass"])
            self.assertIn("None was called", found["r4.mcp-tools"]["reason"])
            self.assertEqual(site.calls[-1]["headers"]["MCP-Protocol-Version"], "2026-07-28")
            self.assertEqual([e["kind"] for e in found["r4.mcp-tools"]["evidence"]][-1], "declaration")

    def test_generic_errors_and_streams_are_not_tools(self):
        error = reply(400, {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "Server not initialized"}})
        self.assertEqual(self.mcp(error)[0]["r4.mcp-tools"]["reason_code"], "protocol-prerequisite")
        ping = reply(body="event: ping\ndata: {}\n\n", ctype="text/event-stream")
        self.assertEqual(self.mcp(ping)[0]["r4.mcp-tools"]["observation"], "fail")
        bad = reply(body={"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": "x"}]}})
        self.assertEqual(self.mcp(bad)[0]["r4.mcp-tools"]["reason_code"], "invalid-tool-list")
        for guessed in (error, ping):  # the same answers at a conventional path prove nothing
            self.assertEqual(run({"/mcp": guessed})[0]["r4.mcp-tools"]["observation"], "not-applicable")

    def test_expected_tool_is_searched_across_pages(self):
        def paged(call):
            second = "cursor" in json.loads(call["body"])["params"]
            return reply(body={"jsonrpc": "2.0", "id": 1, "result": {"tools": [self.TOOL if second else dict(self.TOOL, name="other")],
                                                                     **({} if second else {"nextCursor": "2"})}})
        self.assertEqual(self.mcp(paged)[0]["r4.mcp-expected-tools"]["observation"], "pass")
        only = reply(body={"jsonrpc": "2.0", "id": 1, "result": {"tools": []}})
        self.assertEqual(self.mcp(only)[0]["r4.mcp-expected-tools"]["observation"], "fail")

    def test_payment_declarations_are_structural(self):
        mention = {"ucp": {"version": "2026-08-25", "services": {}, "payment_handlers": {}, "note": "payment ap2 mandate signing_keys"}}
        found, _, _ = run({"/.well-known/ucp": reply(body=mention)})
        self.assertEqual(found["r5.ucp-payment-handlers"]["observation"], "unknown")
        self.assertEqual(found["r5.ap2-capability"]["observation"], "not-applicable")
        self.assertEqual(found["r6.ucp-signing-keys"]["observation"], "unknown")
        declared = {"ucp": dict(UCP["ucp"], capabilities={"dev.ucp.common.payment.ap2_mandate": [{}]})}
        found, _, _ = run({"/.well-known/ucp": reply(body=declared)})
        self.assertEqual(found["r5.ap2-capability"]["observation"], "pass")
        self.assertTrue(any("does not show that mandates are verified" in x for x in found["r5.ap2-capability"]["limits"]))

    def test_keys_are_read_from_the_profile_top_level(self):
        public = {"kid": "k1", "kty": "OKP", "crv": "Ed25519", "x": "abc"}
        for keys, observation in (([public], "pass"), ([dict(public, d="s" * 43)], "fail"), ([{"kty": "EC"}], "fail"), ({}, "fail"), ([], "unknown")):
            found, report, _ = run({"/.well-known/ucp": reply(body=dict(UCP, keys=keys))})
            self.assertEqual(found["r6.ucp-signing-keys"]["observation"], observation, keys)
            self.assertNotIn("s" * 43, json.dumps(report))

    def test_authorization_server_is_resolved_not_assumed(self):
        issuer = "https://login.example/tenant"
        resource = {"/.well-known/oauth-protected-resource": reply(body={"resource": SITE, "authorization_servers": [issuer]})}
        meta = "https://login.example/.well-known/oauth-authorization-server/tenant"
        good = reply(body={"issuer": issuer, "token_endpoint": issuer + "/token"})
        self.assertEqual(run(dict(resource, **{meta: good}))[0]["r6.identity-metadata"]["observation"], "pass")
        wrong = reply(body={"issuer": issuer + "/", "token_endpoint": issuer + "/token"})
        self.assertEqual(run(dict(resource, **{meta: wrong}))[0]["r6.identity-metadata"]["reason_code"], "issuer-mismatch")
        on_origin = reply(body={"issuer": SITE, "token_endpoint": SITE + "/token"})
        unrelated = {"/.well-known/oauth-authorization-server": on_origin}
        self.assertEqual(run(unrelated)[0]["r6.identity-metadata"]["observation"], "not-applicable")
        self.assertEqual(run({meta: good}, config={"identity": {"issuer": issuer}})[0]["r6.identity-metadata"]["observation"], "pass")
        self.assertEqual(probe_trust.metadata_url("https://a.example"), "https://a.example/.well-known/oauth-authorization-server")

    def test_pap_document(self):
        doc = {"protocol_version": "1.0", "organization": {"name": "Shop", "domain": "shop.example"}, "web": {}}
        self.assertEqual(run({"/.well-known/poppy.json": reply(body=doc)})[0]["r2.pap-document"]["observation"], "pass")
        copied = dict(doc, organization={"name": "Shop", "domain": "other.example"})
        self.assertEqual(run({"/.well-known/poppy.json": reply(body=copied)})[0]["r2.pap-document"]["observation"], "fail")


class EvidenceAndSummaryTests(unittest.TestCase):
    def syndication(self, *records, **kwargs):
        report = readiness_audit.assess("Destination A", "syndication", supplied=[dict(r, target="Destination A") for r in records], **kwargs)
        return {f["check_id"]: f for f in report["findings"]}, report

    def test_all_unknown_and_zero_denominators(self):
        _, report = self.syndication()
        summary = report["summary"]
        self.assertEqual(summary["completion_coverage"], {"numerator": 0, "denominator": 8, "value": 0.0})
        self.assertEqual(summary["check_pass_rate"], {"numerator": 0, "denominator": 0, "value": None})
        self.assertEqual(len(summary["required_unresolved"]), 8)
        self.assertIn("Check pass rate: not assessed", render_markdown(report))

    def test_all_inapplicable_is_not_assessed(self):
        _, report, _ = run(groups=["r4"])
        self.assertEqual(report["summary"]["counts"]["not-applicable"], 1)
        self.assertIsNone(report["summary"]["completion_coverage"]["value"])
        self.assertIn("not assessed", headline(report))

    def test_documented_example_headline(self):
        ids = [c["id"] for c in PROFILES["syndication"]["checks"]]
        results = ["pass"] * 4 + ["fail"] + ["unknown"] + ["blocked"] * 2
        _, report = self.syndication(*[record(i, observation=o, environment="staging", market="US") for i, o in zip(ids, results)],
                                     config={"environment": "staging", "market": "US"})
        self.assertEqual(headline(report), "Catalog syndication to one destination, staging, market US: 4 passed, 1 failed, "
                                           "1 unknown, 2 blocked; 5 of 8 applicable checks completed.")
        self.assertIn("Required checks that failed", render_markdown(report))

    def test_declaration_never_becomes_an_observation(self):
        found, _ = self.syndication(record("syndication.exclusions", kind="declaration", observation=None, reason=None, method="document-inspection"))
        self.assertEqual(found["syndication.exclusions"]["observation"], "unknown")
        self.assertEqual(found["syndication.exclusions"]["evidence"][0]["kind"], "declaration")

    def test_synthetic_result_does_not_describe_a_deployment(self):
        fixture = record("syndication.exclusions", method="synthetic-fixture")
        self.assertEqual(self.syndication(fixture)[0]["syndication.exclusions"]["observation"], "unknown")
        synthetic = self.syndication(dict(fixture, environment="synthetic"), config={"environment": "synthetic"})[0]
        self.assertEqual(synthetic["syndication.exclusions"]["observation"], "pass")

    def test_conflicting_observations_stay_visible(self):
        found, _ = self.syndication(record("syndication.exclusions"), record("syndication.exclusions", observation="fail", reason="Visible."))
        self.assertEqual((found["syndication.exclusions"]["observation"], found["syndication.exclusions"]["reason_code"]), ("unknown", "conflicting-observations"))
        self.assertEqual(len(found["syndication.exclusions"]["evidence"]), 2)

    def test_records_for_another_scope_are_not_used(self):
        for change in ({"target": "Destination B"}, {"market": "DE"}, {"environment": "staging"}):
            report = readiness_audit.assess("Destination A", "syndication", supplied=[dict(record("syndication.exclusions", target="Destination A"), **change)])
            self.assertEqual(report["summary"]["counts"]["pass"], 0)
            self.assertIn("was not used", report["notes"][0])

    def test_exclusions_cannot_hide_required_or_failed_checks(self):
        found, report, _ = run(config={"not_applicable": {"r1.robots-rules": "Skip it", "r2.sitemap": "Not wanted", "r6.hsts": "Managed elsewhere"}})
        self.assertEqual(found["r1.robots-rules"]["observation"], "pass")
        self.assertEqual(found["r2.sitemap"]["observation"], "fail")
        self.assertEqual(found["r6.hsts"]["observation"], "not-applicable")
        self.assertEqual(len(report["notes"]), 2)

    def test_review_is_separate_from_the_result(self):
        self.assertEqual({f["review"]["status"] for f in run()[0].values()}, {"not-reviewed"})
        review = {"status": "accepted", "reviewer": "Catalog lead", "reviewed_at": NOW}
        self.assertEqual(self.syndication(record("syndication.exclusions", review=review))[0]["syndication.exclusions"]["review"], review)

    def test_invalid_inputs_are_refused(self):
        with self.assertRaises(InputError):
            validate_supplied({"schema": "x", "schema_version": "1.0", "records": [record("syndication.exclusions", observation=None)]})
        with self.assertRaises(InputError):
            validate_supplied({"schema": "x", "schema_version": "1.0", "records": [record("no.such-check")]})
        for config in ({"api_key": "x"}, {"acp": {"token": "x"}}, {"not_applicable": {"nope": "x"}}, {"product_urls": [SITE] * 11}):
            with self.assertRaises(InputError):
                run(config=config)
        with self.assertRaises(InputError):
            readiness_audit.assess(SITE, "no-such-profile")

    def test_sensitive_values_are_redacted(self):
        text = redact({"a": "Authorization: Bearer abcdefghijklmnop", "b": ['{"access_token": "abc12345"}', "eyJhbGciOi.eyJzdWIiOi.sig"],
                       "c": "https://user:pass@host/ buyer@example.com 4242 4242 4242 4242", "gtin": "00012345600012", "n": 5})
        flat = json.dumps(text)
        for secret in ("abcdefghijklmnop", "abc12345", "eyJ", "pass@", "buyer@", "4242"):
            self.assertNotIn(secret, flat)
        self.assertEqual((text["gtin"], text["n"]), ("00012345600012", 5))


class StorageTests(unittest.TestCase):
    LEGACY = {"host": "shop.example", "scope": ["r1"], "scoreboard": {}, "modules": [{"id": "r2", "checks": [
        {"name": "ACP discovery doc (acp.json / agentic-commerce) with api_base_url", "pass": False, "weight": 2, "evidence": "HTTP 404"},
        {"name": "llms.txt", "pass": True, "weight": 1, "evidence": "HTTP 200"},
        {"name": "ACP delegate_payment surface answers", "pass": False, "weight": 0, "evidence": "skipped"}]}]}

    def test_history_is_kept_and_compared_like_for_like(self):
        with tempfile.TemporaryDirectory() as out:
            write_report(run()[1], out)
            with open(os.path.join(out, "readiness.json"), encoding="utf-8") as f:
                first = f.read()
            archived = write_report(run({"/llms.txt": reply(body="Shop guide " * 10)})[1], out)
            with open(os.path.join(out, "readiness.json"), encoding="utf-8") as f:
                second = json.load(f)
            with open(archived[0], encoding="utf-8") as f:
                self.assertEqual(f.read(), first)
            self.assertEqual(second["previous"]["changes"], [{"check_id": "r2.llms-txt", "from": "fail", "to": "pass"}])
            self.assertEqual(report_errors(second), [])
            write_report(run(profile="public-catalog")[1], out)
            with open(os.path.join(out, "readiness.json"), encoding="utf-8") as f:
                third = json.load(f)
            self.assertEqual((third["previous"]["comparable"], third["previous"]["changes"]), (False, None))
            self.assertEqual(len(os.listdir(os.path.join(out, "history"))), 4)

    def test_old_format_files_survive(self):
        with tempfile.TemporaryDirectory() as out:
            score, markdown = os.path.join(out, "score.json"), os.path.join(out, "READINESS.md")
            with open(score, "w", encoding="utf-8") as f:
                json.dump(self.LEGACY, f)
            with open(markdown, "w", encoding="utf-8") as f:
                f.write("# Old report")
            archived = write_report(run()[1], out)
            with open(score, encoding="utf-8") as f:
                self.assertEqual(json.load(f), self.LEGACY)
            with open(archived[0], encoding="utf-8") as f:
                self.assertEqual(f.read(), "# Old report")
            with open(markdown, encoding="utf-8") as f:
                self.assertTrue(f.read().startswith(MARKER))

    def test_legacy_values_are_labelled_not_reinterpreted(self):
        result = read_legacy(self.LEGACY)
        self.assertEqual(result["raw"], self.LEGACY)
        self.assertNotIn("observation", json.dumps(result["values"]))
        self.assertIn("not a demonstrated failure", result["values"][0]["interpretation"])
        self.assertEqual([v["v2_checks_to_run"] for v in result["values"]], [["r4.acp-checkout"], ["r2.llms-txt"], []])
        self.assertEqual(read_report.planning_input(self.LEGACY)["source_model"], result["source_model"])
        with self.assertRaises(ValueError):
            read_report.planning_input({"schema": "something-else"})

    def test_planning_input_separates_action_types(self):
        plan = read_report.planning_input(run()[1])
        self.assertEqual(list(plan["actions"]), ["deployment-fix", "prerequisite", "test-tool-fix", "verification"])
        self.assertIn("r3.product-markup", [a["check_id"] for a in plan["actions"]["prerequisite"]])
        self.assertNotIn("score", json.dumps(plan))


class ReviewRegressionTests(unittest.TestCase):
    """Defects an independent review demonstrated before release."""

    def test_no_combination_of_inputs_erases_a_failure(self):
        plain = reply(body=HOME["body"], ctype="text/html")
        exclusion = {"not_applicable": {"r6.hsts": "Handled elsewhere"}}
        for extra in ([], [record("r6.hsts")], [record("r6.hsts", observation="not-applicable")]):
            found, report, _ = run(home=plain, config=exclusion, supplied=extra)
            self.assertIn(found["r6.hsts"]["observation"], ("fail", "unknown"))
            self.assertTrue(any("failure was observed" in n for n in report["notes"]))

    def test_supplied_not_applicable_follows_the_exclusion_rules(self):
        records = [record(c, observation="not-applicable", reason="Skip") for c in ("r4.acp-checkout", "r6.https-redirect")]
        found, report, _ = run(profile="checkout-acp", supplied=records)
        self.assertEqual(found["r4.acp-checkout"]["observation"], "blocked")
        self.assertIn("r4.acp-checkout", report["summary"]["required_unresolved"])
        self.assertEqual(found["r6.https-redirect"]["observation"], "not-applicable")

    def test_supplied_agent_pass_is_not_gated_by_the_user_agent_probe(self):
        refused = {"/": lambda c: HOME if c["ua"].startswith("Mozilla") else reply(403), "/products/a": reply(403)}
        found, _, _ = run(refused, config=PRODUCT_CONFIG, supplied=[record("r3.product-markup", method="recorded-agent-run")])
        self.assertEqual(found["r3.product-markup"]["observation"], "pass")

    def test_embedded_ipv4_and_site_local_addresses(self):
        for address in ("64:ff9b::a9fe:a9fe", "64:ff9b:1::1", "fec0::1", "::7f00:1", "2002:7f00:1::"):
            self.assertTrue(address_reason(address), address)
        self.assertIsNone(address_reason("64:ff9b::101:101"))

    def test_peer_is_checked_even_with_proxy_exceptions_set(self):
        hits = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        policy = RequestPolicy(block_private=True)
        with patch.dict(os.environ, {"NO_PROXY": "example.org"}), patch.object(policy, "check_url"), self.assertRaises(AddressRefused):
            fetch("http://127.0.0.1:{}/secret".format(server.server_port), policy=policy)
        server.shutdown()
        server.server_close()
        self.assertEqual(hits, [])

    def test_slow_responses_end_and_an_answered_stream_returns(self):
        answer = b'data: {"jsonrpc":"2.0","id":1,"result":{"tools":[]}}\r\n\r\n'

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                stream = self.path == "/stream"
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
                self.end_headers()
                try:
                    for _ in range(40):
                        self.wfile.write(answer if stream else b" ")
                        self.wfile.flush()
                        time.sleep(0.2)
                except OSError:
                    pass

            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:{}".format(server.server_port)
        started = time.time()
        self.assertIn('"result"', fetch(base + "/stream", timeout=1)["body"])
        self.assertLess(time.time() - started, 1)
        slow = fetch(base + "/drip", timeout=1)
        self.assertLess(time.time() - started, 5)
        self.assertEqual((slow["status"], slow["timed_out"]), (0, True))
        server.shutdown()
        server.server_close()

    def test_hostile_text_is_stored_and_shown_as_text(self):
        name = "a\ud800![x](https://evil.example/p.png)"
        tools = reply(body=json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": name, "inputSchema": {}}]}}), ctype="application/json")
        report = run({"/mcp": tools})[1]
        with tempfile.TemporaryDirectory() as out:
            write_report(report, out)
            self.assertEqual(sorted(os.listdir(out)), ["READINESS.md", "readiness.json"])
            with open(os.path.join(out, "readiness.json"), encoding="utf-8") as f:
                self.assertEqual(report_errors(json.load(f)), [])
            with open(os.path.join(out, "READINESS.md"), encoding="utf-8") as f:
                self.assertNotIn("![x](", f.read())

    def test_odd_site_values_are_site_findings(self):
        active = dict(profile="checkout-acp", config=ACP_CONFIG, active=["acp.checkout.create"], targets=["api.shop.example"])
        url = "https://api.shop.example/checkout_sessions"
        for bad in ({"status": {"a": 1}}, {"id": None}, {"currency": 5}, {"links": "x"}):
            found, report, _ = run({url: reply(201, dict(ACP_SESSION, **bad))}, **active)
            self.assertEqual((found["r4.acp-checkout"]["observation"], report["tool_errors"]), ("fail", []), bad)
        leaked = [{"kid": "a", "kty": []}, {"kid": "b", "kty": "OKP", "crv": "Ed25519", "x": "x", "d": "s" * 43}]
        found, report, _ = run({"/.well-known/ucp": reply(body=dict(UCP, keys=leaked))})
        self.assertIn("exposes private key", found["r6.ucp-signing-keys"]["reason"])
        self.assertEqual(probe_trust.key_problems([{"kid": "a", "kty": "EC", "crv": "P-256", "x": "x", "y": "y", "alg": "ES384"}]),
                         ["keys[0] pairs P-256 with the wrong alg"])
        huge = dict(PRODUCT, offers=dict(PRODUCT["offers"], price=10 ** 400))
        routes = {"/products/a": page(PRODUCT, huge), "/.well-known/oauth-protected-resource": reply(body={"authorization_servers": ["https://[bad"]}),
                  "/.well-known/ucp": reply(body={"ucp": dict(UCP["ucp"], services={"s": [{"transport": "mcp", "endpoint": "https://[bad"}]})}),
                  "/sitemap.xml": reply(body="<urlset><loc>https://[bad/products/x</loc></urlset>")}
        for config in (PRODUCT_CONFIG, {}):
            found, report, _ = run(routes, config=config)
            self.assertEqual(report["tool_errors"], [])
            self.assertEqual(found["r6.identity-metadata"]["reason_code"], "invalid-issuer")
        for broken in ({"services": {"s": "x"}}, {"capabilities": []}):
            found, _, _ = run({"/.well-known/ucp": reply(body={"ucp": dict(UCP["ucp"], **broken)})})
            self.assertEqual(found["r2.ucp-profile"]["observation"], "fail", broken)
        numeric = {"protocol_version": 1.0, "organization": {"name": "S", "domain": "shop.example"}, "web": {}}
        self.assertEqual(run({"/.well-known/poppy.json": reply(body=numeric)})[0]["r2.pap-document"]["observation"], "fail")

    def test_checkout_rejections_and_server_errors(self):
        url = "https://api.shop.example/checkout_sessions"
        active = dict(profile="checkout-acp", config=ACP_CONFIG, active=["acp.checkout.create"], targets=["api.shop.example"])
        error = {"type": "invalid_request", "code": "item_not_found", "message": "No such item"}
        for answer, expected in ((reply(503), "unknown"), (reply(404, error), "blocked"), (reply(404), "fail")):
            found, _, site = run({url: answer}, **active)
            self.assertEqual(found["r4.acp-checkout"]["observation"], expected)
        self.assertEqual(json.loads(site.writes()[0]["body"])["line_items"], [{"id": "test-item"}])
        found, _, _ = run({url: reply(201, dict(ACP_SESSION, capabilities={}))}, **active)
        self.assertEqual((found["r4.acp-checkout"]["observation"], found["r5.acp-payment-handlers"]["observation"]), ("pass", "unknown"))
        refusal = {"ucp": {"version": "2026-08-25", "status": "error"}, "messages": [{"type": "error", "code": "unavailable"}]}
        found, _, _ = run({"/.well-known/ucp": reply(body=UCP), "https://api.shop.example/ucp/checkout-sessions": reply(200, refusal)}, "checkout-ucp",
                          config={"ucp": {"test_item_id": "t", "platform_profile_url": "https://agent.example/p"}},
                          active=["ucp.checkout.create"], targets=["api.shop.example"])
        self.assertEqual(found["r4.ucp-checkout"]["observation"], "blocked")

    def test_catalog_structure_and_cross_page_prices(self):
        config = {"product_urls": [SITE + "/products/a", SITE + "/products/b"]}
        wrapped = page({"@type": "ItemPage", "mainEntity": PRODUCT})
        other = page(dict(PRODUCT, offers=dict(PRODUCT["offers"], price="12")))
        found, _, _ = run({"/products/a": wrapped, "/products/b": other}, config=config)
        self.assertEqual(found["r3.product-markup"]["observation"], "pass")
        self.assertEqual(found["r3.offer-consistency"]["observation"], "fail")
        cut = dict(page({"@type": "Organization"}), truncated=True)
        self.assertEqual(run({"/products/a": cut}, config=PRODUCT_CONFIG)[0]["r3.product-markup"]["observation"], "unknown")

    def test_captcha_script_does_not_hide_refused_agents(self):
        shop = reply(body="<script src='recaptcha.js'></script>" + HOME["body"], ctype="text/html")
        found, _, _ = run({"/": lambda c: shop if c["ua"].startswith("Mozilla") else reply(403)})
        self.assertEqual((found["r1.baseline-fetch"]["observation"], found["r1.named-ua-fetch"]["observation"]), ("pass", "fail"))
        interstitial = reply(body="<title>Just a moment...</title><script>" + "x" * 50000 + "</script>", ctype="text/html")
        self.assertEqual(run(home=interstitial)[0]["r1.baseline-fetch"]["observation"], "unknown")

    def test_robots_groups_merge(self):
        for text in ("User-agent: Claude-User\n\nDisallow: /", "User-agent: Claude-User\nAllow: /x\n\nUser-agent: claude-user\nDisallow: /",
                     "User-agent: *\nDisallow: /*"):
            self.assertTrue(root_disallowed(text, "Claude-User"), text)
        for text in ("User-agent: *\nDisallow: /\nUser-agent: Claude-User\nDisallow:", "User-agent: *\nDisallow: /\nAllow: /", "User-agent: *\nDisallow: /a"):
            self.assertFalse(root_disallowed(text, "Claude-User"), text)

    def test_repeated_headers_and_non_ascii_paths(self):
        paths = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                self.send_response(402)
                self.send_header("WWW-Authenticate", 'Payment id="1"')
                self.send_header("WWW-Authenticate", 'Bearer realm="r"')
                self.end_headers()

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        answer = fetch("http://127.0.0.1:{}/caf\u00e9%20x?q=\u00e9".format(server.server_port))
        server.shutdown()
        server.server_close()
        self.assertEqual(answer["headers"]["www-authenticate"], 'Payment id="1", Bearer realm="r"')
        self.assertEqual(paths, ["/caf%C3%A9%20x?q=%C3%A9"])

    def test_secrets_under_sensitive_keys(self):
        stored = json.dumps(redact({"api_key": "supersecretvalue123", "headers": {"Authorization": "Token abc"}, "body": '{"p": "%s"}' % ("z" * 43)}))
        for secret in ("supersecretvalue123", "Token abc", "z" * 43):
            self.assertNotIn(secret, stored)

    def test_target_spelling_and_disabled_hsts(self):
        self.assertEqual(origin_of("HTTPS://Shop.Example/x"), ("https://shop.example", "shop.example"))
        found, report, _ = run(supplied=[record("r3.product-markup", target="shop.example")])
        self.assertEqual((found["r3.product-markup"]["observation"], report["notes"]), ("pass", []))
        off = dict(HOME, headers=dict(HOME["headers"], **{"strict-transport-security": "max-age=0"}))
        self.assertEqual(run(home=off)[0]["r6.hsts"]["observation"], "fail")


class CurrencyTests(unittest.TestCase):
    """An old check must not condemn a site for following a newer protocol version."""

    def test_newer_version_is_a_reason_to_update_the_check(self):
        moved = {"ucp": {"version": "2027-01-15", "offerings": {}}}
        finding = run({"/.well-known/ucp": reply(body=moved)})[0]["r2.ucp-profile"]
        self.assertEqual((finding["observation"], finding["reason_code"], finding["next_action"]["type"]), ("unknown", "newer-version", "test-tool-fix"))
        same = {"ucp": {"version": "2026-08-25", "offerings": {}}}
        self.assertEqual(run({"/.well-known/ucp": reply(body=same)})[0]["r2.ucp-profile"]["observation"], "fail")
        pap = {"protocol_version": "2.0", "organization": {"domain": "shop.example"}}
        self.assertEqual(run({"/.well-known/poppy.json": reply(body=pap)})[0]["r2.pap-document"]["reason_code"], "newer-version")
        config = {"acp": dict(ACP_CONFIG["acp"], api_version="2027-02-01")}
        found = run({"https://api.shop.example/checkout_sessions": reply(201, {"id": "x"})}, "checkout-acp", config=config,
                    active=["acp.checkout.create"], targets=["api.shop.example"])[0]
        self.assertEqual(found["r4.acp-checkout"]["reason_code"], "newer-version")

    def test_baseline_comparison_reports_both_directions(self):
        expected = {"pointer": "/$defs/C", "required": {"id": "string", "old": "string"}, "status": ["open"]}
        schema = {"$defs": {"C": {"required": ["id", "new"], "properties": {"status": {"enum": ["open", "held"]}}}}}
        self.assertEqual(check_baseline.differences(expected, schema), ["required: add new", "required: remove old", "status: add held"])


class RubricTests(unittest.TestCase):
    """Documentation ships beside scripts/; a scripts-only deployment skips this."""
    AUDIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "audit")

    def test_each_group_rubric_lists_its_checks(self):
        if not os.path.isdir(self.AUDIT):
            self.skipTest("audit/ is not deployed here")
        for group, label in GROUPS.items():
            with open(os.path.join(self.AUDIT, group + ".md"), encoding="utf-8") as f:
                text = f.read()
            rows = {line.split("`")[1] for line in text.splitlines() if line.startswith("| `")}
            self.assertEqual(rows, {c["id"] for c in CHECKS.values() if c["group"] == group}, group)
            self.assertIn(label, text)


if __name__ == "__main__":
    unittest.main()
