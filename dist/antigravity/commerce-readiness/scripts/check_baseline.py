#!/usr/bin/env python3
"""Compare the bundled checkout baseline with the official schemas.

    python check_baseline.py              the reviewed version
    python check_baseline.py --latest     the version the protocol now publishes

For maintainers. Reads public schema files and changes nothing. Exit codes: 0 the
required fields and statuses match, 1 they differ, 2 a schema could not be read.
"""
import argparse
import json
import sys
from urllib.error import URLError

from official_sources import HERE, current_version, load, read


def differences(expected, schema):
    """What the official schema requires or defines that the baseline does not, and the reverse."""
    node = schema
    for part in expected["pointer"].split("/")[1:]:
        node = node[part]
    live = {"required": set(node["required"]), "status": set(node["properties"]["status"]["enum"])}
    return ["{}: {} {}".format(kind, verb, ", ".join(sorted(names))) for kind in live for verb, names in (
        ("add", live[kind] - set(expected[kind])), ("remove", set(expected[kind]) - live[kind])) if names]


def main(argv=None, reader=read):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--latest", action="store_true")
    args = ap.parse_args(argv)
    protocols = json.loads((HERE / "contract/protocols.json").read_text(encoding="utf-8"))
    sources, code = {s["topic"]: s for s in load()["sources"]}, 0
    for topic in ("acp", "ucp"):
        expected = protocols[topic]["checkout"]
        try:
            version = current_version(sources[topic]["detect"], reader) if args.latest else expected["version"]
            found = differences(expected, json.loads(reader(expected["schema_url"].format(version=version))[1]))
        except (URLError, OSError, ValueError, KeyError) as e:
            print("{}: not compared ({})".format(topic, e))
            code = code or 2
            continue
        print("{} {}: {}".format(topic, version, "; ".join(found) or "matches"))
        code = 1 if found else code
    return code


if __name__ == "__main__":
    sys.exit(main())
