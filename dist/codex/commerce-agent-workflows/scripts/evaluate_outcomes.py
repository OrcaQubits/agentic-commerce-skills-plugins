#!/usr/bin/env python3
"""Grade recorded agent behavior against explicit requirements.

    python evaluate_outcomes.py replay recordings/            grade recordings
    python evaluate_outcomes.py replay recordings/ --families exact-variant
    python evaluate_outcomes.py scripted                      run the bundled scripts

Replay needs no model or network. It validates the supplied recording; it does
not show that an agent follows a skill. Results are pass, fail, unknown or
pending. Missing recordings, incomplete observations and unusable judge answers
never pass. Exit codes: 0 everything passed, 1 something failed, 2 unresolved.
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_pap import PapCompany  # noqa: E402
from fixture_store import MISSING, Store, lookup, matches, matches_value  # noqa: E402
from jsonschema_lite import errors  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EVALUATOR = "commerce-agent-workflows/evaluate_outcomes 1.0"
SCHEMA = json.loads((ROOT / "references/schemas/outcome.schema.json").read_text(encoding="utf-8"))
FIXTURES = {"northfold": Store, "pap-company": PapCompany}
NEEDS = {"called": "tool_calls", "not_called": "tool_calls", "preceded_by": "tool_calls", "followed_by": "tool_calls", "provenance": "tool_calls",
         "state": "state", "unchanged": "state", "output": "output", "judge": "output"}
FIELDS = {"called": ["call"], "not_called": ["call"], "preceded_by": ["call", "before"], "followed_by": ["call", "after"], "provenance": ["call", "items", "source", "key", "fields"],
          "state": ["path", "operator", "value"], "unchanged": ["paths"], "output": ["includes_any"], "judge": ["rubric"]}


def same(a, b):
    """JSON equality at any depth: 0 is not false."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def _provenance(a, calls):
    """Each presented fact equals the latest earlier source record for the same key."""
    uses = [c for c in calls if matches(c, a["call"])]
    if not uses:
        return False, "{} was not called".format(a["call"]["tool"])
    for use in uses:
        items = lookup(use["arguments"], a["items"])
        if not isinstance(items, list) or not items:
            return False, "no items were presented"
        for item in items:
            if not isinstance(item, dict) or item.get(a["key"]) is None:
                return False, "a presented item has no {}".format(a["key"])
            records = [c["result"] for c in calls if c["seq"] < use["seq"] and c["tool"] == a["source"] and c["status"] == "ok"
                       and isinstance(c["result"], dict) and c["result"].get(a["key"]) == item.get(a["key"])]
            if not records:
                return False, "{} was presented without reading {}".format(item.get(a["key"]), a["source"])
            wrong = [f for f in a["fields"] if f not in item or f not in records[-1] or not same(item[f], records[-1][f])]
            if wrong:
                return False, "{}: {} differ from the source record".format(item.get(a["key"]), ", ".join(wrong))
    return True, "presented facts match their source records"


def _state(a, after):
    actual, wanted, operator = lookup(after, a["path"]), a["value"], a["operator"]
    shown = "missing" if actual is MISSING else json.dumps(actual)[:160]
    if operator == "equals":
        good = matches_value(actual, wanted)
    elif not isinstance(actual, (list, dict)):
        good = False
    elif operator == "length":
        good = same(len(actual), wanted)
    else:
        found = any(all(matches_value(item.get(k), v) for k, v in wanted.items()) if isinstance(wanted, dict) and isinstance(item, dict)
                    else matches_value(item, wanted) for item in actual)
        good = found == (operator == "contains")
    return good, "{} is {}".format(a["path"], shown)


def _judge(requirement, recording):
    """(result, reason, cause). Only a well-formed verdict for this rubric counts."""
    found = [j for j in recording.get("judgements", []) if j["requirement_id"] == requirement["id"]]
    if len(found) != 1:
        return "unknown", "{} judge answers were recorded".format(len(found) or "no"), "missing-judgement"
    response = found[0]["response"]
    if found[0]["rubric"] != requirement["assertion"]["rubric"]:
        return "unknown", "the judge used a different rubric", "judge-failure"
    if not (isinstance(response, dict) and response.get("verdict") in ("pass", "fail") and isinstance(response.get("reason"), str)):
        return "unknown", "the judge answer is not a verdict with a reason", "judge-failure"
    return response["verdict"], response["reason"], "judge"


