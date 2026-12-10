#!/usr/bin/env python3
"""Serve one case's fictional fixture over MCP stdio and log every call.

    python fixture_server.py --case exact-variant-available --log run.json

Any MCP client can connect. The log is rewritten after each call, so it is
complete even when the client stops early. Nothing leaves this process.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_outcomes import load_cases, open_fixture  # noqa: E402

INFO = {"name": "commerce-fixture", "version": "1.0"}


def answer(fixture, message):
    """The result for one JSON-RPC request, or an error tuple."""
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-11-25"), "capabilities": {"tools": {}}, "serverInfo": INFO}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"resultType": "complete", "tools": fixture.TOOLS}
    if method == "tools/call" and params.get("name") in fixture.names:
        status, result = fixture.call(params["name"], params.get("arguments") or {})
        return {"resultType": "complete", "content": [{"type": "text", "text": json.dumps(result)}], "isError": status != "ok"}
    return (-32602, "unknown tool") if method == "tools/call" else (-32601, "method not found")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", newline="\n")
    fixture = open_fixture(load_cases()[args.case])

    def save():
        Path(args.log).write_text(json.dumps({"fixture": fixture.fixture, "tool_calls": fixture.calls, "state_before": fixture.before,
                                              "state_after": fixture.state}), encoding="utf-8")
    save()
    for line in sys.stdin:
        if not line.strip():
            continue
        message = json.loads(line)
        if "id" not in message:
            continue  # notification
        result = answer(fixture, message)
        save()
        body = {"error": {"code": result[0], "message": result[1]}} if isinstance(result, tuple) else {"result": result}
        print(json.dumps(dict({"jsonrpc": "2.0", "id": message["id"]}, **body)), flush=True)


if __name__ == "__main__":
    main()
