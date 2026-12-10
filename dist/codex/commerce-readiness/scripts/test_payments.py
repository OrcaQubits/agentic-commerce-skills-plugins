"""Payment challenge regressions using an offline transport."""
import base64
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fixtures_http import SITE, TIMEOUT, reply, run  # noqa: E402

DOC = {"x402Version": 2, "resource": {"url": "https://shop.example/paid"},
       "accepts": [{"scheme": "exact", "network": "eip155:84532", "amount": "1000",
                    "asset": "USDC", "payTo": "merchant", "maxTimeoutSeconds": 60}]}
HEADER = base64.b64encode(json.dumps(DOC).encode()).decode()
VALID = reply(402, headers={"PAYMENT-REQUIRED": HEADER})


def challenges(finding):
    return [c for e in finding["evidence"] for c in e.get("conditions", {}).get("payment_challenges", [])]


class PaymentProbe(unittest.TestCase):
    def check(self, routes, **kwargs):
        found, _, site = run(routes, groups=["r5"], **kwargs)
        self.assertEqual({c["method"] for c in site.calls}, {"GET"})
        return found["r5.payment-challenge"]

    def test_unrelated_402_is_unresolved(self):
        finding = self.check({"/paid": reply(402, "payment needed")})
        self.assertEqual((finding["observation"], finding["reason_code"]), ("unknown", "unrecognized-402"))

    def test_scan_continues_and_records_version(self):
        finding = self.check({"/paid": reply(402, "<html>pay</html>"), "/x402": VALID})
        self.assertEqual(finding["observation"], "pass")
        self.assertTrue(any(c.get("version") == 2 for c in challenges(finding)))
        self.assertTrue(any("Sampled conventional paths" in x for x in finding["limits"]))
        self.assertTrue(any("settlement" in x for x in finding["limits"]))

    def test_malformed_challenge_is_a_failure_with_the_protocol_skill(self):
        finding = self.check({"/x402": reply(402, headers={"PAYMENT-REQUIRED": "!!!"})})
        self.assertEqual(finding["observation"], "fail")
        self.assertEqual(finding["next_action"]["skill"], "x402-agentic-payments:x402-http-payments")

    def test_legacy_version_is_not_a_supported_challenge(self):
        finding = self.check({"/x402": reply(402, '{"x402Version":1}')})
        self.assertEqual(finding["observation"], "unknown")
        self.assertEqual(challenges(finding)[0]["status"], "unsupported")

    def test_agreed_resource_must_answer_with_a_challenge(self):
        config = {"payments": {"challenge_urls": [SITE + "/report", SITE + "/data"]}}
        good = {"/report": VALID, "/data": VALID}
        self.assertEqual(self.check(good, profile="payment-402", config=config)["observation"], "pass")
        for answer, expected in ((reply(200, "free"), "fail"), (reply(404), "fail"), (TIMEOUT, "unknown")):
            finding = self.check(dict(good, **{"/data": answer}), profile="payment-402", config=config)
            self.assertEqual(finding["observation"], expected)
        self.assertEqual(self.check({}, profile="payment-402")["observation"], "blocked")


if __name__ == "__main__":
    unittest.main()