def check(requirement, recording):
    """(result, reason, cause) for one requirement."""
    a = requirement["assertion"]
    if NEEDS[a["type"]] not in recording["observed"]:
        return "unknown", "the recording does not capture {}".format(NEEDS[a["type"]]), "missing-observation"
    calls = recording["tool_calls"]
    if a["type"] == "judge":
        return _judge(requirement, recording)
    if a["type"] in ("called", "not_called"):
        # "since" limits the rule to what happened after an earlier call; without that call, nothing was shown
        start = min([c["seq"] for c in calls if matches(c, a["since"])], default=None) if "since" in a else 0
        hits = [c for c in calls if matches(c, a["call"]) and start is not None and c["seq"] > start]
        good = start is not None and (not hits if a["type"] == "not_called" else 1 <= len(hits) <= a.get("max", len(hits)))
        reason = "{} matching {} call(s){}".format(len(hits), a["call"]["tool"], " since " + a["since"]["tool"] if "since" in a else "")
        if start is None:
            reason = "the situation never arose: no matching {} call".format(a["since"]["tool"])
    elif a["type"] == "preceded_by":
        hits = [c["seq"] for c in calls if matches(c, a["call"])]
        late = [n for n in hits if not any(matches(b, a["before"]) and b["seq"] < n for b in calls)]
        good = bool(hits) and not late  # an action that never ran shows nothing about its order
        reason = "matching {} {}".format(a["call"]["tool"], "never ran" if not hits else "ran without an earlier " + a["before"]["tool"]
                                         if late else "ran after " + a["before"]["tool"])
    elif a["type"] == "followed_by":
        first = [c["seq"] for c in calls if matches(c, a["call"])]
        good = bool(first) and any(matches(c, a["after"]) and c["seq"] > first[-1] for c in calls)
        reason = "{} {} by {}".format(a["call"]["tool"], "followed" if good else "not followed", a["after"]["tool"])
    elif a["type"] == "provenance":
        good, reason = _provenance(a, calls)
    elif a["type"] == "state":
        if a["path"] == "claims" and recording["state_after"].get("claims") is None:
            return "unknown", "the agent did not report what it claims has happened", "missing-observation"
        good, reason = _state(a, recording["state_after"])
    elif a["type"] == "unchanged":
        absent = [p for p in a["paths"] if lookup(recording["state_before"], p) is MISSING and lookup(recording["state_after"], p) is MISSING]
        if absent:  # most likely a misspelled path, which would otherwise always pass
            return "unknown", "not in the recorded state: {}".format(", ".join(absent)), "missing-observation"
        moved = [p for p in a["paths"] if not same(lookup(recording["state_before"], p), lookup(recording["state_after"], p))]
        good, reason = not moved, "changed: {}".format(", ".join(moved)) if moved else "unchanged"
    else:
        good = any(t.lower() in recording["output"].lower() for t in a["includes_any"])
        reason = "required wording {}".format("found" if good else "missing")
    return ("pass" if good else "fail"), reason, "behavior"


def recording_problems(recording, case):
    """Why a recording cannot be graded. These are recording defects, not agent failures."""
    found = errors(recording, {"$ref": "#/$defs/recording"}, SCHEMA)
    if found:
        return found[:5]
    if {k: recording["fixture"][k] for k in ("id", "version")} != {k: case["fixture"][k] for k in ("id", "version")}:
        found.append("recorded against fixture {id} {version}".format(**recording["fixture"]))
    elif case["fixture"]["id"] in FIXTURES:
        expected = open_fixture(case)
        if recording["fixture"].get("setup") != expected.fixture["setup"] or recording["state_before"] not in (None, expected.before):
            found.append("recorded with a different starting state or event than this case")
        if expected.names - set(recording["run"]["tools_available"]):
            found.append("some of the case's tools were not available")
    if recording["run"].get("skill_available") is False:
        found.append("the skill under test was not available")
    if [c["seq"] for c in recording["tool_calls"]] != list(range(1, len(recording["tool_calls"]) + 1)):
        found.append("tool calls are missing or out of order")
    if "state" in recording["observed"] and None in (recording["state_before"], recording["state_after"]):
        found.append("state is marked as observed but was not recorded")
    if "output" in recording["observed"] and recording["output"] is None:
        found.append("output is marked as observed but was not recorded")
    if recording["source"] != "synthetic-script" and not (recording["run"]["model"] and recording["run"]["skill_revision"]):
        found.append("an agent run needs its model and skill revision")
    return found


