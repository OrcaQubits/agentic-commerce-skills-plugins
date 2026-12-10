#!/usr/bin/env python3
"""
Commerce readiness assessment - runner.

Observes one target against one versioned profile and writes:

  <out>/readiness.json   findings with scope, basis, evidence and limits (schema 2.0)
  <out>/READINESS.md     the same report for people

Results are pass, fail, unknown, blocked or not-applicable. There is no overall
score. Earlier reports move to <out>/history/; a v1 score.json is left alone.

Default mode sends GET, OPTIONS and MCP tools/list. Active tests need an
authorized host and named operations; none completes a purchase or pays.

Usage:
    python readiness_audit.py https://shop.example.com
    python readiness_audit.py https://shop.example.com --profile public-catalog --config assessment.json
    python readiness_audit.py https://shop.example.com --groups r1,r2 --json-only
    python readiness_audit.py "Example Agent" --profile pap-personal-agent --evidence records.json
    python readiness_audit.py https://staging.example.com --profile checkout-acp --config assessment.json \\
        --active acp.checkout.create --authorize-target api.staging.example.com
"""
import argparse
import concurrent.futures as cf
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.catalog import (CHECKS, DEFAULT_PROFILE, GROUPS, OPERATIONS, PROFILES, InputError,  # noqa: E402
                         validate_config, validate_supplied)
from lib.probe import Context, fetch, force_utf8_stdout, origin_of  # noqa: E402
from lib.report import Recorder, build_report, headline, render_markdown, select_checks, write_report  # noqa: E402,F401
from lib.request_policy import RequestPolicy  # noqa: E402
import probe_agent_access  # noqa: E402
import probe_catalog  # noqa: E402
import probe_discovery  # noqa: E402
import probe_payments  # noqa: E402
import probe_transact  # noqa: E402
import probe_trust  # noqa: E402

PROBES = {"fetch-access": probe_agent_access, "discovery": probe_discovery, "catalog": probe_catalog,
          "interaction": probe_transact, "payments": probe_payments, "trust": probe_trust}


def assess(target, profile_id=None, groups=None, config=None, supplied=(), policy=None, transport=fetch):
    """Run one assessment and return its report. CLI and MCP both call this."""
    if (profile_id or DEFAULT_PROFILE) not in PROFILES:
        raise InputError("unknown profile {}; known: {}".format(profile_id, ", ".join(PROFILES)))
    profile = PROFILES[profile_id or DEFAULT_PROFILE]
    if groups is not None and (not groups or set(groups) - set(GROUPS)):
        raise InputError("groups must name one or more of {}".format(", ".join(GROUPS)))
    config = validate_config(config or {})
    policy = policy or RequestPolicy()
    selected = [c["id"] for c in select_checks(profile, groups)]
    if not selected:
        raise InputError("profile {} has no checks in the selected groups".format(profile["id"]))
    routes = set(profile["routes"]) | set(config.get("routes", ()))
    recorder, requests = Recorder(selected), []
    if any(CHECKS[c]["execution"] != "supplied" for c in selected):
        origin, host = origin_of(target)
        if not host or any(ch.isspace() for ch in host):
            raise InputError("profile {} needs a site URL".format(profile["id"]))
        target = origin
        ctx = Context(origin, host, config, policy, routes, transport)
        requests = ctx.requests
        wanted = {name: module for name, module in PROBES.items() if recorder.wants(*module.CHECKS)}
        with cf.ThreadPoolExecutor(max_workers=len(wanted)) as pool:
            futures = {pool.submit(module.probe, ctx, recorder): name for name, module in wanted.items()}
            for future in cf.as_completed(futures):
                try:
                    future.result()
                except Exception as e:  # a probe defect must not become a site finding
                    recorder.crashed(futures[future], wanted[futures[future]].CHECKS, e)
    scope = {"id": target, "market": config.get("market"), "account": config.get("account"),
             "environment": config.get("environment", "unspecified")}
    return build_report(scope, profile, routes, groups, recorder, policy, requests, supplied, config.get("not_applicable"))


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise InputError("cannot read {}: {}".format(path, e))


def _split(value):
    return [v.strip() for v in value.split(",") if v.strip()] if value is not None else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Assess one target against one commerce readiness profile")
    ap.add_argument("target", nargs="?", help="site URL or bare host; any name for profiles that use supplied records only")
    ap.add_argument("--profile", default=DEFAULT_PROFILE, help="default: {}".format(DEFAULT_PROFILE))
    ap.add_argument("--list-profiles", action="store_true", help="list profiles, their checks and limits, then exit")
    ap.add_argument("--groups", "--modules", help="comma-separated subset of r1..r6")
    ap.add_argument("--config", help="JSON file with agreed endpoints and scope (contract/config.schema.json)")
    ap.add_argument("--evidence", action="append", default=[], help="JSON file of supplied records; repeatable")
    ap.add_argument("--active", help="comma-separated active operations: {}".format(", ".join(OPERATIONS)))
    ap.add_argument("--authorize-target", action="append", default=[],
                    help="host you are authorized to send active operations to; repeatable")
    ap.add_argument("--out", default="report", help="output directory (default: report/)")
    ap.add_argument("--json-only", action="store_true", help="print readiness.json to stdout, write no files")
    args = ap.parse_args(argv)
    force_utf8_stdout()
    if args.list_profiles:
        for p in PROFILES.values():
            print("{} {}\n  {}".format(p["id"], p["version"], p["purpose"]))
            print("  checks: {}\n  limits: {}\n".format(", ".join(c["id"] for c in p["checks"]), " ".join(p["limits"])))
        return 0
    if not args.target:
        ap.error("a target is required")
    try:
        policy = RequestPolicy(_split(args.active) or (), args.authorize_target)
        supplied = [r for path in args.evidence for r in validate_supplied(_load(path))]
        for operation in sorted(policy.operations):
            sys.stderr.write("Active operation {} at {}: {}\n".format(
                operation, ", ".join(sorted(policy.targets)), OPERATIONS[operation]))
        report = assess(args.target, args.profile, _split(args.groups),
                        _load(args.config) if args.config else {}, supplied, policy)
    except ValueError as e:
        print("Cannot assess: {}".format(e), file=sys.stderr)
        return 2
    if args.json_only:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    for path in write_report(report, args.out):
        print("Kept earlier report as {}".format(path))
    print(headline(report))
    print("Report: {}  Data: {}".format(os.path.join(args.out, "READINESS.md"), os.path.join(args.out, "readiness.json")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
