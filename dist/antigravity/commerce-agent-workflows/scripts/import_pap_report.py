#!/usr/bin/env python3
"""Normalize an official PAP Company kit report without widening its claims.

    python import_pap_report.py .poppy/last-results.json --kit-revision <commit> \\
        --command "node validate/index.ts check https://staging.example.com" \\
        --environment staging --out pap-evidence.json

Reads the kit's last-results.json; it does not run the kit or use the network.
Upstream pass/fail/warn/skip and MUST/SHOULD are kept. The output can be passed
to `readiness_audit.py --profile pap-company --evidence pap-evidence.json`.

Only the kit's automated coverage is summarized: foundation and signed-out
interfaces. Sign-in, handoff, Direct Conversations, extensions and personal
agents are never reported as validated from a kit report.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jsonschema_lite import errors  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# Kit report format and check counts reviewed at commit 8e721e4 (2026-12-07).
SUPPORTED = ("poppy-validator", "1.0")
AREAS = {"foundation": ("pap.company.kit-foundation", 65), "interfaces": ("pap.company.kit-signed-out-interfaces", 65)}
NOT_COVERED = ["sign-in", "handoff to a person", "Direct Conversations", "Operations, UCP and other extensions", "personal agent behavior"]
# Reasons that say the company does not offer the capability. Any other skip is unresolved.
INAPPLICABLE = ("poppy.json lists no ", "poppy.json doesn't list ", "The Company has no OAuth issuer", "The Company offers no type of sign-in",
                "grant_types_supported doesn't include ", "scopes_supported lists no scopes", "The issuer's protected_resources lists no other domain",
                "The tasks response lists no ", "The tasks response has no ", "The Company doesn't stream events", "The token endpoint's URL is the issuer", "The report got no alternative to check")


# With no issuer, these checks have nothing to test. The kit words them like a missing test identity,
# so they count as inapplicable only when the same report shows a working Session and no issuer.
NEEDS_ISSUER = ("No test Personal Agent or issuer.", "The Company offers Personal Agents no account access", "The Company has no issuer")


def is_issuerless(results):
    started = any(r.get("id") == "session.start" and r.get("status") == "pass" for r in results)
    return started and any(str(r.get("reason", "")).startswith("The Company has no OAuth issuer") for r in results)


def classify(result, issuerless=False):
    """(normalized observation, why) for one upstream check."""
    status = result.get("status")
    if status == "pass":
        return "pass", "the kit passed this check"
    if status == "fail":
        return "fail", result.get("cause") or result.get("got") or "the kit failed this check"
    if status == "warn" and result.get("inconclusive"):
        return "unknown", result.get("cause") or "the kit could not decide"
    if status == "warn":
        return "fail", "a SHOULD is not met: {}".format(result.get("cause") or result.get("got") or "see the raw report")
    if status == "skip":
        reason = result.get("reason") or "no reason given"
        # "Pass --probe ..." asks for an input, so that check is still open.
        applies = "Pass --" in reason or not reason.startswith(INAPPLICABLE + (NEEDS_ISSUER if issuerless else ()))
        return ("unknown" if applies else "not-applicable"), reason
    return "unknown", "unrecognized kit status {!r}".format(status)


def summarize(area, rows, baseline, online):
    """(observation, reason, limits) for one automated area."""
    limits = []
    advisory = [r["id"] for r in rows if r["observation"] == "fail" and r["level"] == "SHOULD"]
    if advisory:
        limits.append("SHOULD not met: {}.".format(", ".join(advisory)))
    required = [r["id"] for r in rows if r["observation"] == "fail" and r["level"] != "SHOULD"]
    open_checks = [r["id"] for r in rows if r["observation"] == "unknown"]
    if required:
        return "fail", "{} required {} check(s) failed: {}.".format(len(required), area, ", ".join(required[:5])), limits
    if not online:
        return "unknown", "The kit checked a local file only. That covers document structure, not a deployment.", limits
    distinct = len({r["id"] for r in rows})
    if distinct < baseline or distinct != len(rows):
        return "unknown", "The report has {} distinct {} checks in {} rows; a full run has at least {}.".format(
            distinct, area, len(rows), baseline), limits
    if open_checks:
        return "unknown", "{} {} check(s) are unresolved: {}.".format(len(open_checks), area, ", ".join(open_checks[:5])), limits
    if not any(r["observation"] == "pass" for r in rows):
        return "unknown", "No {} check passed; every check was inapplicable.".format(area), limits
    return "pass", "All applicable required {} checks passed.".format(area), limits


def normalize(raw, options):
    report = json.loads(raw)
    if not isinstance(report, dict):
        raise ValueError("the report is not a JSON object")
    target = report.get("target") or options.get("target")
    if options.get("target") and options["target"].rstrip("/").lower() != str(target).rstrip("/").lower():
        raise ValueError("the report is for {}, not {}".format(target, options["target"]))
    document = {
        "schema": "commerce-agent-workflows/pap-kit-import", "schema_version": "1.0",
        "kit": {"tool": report.get("tool"), "protocol_version": report.get("protocol_version"), "revision": options["kit_revision"],
                "command": options["command"], "design": options.get("design"), "generated_at": report.get("generated_at"),
                "target": target, "environment": options["environment"], "conditions": options.get("conditions"), "notes": report.get("notes", []),
                "raw_report": {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "uri": options["uri"]}},
        "classification": "classified", "not_covered_by_kit": NOT_COVERED, "upstream_results": [], "records": []}
    results = report.get("results")
    if ((report.get("tool"), report.get("protocol_version")) != SUPPORTED or not isinstance(results, list)
            or not all(isinstance(r, dict) for r in results)):
        document["classification"] = "unclassified: expected {} {} from last-results.json".format(*SUPPORTED)
        return document
    issuerless = is_issuerless(report["results"])
    for result in report["results"]:
        observation, why = classify(result, issuerless)
        document["upstream_results"].append({
            "id": result.get("id"), "milestone": result.get("milestone"), "level": result.get("level"), "status": result.get("status"),
            "inconclusive": bool(result.get("inconclusive")), "observation": observation, "reason": why, "spec_url": result.get("specUrl")})
    if not target:
        document["classification"] = "structure only: a local poppy.json was checked and no deployment was named"
        return document
    for area, (check_id, baseline) in AREAS.items():
        rows = [r for r in document["upstream_results"] if r["milestone"] == area]
        observation, reason, limits = summarize(area, rows, baseline, bool(report.get("hosts")))
        counts = {s: sum(r["status"] == s for r in rows) for s in ("pass", "fail", "warn", "skip")}
        document["records"].append({
            "check_id": check_id, "kind": "observation", "observation": observation, "reason": reason, "method": "live-integration",
            "statement": "Official Company kit, {}: {pass} passed, {fail} failed, {warn} warnings, {skip} skipped.".format(area, **counts),
            "source": options["command"], "version": "kit {}; protocol {}".format(options["kit_revision"], report["protocol_version"]),
            "recorded_at": report.get("generated_at"), "target": target, "environment": options["environment"],
            "tool": "poppy-validator", "artifact": document["kit"]["raw_report"], "conditions": {"upstream_counts": counts},
            "limits": limits + ["Not covered by this kit: {}.".format(", ".join(NOT_COVERED))]})
    schema = json.loads((ROOT / "references/schemas/readiness-v2.schema.json").read_text(encoding="utf-8"))
    problems = errors(document, {"$ref": "#/$defs/suppliedDocument"}, schema)
    if problems:
        raise ValueError("cannot normalize: " + "; ".join(problems[:3]))
    return document


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report", type=Path, help="the kit's .poppy/last-results.json")
    ap.add_argument("--kit-revision", required=True, help="commit or release of the kit that ran")
    ap.add_argument("--command", required=True, help="the exact command that produced the report")
    ap.add_argument("--environment", required=True)
    ap.add_argument("--target", help="deployment URL when the report has none")
    ap.add_argument("--design", help="selected design file")
    ap.add_argument("--conditions", help="test identity, allowlist or other conditions, without secrets")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    try:
        document = normalize(args.report.read_bytes(), {k: getattr(args, k) for k in (
            "kit_revision", "command", "environment", "target", "design", "conditions")} | {"uri": args.report.name})
    except (OSError, ValueError) as e:
        print("Cannot import {}: {}".format(args.report, e), file=sys.stderr)
        return 2
    args.out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(document["classification"])
    for record in document["records"]:
        print("{}: {}. {}".format(record["check_id"], record["observation"], record["reason"]))
    print("Not covered by the kit: {}".format(", ".join(NOT_COVERED)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