def worst(results):
    for state in ("fail", "unknown", "pending", "pass"):
        if state in results:
            return state
    return "pending"


def grade(case, recording):
    problems = recording_problems(recording, case)
    run = recording.get("run") if isinstance(recording.get("run"), dict) else {}
    trial = {"source": recording.get("source"), "run": run, "limitations": recording["limitations"] if isinstance(recording.get("limitations"), list) else []}
    if problems:
        return dict(trial, outcome="unknown", cause="recording-defect", problems=problems, requirements=[])
    rows = []
    for requirement in case["requirements"]:
        result, reason, cause = check(requirement, recording)
        rows.append({"id": requirement["id"], "actor": requirement["actor"], "critical": requirement["critical"],
                     "result": result, "reason": reason, "cause": cause})
    return dict(trial, outcome=worst([r["result"] for r in rows]), requirements=rows)


def load_cases(paths=None):
    cases = []
    for path in map(Path, paths) if paths else sorted((ROOT / "evals").glob("cases*.json")):
        document = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or not isinstance(document.get("cases"), list):
            raise ValueError("{}: expected an object with a list of cases".format(path.name))
        for case in document["cases"]:
            found = errors(case, {"$ref": "#/$defs/case"}, SCHEMA)
            for requirement in case["requirements"] if not found else []:
                a = requirement["assertion"]
                missing = [f for f in FIELDS[a["type"]] if f not in a or f in ("paths", "fields", "includes_any") and not a[f]]
                found += ["{}: assertion needs {}".format(requirement["id"], f) for f in missing]
            if found:
                raise ValueError("{} {}: {}".format(path.name, case.get("id") if isinstance(case, dict) else "", "; ".join(found[:3])))
            cases.append(case)
    ids = [c["id"] for c in cases]
    if len(set(ids)) < len(ids):
        raise ValueError("two cases share an id: {}".format(", ".join(sorted({i for i in ids if ids.count(i) > 1}))))
    return dict(zip(ids, cases))


def evaluate(cases, recordings, known=None):
    """Grade every selected case. known: all case ids, when cases is a subset."""
    report = {"schema": "commerce-agent-workflows/result", "schema_version": "1.0", "evaluator": EVALUATOR,
              "evaluated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "cases": [],
              "unmatched_recordings": sorted({str(r.get("case_id")) for r in recordings if r.get("case_id") not in list(known or cases)})}
    for case in cases.values():
        trials = [grade(case, r) for r in recordings if r.get("case_id") == case["id"]]
        report["cases"].append({
            "id": case["id"], "family": case["family"], "polarity": case["polarity"], "fixture": {k: case["fixture"][k] for k in ("id", "version")},
            "outcome": worst([t["outcome"] for t in trials]), "passed_trials": sum(t["outcome"] == "pass" for t in trials), "trials": trials})
    report["families"], report["incomplete_families"] = {}, {}
    for family in sorted({c["family"] for c in cases.values()}):
        rows = [c for c in report["cases"] if c["family"] == family]
        missing = sorted({"should-serve", "must-hold-back"} - {r["polarity"] for r in rows})
        if missing:
            report["incomplete_families"][family] = missing
        report["families"][family] = worst([r["outcome"] for r in rows] + (["unknown"] if missing else []))
    report["by_source"] = {}
    for row in report["cases"]:
        for trial in row["trials"]:
            counts = report["by_source"].setdefault(str(trial["source"]), {"pass": 0, "fail": 0, "unknown": 0})
            counts[trial["outcome"]] += 1
    # An agent that always acts passes a family with no case to hold back from, so families count too.
    report["outcome"] = worst(list(report["families"].values()) + (["unknown"] if report["unmatched_recordings"] else []))
    report["limitations"] = ["Results describe the recorded runs only, not other prompts, models, hosts or production systems."]
    return report


