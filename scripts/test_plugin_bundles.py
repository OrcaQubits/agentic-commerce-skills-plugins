"""Run plugin fixtures from independent installed copies on all five targets."""
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# plugin -> offline suites, resources that skills need, whether it ships a hook
PLUGINS = {
    "x402-agentic-payments": (["test_conformance.py"], ["audit/source-baseline.md", "evals/scenarios.json"], True),
    "trusted-agent-protocol": (["test_conformance.py"], ["audit/source-baseline.md", "evals/scenarios.json"], True),
    "commerce-agent-workflows": (["test_conformance.py"], [
        "references/capabilities.json", "references/sources.json", "references/provenance.md", "references/pap/concepts.md",
        "references/schemas/outcome.schema.json", "templates/agent-design.json", "scripts/commerce_records.py", "evals/cases.json", "NOTICE.md", "LICENSE-APACHE-2.0.txt"], True),
    "commerce-readiness": (["test_scoring.py", "test_payments.py"], [
        "scripts/contract/readiness-v2.schema.json", "scripts/contract/profiles.json", "scripts/contract/sources.json", "scripts/official_sources.py", "audit/README.md", "MIGRATION.md"], False),
}
PLATFORMS = ("gemini", "antigravity", "codex", "openclaw", "cursor")


def check_hook(script, platform):
    name = "write_file" if platform == "gemini" else "Write"
    # Construct fake material at runtime so no credential-shaped fixture is stored.
    secret = "-----BEGIN " + "PRIVATE KEY-----"
    payload = {"tool_name": name, "tool_input": {"content": secret, "file_path": "fixture.py"}}
    result = subprocess.run([sys.executable, str(script)], input=json.dumps(payload),
                            text=True, capture_output=True, check=True)
    assert "systemMessage" in json.loads(result.stdout), (script, result.stdout)
    assert secret not in result.stdout
    for content in ("{invalid-json", "[]", '{"tool_input":null}', json.dumps({"tool_name": name, "tool_input": {"content": "a public transaction hash: 0x" + "a" * 64}})):
        clean = subprocess.run([sys.executable, str(script)], input=content,
                               text=True, capture_output=True, check=True)
        # Gemini shows stderr when a hook prints nothing, so its copies answer with an empty object.
        assert clean.stdout.strip() == ("{}" if platform == "gemini" else ""), (script, clean.stdout)


def gemini_shells():
    """The shells Gemini CLI starts hooks with, as far as this machine has them."""
    if sys.platform != "win32":
        return [["bash", "-c"]]
    return [[shell, "-NoProfile", "-NonInteractive", "-Command"] for shell in ("powershell.exe", "pwsh.exe") if shutil.which(shell)]


def check_gemini_hooks(stage):
    """Run every generated hook as Gemini CLI does: its own command, in its shell, with the event on stdin."""
    secret = "-----BEGIN " + "PRIVATE KEY-----"
    events = ((True, "write_file", {"content": secret}), (True, "replace", {"old_string": "a", "new_string": secret}),
              (False, "write_file", {"content": "café 日本"}), (False, "replace", {"old_string": secret, "new_string": "a"}))
    for bundle in sorted((ROOT / "dist/gemini").iterdir()):
        target = stage / "with space" / bundle.name
        shutil.copytree(bundle / "scripts", target / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        entry, = json.loads((bundle / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]["AfterTool"]
        command = entry["hooks"][0]["command"].replace("${extensionPath}", str(target))
        assert not re.search(entry["matcher"], "mcp_docs_replace_text"), entry["matcher"]
        for shell in gemini_shells():
            for warns, tool, values in events:
                assert re.search(entry["matcher"], tool), (bundle.name, tool)
                event = json.dumps({"tool_name": tool, "tool_input": dict(values, file_path="app.py")}, ensure_ascii=False)
                done = subprocess.run(shell + [command], input=event.encode("utf-8"), capture_output=True, cwd=stage)
                answer = json.loads(done.stdout)  # anything else would reach the user as text
                assert done.returncode == 0 and ("systemMessage" in answer) == warns, (bundle.name, shell[0], tool, done)
                assert secret not in done.stdout.decode("utf-8")


def main():
    for plugin in PLUGINS:
        if PLUGINS[plugin][2]:
            check_hook(ROOT / plugin / "hooks/scripts/check_secrets.py", "claude")
    runs = 0
    with tempfile.TemporaryDirectory(prefix="commerce-bundles-") as work:
        stage = Path(work)
        check_gemini_hooks(stage)
        for platform in PLATFORMS:
            for plugin, (suites, resources, hooked) in PLUGINS.items():
                source = ROOT / "dist" / platform / plugin
                target = stage / platform / plugin
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
                skills = list(target.rglob("SKILL.md"))
                assert skills, source
                for skill in skills:
                    # The depth differs per host, so skills walk up to a known file.
                    found = next((p for p in skill.parents if (p / resources[0]).is_file()), None)
                    assert found == target, (skill, found)
                for resource in resources:
                    assert (target / resource).is_file(), (target, resource)
                for suite in suites:
                    subprocess.run([sys.executable, str(target / "scripts" / suite)], cwd=stage, check=True)
                    runs += 1
                if plugin == "x402-agentic-payments":
                    for name in ("package.json", "package-lock.json", "fixture.mjs", "settlement_guard.mjs"):
                        assert (target / "scripts/sdk" / name).is_file()
                for hook in target.rglob("check_secrets.py") if hooked else []:
                    check_hook(hook, platform)
                print("PASS independent bundle:", platform, plugin)
    print(runs, "independent bundle suites and the source/converted advisory hooks passed")


if __name__ == "__main__":
    main()
