#!/usr/bin/env python3
"""Give the current official documentation links, and report what has changed.

    python official_sources.py list pap ucp     links to fetch before writing code
    python official_sources.py check pap ucp    compare live versions with the reviewed ones
    python official_sources.py check --json     every source, for automation

`check` reads public version pages only. Exit codes: 0 current, 1 a source has a
different version, 2 a version could not be read. A difference means: read the
change log and the live specification; do not rely on a bundled summary or check.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
LOCATIONS = (HERE / "contract/sources.json", HERE.parent / "references/sources.json")


def load():
    path = next(p for p in LOCATIONS if p.is_file())
    return json.loads(path.read_text(encoding="utf-8"))


def select(document, topics):
    """A topic also selects its extensions: pap includes pap-operations."""
    known = [s["topic"] for s in document["sources"]]
    unknown = [t for t in topics if t not in known]
    if unknown:
        raise ValueError("unknown topics: {}; known: {}".format(", ".join(unknown), ", ".join(known)))
    return [s for s in document["sources"] if not topics or s["topic"] in topics or s["topic"].split("-")[0] in topics]


def read(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; commerce-docs-check)"})
    with urlopen(request, timeout=20) as response:
        return response.geturl(), response.read(2 * 1024 * 1024).decode("utf-8", "replace")


def current_version(detect, reader=read):
    """Newest version the official page names."""
    final, body = reader(detect["url"])
    found = re.findall(detect["pattern"], final if detect["in"] == "url" else body)
    if not found:
        raise ValueError("no version found at " + detect["url"])
    return max(found, key=lambda v: [int(n) for n in re.findall(r"\d+", v)])


def check(sources, reader=read):
    rows = []
    for source in sources:
        row = {"topic": source["topic"], "title": source["title"], "reviewed": source["reviewed"], "current": None,
               "read": source["latest"], "changes": source["changes"]}
        if not source["detect"]:
            row["state"] = "not-detectable"
        else:
            try:
                row["current"] = current_version(source["detect"], reader)
                row["state"] = "current" if row["current"] == source["reviewed"] else "changed"
            except (URLError, OSError, ValueError) as e:
                row["state"], row["error"] = "unreadable", str(e)[:200]
        rows.append(row)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("list", "check"))
    ap.add_argument("topics", nargs="*")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    document = load()
    try:
        sources = select(document, args.topics)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    rows = check(sources) if args.command == "check" else [
        {"topic": s["topic"], "title": s["title"], "read": s["latest"], "changes": s["changes"], "state": "listed"} for s in sources]
    if args.json:
        print(json.dumps({"reviewed_at": document["reviewed_at"], "sources": rows}, indent=2))
    for row in [] if args.json else rows:
        note = {"current": "current version {} was reviewed".format(row.get("current")),
                "changed": "CHANGED: reviewed {}, now {}. Read the changes before using bundled checks or summaries".format(
                    row.get("reviewed"), row.get("current")),
                "unreadable": "version not read: {}".format(row.get("error")),
                "not-detectable": "no version page; read the source"}.get(row["state"])
        print("{} ({}){}".format(row["title"], row["topic"], ": " + note if note else ""))
        for url in row["read"]:
            print("  read     " + url)
        if row["changes"]:
            print("  changes  " + row["changes"])
    states = {r["state"] for r in rows}
    return 1 if "changed" in states else 2 if "unreadable" in states else 0


if __name__ == "__main__":
    sys.exit(main())