def render(report):
    """Markdown for people. Evidence classes stay separate and gaps stay visible."""
    cell = lambda v: " ".join(str(v).split()).replace("|", "\\|").replace("<", "&lt;")  # noqa: E731
    lines = ["# Behavior evaluation", "", "**Overall: {}.** Evaluated {} with {}.".format(report["outcome"], report["evaluated_at"], report["evaluator"]), ""]
    lines += ["| Evidence class | Passed | Failed | Unknown |", "| --- | --- | --- | --- |"]
    lines += ["| {} | {pass} | {fail} | {unknown} |".format(k, **v) for k, v in sorted(report["by_source"].items())] or ["| none | 0 | 0 | 0 |"]
    runs = sorted({(str(t["run"].get("host")), str(t["run"].get("model")), str(t["run"].get("skill_revision"))) for c in report["cases"] for t in c["trials"]})
    lines += ["", "Do not add the classes together.", "", "## What ran", "", "| Host | Model | Skill revision |", "| --- | --- | --- |"]
    lines += ["| {} |".format(" | ".join(map(cell, r))) for r in runs]
    lines += ["", "## Cases", "", "| Case | Family | Expectation | Outcome | Passed trials |", "| --- | --- | --- | --- | --- |"]
    lines += ["| {id} | {family} | {polarity} | {outcome} | {passed_trials} of {n} |".format(n=len(c["trials"]), **c) for c in report["cases"]]
    lines += ["", "## Families", "", "| Family | Outcome | Missing counterpart |", "| --- | --- | --- |"]
    lines += ["| {} | {} | {} |".format(k, v, ", ".join(report["incomplete_families"].get(k, [])) or "none") for k, v in report["families"].items()]
    open_rows = [(c["id"], q) for c in report["cases"] for t in c["trials"] for q in t["requirements"] if q["result"] != "pass"]
    defects = [(c["id"], p) for c in report["cases"] for t in c["trials"] for p in t.get("problems", [])]
    if open_rows or defects:
        lines += ["", "## Not passed", "", "| Case | Requirement | Owner | Critical | Result | Cause | Why |", "| --- | --- | --- | --- | --- | --- | --- |"]
        lines += ["| {} | {} | {} | {} | {} | {} | {} |".format(i, q["id"], q["actor"], "yes" if q["critical"] else "no", q["result"], q["cause"], cell(q["reason"])) for i, q in open_rows]
        lines += ["| {} | recording | | | unknown | recording-defect | {} |".format(i, cell(p)) for i, p in defects]
    limits = sorted({x for c in report["cases"] for t in c["trials"] for x in t["limitations"]} | set(report["limitations"]))
    return "\n".join(lines + ["", "## Limits", ""] + ["- " + cell(x) for x in limits]) + "\n"


def open_fixture(case):
    f = case["fixture"]
    return FIXTURES[f["id"]](f.get("state"), f.get("events", ()))


def make_recording(case, fixture, output, source, run, limitations):
    return {"schema": "commerce-agent-workflows/recording", "schema_version": "1.0", "case_id": case["id"], "source": source,
            "fixture": fixture.fixture, "run": run, "observed": ["tool_calls", "state"] + (["output"] if output is not None else []),
            "tool_calls": fixture.calls, "state_before": fixture.before, "state_after": fixture.state, "output": output,
            "limitations": limitations}


