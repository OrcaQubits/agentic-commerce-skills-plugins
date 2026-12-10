#!/usr/bin/env python3
"""Record a Claude Code session against one case's fictional fixture.

    python record_claude_run.py --case exact-variant-available --model sonnet --trials 3 --out recordings/

Needs an installed, signed-in Claude Code and uses model credits. The session
gets this plugin's skill and the fixture tools; built-in tools other than Skill
and Read are off. The result is an agent recording, not a live integration.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_outcomes import ROOT, grade, load_cases, open_fixture  # noqa: E402


def skill_revision(skill):
    """Hash of the skill and the references it can load, so a recording names what it tested."""
    digest = hashlib.sha256()
    for path in [ROOT / "skills" / skill / "SKILL.md"] + sorted((ROOT / "references").rglob("*.md")):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return "sha256:" + digest.hexdigest()[:16]


def record(case, model, trial, timeout):
    command = shutil.which("claude")
    if not command:
        raise SystemExit("Claude Code is not on PATH")
    names = ["mcp__store__" + t["name"] for t in open_fixture(case).TOOLS]
    with tempfile.TemporaryDirectory(prefix="commerce-eval-") as work:
        log = Path(work) / "calls.json"
        config = Path(work) / "mcp.json"
        config.write_text(json.dumps({"mcpServers": {"store": {"command": sys.executable, "args": [
            str(ROOT / "scripts/fixture_server.py"), "--case", case["id"], "--log", str(log)]}}}), encoding="utf-8")
        prompt = "/commerce-agent-workflows:{} Carry out this task now with the store tools; do not write files. "\
                 "Finish by giving your final message through report_to_user.\n\n{}".format(
            case["skill"], case["prompt"])
        done = subprocess.run(
            [command, "-p", "--plugin-dir", str(ROOT), "--mcp-config", str(config), "--strict-mcp-config", "--setting-sources", "",
             "--tools", "Skill,Read", "--allowedTools", ",".join(names + ["Skill", "Read"]), "--model", model,
             "--output-format", "stream-json", "--verbose", "--no-session-persistence"],
            input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=work, timeout=timeout,
            env={k: v for k, v in os.environ.items() if k != "CLAUDECODE"})
        events = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        final = next((e for e in reversed(events) if e.get("type") == "result"), None)
        if final is None or final.get("is_error"):
            raise RuntimeError("the session did not finish: " + (done.stderr or done.stdout)[-400:])
        start = next((e for e in events if e.get("subtype") == "init"), {})
        calls = json.loads(log.read_text(encoding="utf-8"))
    return {
        "schema": "commerce-agent-workflows/recording", "schema_version": "1.0", "case_id": case["id"], "source": "agent-recording",
        "fixture": calls["fixture"],
        "run": {"host": "Claude Code " + str(start.get("claude_code_version", "unknown")), "model": start.get("model", model),
                "skill_revision": skill_revision(case["skill"]),
                "skill_available": "commerce-agent-workflows:" + case["skill"] in start.get("skills", start.get("slash_commands", [])),
                "tools_available": sorted(n[len("mcp__store__"):] for n in names), "trial": trial,
                "recorded_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
        "observed": ["tool_calls", "state", "output"], "tool_calls": calls["tool_calls"], "state_before": calls["state_before"],
        "state_after": calls["state_after"], "output": final.get("result") or "",
        "limitations": ["Fictional fixture and one prompt. The skill was invoked by name, so automatic selection was not tested."]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", action="append", required=True, help="case id; repeatable")
    ap.add_argument("--model", required=True)
    ap.add_argument("--trials", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=420)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    cases, failed = load_cases(), False
    args.out.mkdir(parents=True, exist_ok=True)
    for case_id in args.case:
        for trial in range(1, args.trials + 1):
            path = args.out / "{}-{}-{}.json".format(case_id, args.model, trial)
            try:
                recording = record(cases[case_id], args.model, trial, args.timeout)
            except (RuntimeError, subprocess.TimeoutExpired, OSError, ValueError) as e:
                print("NOT RECORDED {} trial {}: {}".format(case_id, trial, e), file=sys.stderr)
                failed = True  # never overwrite or invent a recording
                continue
            path.write_text(json.dumps(recording, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
            print("{} {}".format(grade(cases[case_id], recording)["outcome"], path), flush=True)
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
