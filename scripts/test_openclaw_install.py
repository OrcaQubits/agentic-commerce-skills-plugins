"""Run the native OpenClaw installer in a temporary profile (no gateway or model)."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ("scripts/test_conformance.py", "audit/source-baseline.md", "evals/scenarios.json")
PLUGINS = {
    "x402-agentic-payments": DEFAULT,
    "trusted-agent-protocol": DEFAULT,
    "commerce-agent-workflows": ("references/capabilities.json", "templates/mission-record.json", "evals/cases.json", "NOTICE.md"),
    "commerce-readiness": ("scripts/readiness_audit.py", "scripts/contract/profiles.json", "audit/README.md"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, help="Path to openclaw.mjs")
    parser.add_argument("--bundle-root", type=Path, default=ROOT / "dist/openclaw")
    parser.add_argument("--plugins", default=",".join(PLUGINS), help="Comma-separated subset, for checking an older release")
    args = parser.parse_args()
    plugins = {name: PLUGINS[name] for name in args.plugins.split(",")}
    with tempfile.TemporaryDirectory(prefix="commerce-openclaw-install-") as temporary:
        profile = Path(temporary)
        env = {**os.environ, "OPENCLAW_STATE_DIR": str(profile),
               "OPENCLAW_CONFIG_PATH": str(profile / "openclaw.json"), "NO_COLOR": "1"}

        def run(*command):
            result = subprocess.run(["node", args.cli, *command], cwd=profile, env=env,
                                    capture_output=True, text=True, encoding="utf-8", timeout=180)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            return result.stdout

        for plugin in plugins:
            # Explicitly trust these reviewed repository bundles in the isolated
            # CI profile; the native CLI otherwise cancels non-interactive installs.
            print(run("plugins", "install", str((args.bundle_root / plugin).resolve()),
                      "--force", "--accept-capabilities"), flush=True)
        installed = json.loads(run("plugins", "list", "--json"))
        entries = installed["plugins"] if isinstance(installed, dict) else installed
        for plugin in plugins:
            entry = next(item for item in entries if item["id"] == plugin)
            assert entry.get("status") != "error", entry
            assert entry.get("enabled") is not False, entry
        inventory = json.loads(run("skills", "list", "--json"))
        skills = inventory["skills"] if isinstance(inventory, dict) else inventory
        expected = {path.parent.name for plugin in plugins
                    for path in (args.bundle_root / plugin / "skills").glob("*/SKILL.md")}
        found = {skill["name"] for skill in skills}
        assert expected <= found, (expected - found)
        for plugin, resources in plugins.items():
            depth = len(Path(resources[0]).parts)
            roots = [path.parents[depth - 1] for path in profile.rglob(resources[0]) if path.parents[depth - 1].name == plugin]
            assert roots, f"Installed {plugin} lost its resources"
            for root in roots:
                for resource in resources:
                    assert (root / resource).is_file(), (root, resource)
        print(f"PASS native OpenClaw installs: {len(plugins)} plugins, {len(expected)} skills, resources retained")


if __name__ == "__main__":
    main()
