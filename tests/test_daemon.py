"""The daemon over real HTTP, the hook client in a real git worktree, and the MCP bridge."""
import io
import json
import subprocess

from clearance import hookclient
from clearance.mcp_server import Bridge, handle
from clearance.sim import EXPECTED_VERDICTS, HttpClient, run_scenario, Transcript


def test_write_routes_need_the_token(live):
    code, body = live.post("/api/check", {"session": "x", "path": "api/routes.py"}, token="")
    assert code == 401
    code, _ = live.post("/api/check", {"session": "x", "path": "api/routes.py"}, token="wrong")
    assert code == 401
    code, body = live.get("/api/health")
    assert code == 200 and body["relate"] == "1.5.0"


def test_console_is_read_only(live):
    code, body = live.post("/api/cypher", {"query": "MATCH (f:File) RETURN count(f) AS n"})
    assert code == 200 and body["rows"] == [{"n": 13}]
    for q in ("CREATE (:X)", "MATCH (f:File) DETACH DELETE f", "MATCH (f:File) SET f.x = 1"):
        code, body = live.post("/api/cypher", {"query": q})
        assert code == 403
    # A string that merely contains a keyword is not a write.
    code, body = live.post("/api/cypher", {"query": "RETURN 'CREATE' AS word"})
    assert code == 200 and body["rows"] == [{"word": "CREATE"}]


def test_input_validation(live):
    import urllib.request
    req = urllib.request.Request(live.url + "/api/check", data=b"{not json", method="POST",
                                 headers={"X-Clearance-Token": live.token})
    try:
        urllib.request.urlopen(req, timeout=5)
        raise AssertionError("expected 400")
    except urllib.error.HTTPError as e:
        assert e.code == 400
    code, body = live.post("/hooks/pre-tool-use", {"session_id": "s", "tool_name": "Edit", "path": "../../etc/passwd"})
    assert code == 200 and body == {}
    code, body = live.post("/hooks/pre-tool-use", {"session_id": "s", "tool_name": "Bash", "path": "api/routes.py"})
    assert code == 200 and body == {}  # unknown tools are ignored
    code, _ = live.get("/api/health")
    assert code == 200  # still up


def test_scenario_over_http_matches_headless(live):
    t = run_scenario(HttpClient(live.url, live.token), Transcript(echo=None))
    assert t.verdicts == EXPECTED_VERDICTS


def test_hook_client_in_two_real_worktrees(live, tmp_path):
    """Two worktrees of one repository map the same file to the same node, and the second is held."""
    wt_a, wt_b = tmp_path / "wt-a", tmp_path / "wt-b"
    for wt, br in ((wt_a, "a"), (wt_b, "b")):
        subprocess.run(["git", "worktree", "add", "-q", "-b", br, str(wt)], cwd=live.root, check=True)

    def hook(event, payload):
        out = io.StringIO()
        hookclient.run(event, stdin=io.StringIO(json.dumps(payload)), stdout=out, stderr=io.StringIO())
        return json.loads(out.getvalue()) if out.getvalue() else None

    edit_a = {"session_id": "claude-a", "cwd": str(wt_a), "tool_name": "Edit",
              "tool_input": {"file_path": str(wt_a / "auth/token.py"),
                             "old_string": "def refresh_token(user: str, old: str, now: float | None = None) -> str:",
                             "new_string": "def refresh_token(session_id: str, old: str, now: float | None = None) -> str:"}}
    hook("session-start", {"session_id": "claude-a", "cwd": str(wt_a)})
    assert hook("pre-tool-use", edit_a) is None  # CLEAR is silent
    edit_b = {"session_id": "claude-b", "cwd": str(wt_b), "tool_name": "Edit",
              "tool_input": {"file_path": str(wt_b / "api/session.py"), "old_string": "x = 1", "new_string": "x = 2"}}
    out = hook("pre-tool-use", edit_b)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.startswith("HOLD api/session.py") and "api/session.py imports auth/token.py" in reason
    code, snap = live.get("/api/snapshot")
    sessions = {s["id"]: s for s in snap["sessions"]}
    assert sessions["claude-a"]["branch"] == "a" and sessions["claude-b"]["branch"] == "b"
    assert sessions["claude-a"]["worktree"].endswith("wt-a")


