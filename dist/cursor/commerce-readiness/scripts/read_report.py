#!/usr/bin/env python3
"""
Print planning input from a readiness report without changing the file.

  readiness.json (2.0)  headline and open actions grouped by type
  score.json (v1)       raw legacy values, labelled, with the v2 checks to run

Usage:
    python read_report.py report/readiness.json
    python read_report.py report/score.json
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.catalog import report_errors  # noqa: E402
from lib.legacy import is_legacy, read_legacy  # noqa: E402
from lib.probe import force_utf8_stdout  # noqa: E402
from lib.report import ACTION_ORDER, headline, next_actions  # noqa: E402


def planning_input(doc):
    if is_legacy(doc):
        return read_legacy(doc)
    problems = report_errors(doc)
    if problems:
        raise ValueError("not a supported readiness report: " + "; ".join(problems[:3]))
    actions = {kind: [] for kind in ACTION_ORDER}
    for f in next_actions(doc):
        actions[f["next_action"]["type"]].append({
            "check_id": f["check_id"], "applicability": f["scope"]["applicability"], "observation": f["observation"],
            "reason": f["reason"], "blocked_by": f["blocked_by"], "requirement": f["requirement"],
            "owner": f["next_action"]["owner"], "action": f["next_action"]["action"], "skill": f["next_action"]["skill"]})
    return {"schema": "commerce-readiness/planning-input", "schema_version": "1.0", "headline": headline(doc),
            "target": doc["target"], "profile": doc["profile"], "actions": actions}


def main():
    ap = argparse.ArgumentParser(description="Read a v2 report or a v1 score.json for planning")
    ap.add_argument("path")
    args = ap.parse_args()
    force_utf8_stdout()
    try:
        with open(args.path, encoding="utf-8") as f:
            result = planning_input(json.load(f))
    except (OSError, ValueError) as e:
        print("Cannot read {}: {}".format(args.path, e), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