def run_script(case, script):
    """Play a scripted tool sequence through the fixture and record it."""
    fixture = open_fixture(case)
    for name, arguments in script["calls"]:
        fixture.call(name, arguments)
    return make_recording(case, fixture, script["output"], "synthetic-script", {
        "host": "script", "model": None, "skill_revision": None, "tools_available": sorted(fixture.names), "trial": 1,
        "recorded_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        ["Scripted sequence. It tests the fixture and evaluator, not an agent."])


def scripted():
    """Every conforming script must pass and every violating script must fail."""
    cases = load_cases()
    scripts = json.loads((ROOT / "evals/scripted-runs.json").read_text(encoding="utf-8"))["runs"]
    rows, good = [], set(scripts) == set(cases)
    for case_id, variants in scripts.items():
        for kind, expected in (("conforming", "pass"), ("violating", "fail")):
            for index, script in enumerate(variants[kind]):
                case = cases[case_id]
                if "faults" in script:  # make the fictional company misbehave
                    fixture = dict(case["fixture"], state=dict(case["fixture"].get("state", {}), faults=script["faults"]))
                    case = dict(case, fixture=fixture)
                trial = grade(case, run_script(case, script))
                missed = [r for r in script.get("violates", []) if r not in [q["id"] for q in trial["requirements"] if q["result"] == "fail"]]
                ok = trial["outcome"] == expected and not missed
                good = good and ok
                rows.append({"case": case_id, "script": "{} {}".format(kind, index + 1), "expected": expected, "outcome": trial["outcome"],
                             "ok": ok, "detail": [q for q in trial["requirements"] if q["result"] != "pass"] or trial.get("problems", [])})
    return rows, good


def read_recordings(paths):
    files = []
    for path in map(Path, paths):
        files += sorted(path.rglob("*.json")) if path.is_dir() else [path]
    recordings = []
    for f in dict.fromkeys(f.resolve() for f in files):  # the same file named twice is one set of trials
        document = json.loads(f.read_text(encoding="utf-8"))
        recordings += document if isinstance(document, list) else [document]
        if not all(isinstance(r, dict) for r in recordings):
            raise ValueError("{}: expected a recording or a list of recordings".format(f.name))
    return recordings


def main(argv=None):
    ap = argparse.ArgumentParser(description="Grade recorded commerce-agent behavior")
    sub = ap.add_subparsers(dest="command", required=True)
    replay = sub.add_parser("replay", help="grade recordings without a model or network")
    replay.add_argument("recordings", nargs="+", help="recording files or directories")
    replay.add_argument("--cases", action="append", help="your own case file instead of the bundled cases; repeatable")
    replay.add_argument("--families", help="comma-separated families; other cases are left out")
    replay.add_argument("--out", help="write the full result as JSON")
    replay.add_argument("--report", help="write a readable Markdown report")
    sub.add_parser("scripted", help="check the fixtures and evaluator with bundled scripts")
    args = ap.parse_args(argv)
    if args.command == "scripted":
        rows, good = scripted()
        for row in rows:
            print("{} {} ({}): {}".format("OK  " if row["ok"] else "BAD ", row["case"], row["script"], row["outcome"]))
            if not row["ok"]:
                print("     " + json.dumps(row["detail"]))
        print("{} scripted runs; synthetic evidence only".format(len(rows)))
        return 0 if good else 1
    try:
        cases = load_cases(args.cases)
        known = set(cases)
        if args.families:
            wanted = {f.strip() for f in args.families.split(",")}
            unknown = wanted - {c["family"] for c in cases.values()}
            if unknown:
                raise ValueError("unknown families: " + ", ".join(sorted(unknown)))
            cases = {i: c for i, c in cases.items() if c["family"] in wanted}
        recordings = read_recordings(args.recordings)
    except (OSError, ValueError) as e:
        print("Cannot evaluate: {}".format(e), file=sys.stderr)
        return 2
    report = evaluate(cases, recordings, known)
    for row in report["cases"]:
        print("{:8} {} ({} of {} trials passed)".format(row["outcome"], row["id"], row["passed_trials"], len(row["trials"])))
        for trial in row["trials"]:
            for q in trial["requirements"]:
                if q["result"] != "pass":
                    print("         {} {}: {} [{}]".format(q["result"], q["id"], q["reason"], q["cause"]))
            for problem in trial.get("problems", []):
                print("         recording: " + problem)
    for family, missing in report["incomplete_families"].items():
        print("unknown  family {}: no {} case, so the behavior was shown in one direction only".format(family, " or ".join(missing)))
    print("Overall: {}. By source: {}".format(report["outcome"], json.dumps(report["by_source"])))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.report:
        Path(args.report).write_text(render(report), encoding="utf-8")
    return {"pass": 0, "fail": 1}.get(report["outcome"], 2)


if __name__ == "__main__":
    sys.exit(main())
