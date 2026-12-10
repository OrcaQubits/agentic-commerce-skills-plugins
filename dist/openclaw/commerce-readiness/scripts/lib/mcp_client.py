"""Read an MCP endpoint's declared tools without calling one.

Sends a 2026-07-28 request first, then a bare tools/list for older servers that
answer it without a handshake. It never opens a session: a server that needs
initialize or authorization is reported as blocked on that prerequisite.
"""
import json

VERSION = "2026-07-28"
MAX_PAGES = 5


class ToolList:
    """state: listed | refused | handshake | no-method | invalid | unreachable | not-mcp"""

    def __init__(self, state, response, tools=(), complete=True, detail=""):
        self.state, self.response, self.tools = state, response, list(tools)
        self.complete, self.detail = complete, detail


def parse_message(resp):
    """The JSON-RPC response in a JSON or event-stream body, or None."""
    body = resp["body"]
    if "text/event-stream" in resp["headers"].get("content-type", ""):
        candidates = ["\n".join(line[5:].lstrip() for line in event.splitlines() if line.startswith("data:"))
                      for event in body.replace("\r\n", "\n").split("\n\n")]
    else:
        candidates = [body]
    for text in candidates:
        try:
            message = json.loads(text)
        except (ValueError, RecursionError):
            continue
        if isinstance(message, dict) and message.get("jsonrpc") == "2.0" and ("result" in message or "error" in message):
            return message
    return None


def _request(ctx, url, modern, cursor):
    params = {"cursor": cursor} if cursor else {}
    headers = {"Accept": "application/json, text/event-stream"}
    if modern:
        headers.update({"MCP-Protocol-Version": VERSION, "Mcp-Method": "tools/list"})
        params["_meta"] = {"io.modelcontextprotocol/protocolVersion": VERSION,
                           "io.modelcontextprotocol/clientInfo": {"name": "commerce-readiness", "version": "2.0.0"},
                           "io.modelcontextprotocol/clientCapabilities": {}}
    return ctx.fetch(url, method="POST", headers=headers, body=json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": params}))


def _valid_tools(result):
    tools = result.get("tools") if isinstance(result, dict) else None
    if not isinstance(tools, list):
        return None, "result.tools is not a list"
    bad = [t for t in tools if not (isinstance(t, dict) and isinstance(t.get("name"), str) and t["name"]
                                    and isinstance(t.get("inputSchema"), dict))]
    return (None, "{} tool declaration(s) lack a name or inputSchema".format(len(bad))) if bad else (tools, "")


def list_tools(ctx, url):
    outcome = None
    for modern in (True, False):
        attempt = _classify(_request(ctx, url, modern, None))
        if outcome is None or attempt.state != "not-mcp":
            outcome = attempt
        if outcome.state in ("listed", "invalid", "refused", "unreachable"):
            break
    pages = 1
    while outcome.state == "listed" and not outcome.complete and pages < MAX_PAGES:
        page = _classify(_request(ctx, url, modern, outcome.detail))
        if page.state != "listed":
            return ToolList("listed", outcome.response, outcome.tools, False, "a later page could not be read")
        outcome = ToolList("listed", outcome.response, outcome.tools + page.tools, page.complete, page.detail)
        pages += 1
    return outcome


def _classify(resp):
    if resp["status"] == 0 or resp["status"] >= 500:
        return ToolList("unreachable", resp, detail=resp["error"] or "HTTP {}".format(resp["status"]))
    if resp["status"] in (401, 403):
        return ToolList("refused", resp, detail="HTTP {}".format(resp["status"]))
    message = parse_message(resp)
    if message is None:
        return ToolList("not-mcp", resp, detail="HTTP {} without a JSON-RPC response".format(resp["status"]))
    if "error" in message:
        error = message["error"] if isinstance(message["error"], dict) else {}
        state = "no-method" if error.get("code") == -32601 else "handshake"
        return ToolList(state, resp, detail="JSON-RPC error {}: {}".format(error.get("code"), str(error.get("message"))[:120]))
    tools, problem = _valid_tools(message["result"])
    if tools is None:
        return ToolList("invalid", resp, detail=problem)
    cursor = message["result"].get("nextCursor")
    return ToolList("listed", resp, tools, not cursor, cursor or "")