def test_hook_client_fails_open_without_a_daemon(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    err = io.StringIO()
    out = io.StringIO()
    code = hookclient.run("pre-tool-use", stdin=io.StringIO(json.dumps(
        {"cwd": str(tmp_path / "r"), "tool_name": "Edit", "tool_input": {"file_path": str(tmp_path / "r" / "a.py")}})),
        stdout=out, stderr=err)
    assert code == 0 and out.getvalue() == "" and "daemon not running" in err.getvalue()


def test_mcp_bridge(live):
    b = Bridge(str(live.root))
    init = handle(b, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["serverInfo"]["name"] == "clearance"
    tools = handle(b, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert [t["name"] for t in tools] == ["file_flight_plan", "request_clearance", "traffic", "radius", "release", "leave_note"]
    assert handle(b, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    def call(name, args):
        r = handle(b, {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": name, "arguments": args}})
        return r["result"]["content"][0]["text"], r["result"]["isError"]

    text, err = call("file_flight_plan", {"intent": "change the refresh token signature", "mode": "interface"})
    assert not err and "auth/token.py" in text
    text, err = call("request_clearance", {"path": "auth/token.py", "mode": "interface"})
    assert text.startswith("CLEAR auth/token.py")
    text, _ = call("radius", {"path": "auth/token.py"})
    assert "api/session.py (1 hop(s): imports)" in text
    # A second MCP client in another session is held, with the path.
    b2 = Bridge(str(live.root))
    b2._session = "other-mcp"
    r = handle(b2, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "request_clearance", "arguments": {"path": "api/session.py"}}})
    assert r["result"]["content"][0]["text"].startswith("HOLD api/session.py")
    text, _ = call("release", {})
    assert "Released 1 claim" in text
    unknown = handle(b, {"jsonrpc": "2.0", "id": 4, "method": "nope"})
    assert unknown["error"]["code"] == -32601


def test_reindex_honours_the_history_window(live):
    # `clearance init --since ...` hands off to the running daemon; the window must survive the hop.
    code, body = live.post("/api/reindex", {"since": "1 day ago"})
    assert code == 200 and body["commits"] == 0  # the sample's history is dated 2025-11
    code, body = live.post("/api/reindex", {"since": ""})
    assert code == 200 and body["commits"] > 30


def test_mcp_request_without_mode_uses_the_flight_plan_mode(live):
    # Live run 2: agent A filed an interface flight plan, then called request_clearance with no
    # mode. The bridge sends "edit", and the engine raises it to the flight plan's "interface".
    def call(bridge, name, args):
        r = handle(bridge, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        return r["result"]["content"][0]["text"]

    a = Bridge(str(live.root)); a._session = "plan-a"
    call(a, "file_flight_plan", {"intent": "Change refresh_token to take a session id instead of a user", "mode": "interface"})
    assert call(a, "request_clearance", {"path": "auth/token.py"}).startswith("CLEAR auth/token.py")
    code, out = live.post("/api/cypher", {"query": "MATCH (c:Active {file: 'auth/token.py'}) RETURN c.mode AS mode"})
    assert code == 200 and out["rows"] == [{"mode": "interface"}]

    # Agent B is held with agent A's intent, and the reason tells it not to retry in a loop.
    b = Bridge(str(live.root)); b._session = "plan-b"
    text = call(b, "request_clearance", {"path": "api/session.py"})
    assert text.startswith("HOLD api/session.py")
    assert "Their intent (interface change): Change refresh_token to take a session id" in text
    assert "Do not retry in a loop" in text and len(text) < 600
