"""Catch missing marketplace entries, stale counts, and broken skill or resource references."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from convert import RESOURCE_DIRS, RESOURCE_FILES, resource_files  # noqa: E402
from sync_shared_modules import differing  # noqa: E402

RESOURCE = re.compile(r"`((?:" + "|".join(RESOURCE_DIRS) + r")/[A-Za-z0-9_./-]+\.[a-z]+)`")
# Plugins whose skills find resources from the plugin root on every platform.
ROOTED = ("commerce-agent-workflows", "commerce-readiness")
PLATFORMS = ("gemini", "antigravity", "codex", "openclaw", "cursor")


def resource_errors(name):
    """Files that skills, agents and references name must ship in every bundle."""
    plugin, found = ROOT / name, []
    documents = [p for folder in ("skills", "agents", "references", "audit") for p in (plugin / folder).rglob("*.md")]
    named = {path for d in documents for path in RESOURCE.findall(d.read_text(encoding="utf-8"))}
    shipped = [p.relative_to(plugin) for folder in RESOURCE_DIRS for p in resource_files(plugin, folder)] + [Path(f) for f in RESOURCE_FILES if (plugin / f).is_file()]
    for path in sorted(named):
        if not (plugin / path).is_file():
            found.append("{}: named resource is missing: {}".format(name, path))
    for platform in PLATFORMS:
        bundle = ROOT / "dist" / platform / name
        for path in shipped:
            if not (bundle / path).is_file() or (bundle / path).read_bytes() != (plugin / path).read_bytes():
                found.append("dist/{}/{}: resource missing or stale: {}".format(platform, name, path.as_posix()))
        for folder in ("references", "templates", "evals"):
            for path in (bundle / folder).rglob("*"):
                if path.is_file() and not (plugin / path.relative_to(bundle)).is_file():
                    found.append("dist/{}/{}: removed resource still shipped: {}".format(platform, name, path.relative_to(bundle).as_posix()))
    return found



def main():
    errors = []
    canonical = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))["plugins"]
    names = {p["name"] for p in canonical}
    skills = {name: {p.parent.name for p in (ROOT / name / "skills").glob("*/SKILL.md")} for name in names}
    for platform, filename in (("codex", ".agents/plugins/marketplace.json"), ("cursor", ".cursor-plugin/marketplace.json")):
        entries = json.loads((ROOT / filename).read_text(encoding="utf-8"))["plugins"]
        if {p["name"] for p in entries} != names or len(entries) != len(names):
            errors.append(filename + ": registration differs from canonical marketplace")
        for entry in entries:
            expected = ("./" if platform == "codex" else "") + "dist/" + platform + "/" + entry["name"]
            actual = entry["source"]["path"] if platform == "codex" else entry["source"]
            if actual != expected:
                errors.append(filename + ": invalid source for " + entry["name"])
    total = sum(map(len, skills.values()))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in sorted(names):
        rows = [line for line in readme.splitlines() if line.startswith("| [" + name + "](")]
        if len(rows) != 1 or "**Skills ({}):**".format(len(skills[name])) not in rows[0]:
            errors.append("README inventory missing or stale: " + name)
    ref = re.compile(r"\b(" + "|".join(re.escape(n) for n in names) + r"):([a-z0-9]+(?:-[a-z0-9]+)+)")
    for name in names:
        agents = {p.stem for p in (ROOT / name / "agents").glob("*.md")}
        skills[name] |= agents
    for name in names:
        for path in (ROOT / name).rglob("*"):
            if path.suffix not in (".md", ".py", ".json") or "node_modules" in path.parts:
                continue
            for plugin, skill in ref.findall(path.read_text(encoding="utf-8")):
                if skill not in skills[plugin]:
                    errors.append(str(path.relative_to(ROOT)) + ": unresolved " + plugin + ":" + skill)
    for source, target in differing():
        errors.append("{} differs from {}; run scripts/sync_shared_modules.py".format(target, source))
    for entry in canonical:
        manifest = json.loads((ROOT / entry["name"] / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        if manifest["version"] != entry["version"]:
            errors.append("{}: marketplace version {} differs from plugin {}".format(entry["name"], entry["version"], manifest["version"]))
    for name in ROOTED:
        errors += resource_errors(name)
    for error in sorted(set(errors)):
        print("ERROR", error)
    print("Inventory:", len(names), "plugins;", total, "skills;", len(set(errors)), "errors")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
