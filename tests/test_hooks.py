from clearance.hooks import (HOOK_SETTINGS, infer_mode, merge_hook_settings, pre_tool_use_response,
                             session_start_context)
from clearance.mcp_server import INSTRUCTIONS, TOOLS


def test_mode_inference():
    assert infer_mode("Edit", {"old_string": "def f(a):", "new_string": "def f(a, b):"}) == "interface"
    assert infer_mode("Edit", {"old_string": "    x = 1", "new_string": "    x = 2"}) == "edit"
    assert infer_mode("Edit", {"old_string": "def f(a):\n    x = 1", "new_string": "def f(a):\n    x = 2"}) == "edit"
    assert infer_mode("MultiEdit", {"edits": [{"old_string": "export function g() {", "new_string": "export function h() {"}]}) == "interface"
    assert infer_mode("Write", {"content": "anything"}) == "edit"
    assert infer_mode("Edit", {"old_string": "pub fn plan(x: u8)", "new_string": "pub fn plan(x: u16)"}) == "interface"


def test_deny_shape_and_silence():
    out = pre_tool_use_response({"allowed": False, "verdict": "HOLD", "path": "a", "reason": "HOLD a\nwhy"})
    assert out == {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": "HOLD a\nwhy"}}
    assert pre_tool_use_response({"allowed": True, "verdict": "CLEAR"}) is None


def test_settings_merge_is_idempotent_and_keeps_other_hooks():
    mine = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "lint"}]}]},
            "model": "x"}
    once = merge_hook_settings(mine)
    twice = merge_hook_settings(once)
    assert once == twice and once["model"] == "x"
    assert once["hooks"]["PreToolUse"][0]["matcher"] == "Bash"
    assert len(once["hooks"]["PreToolUse"]) == 1 + len(HOOK_SETTINGS["PreToolUse"])


def test_agents_are_told_to_keep_claims_and_commit():
    # A live run showed an agent releasing right after an interface change, before callers were
    # updated, which let a second agent break it silently. Every text an agent reads says not to.
    ctx = session_start_context({"agent": "agent-1"})["hookSpecificOutput"]["additionalContext"]
    release = next(t for t in TOOLS if t["name"] == "release")["description"]
    for text in (ctx, release, INSTRUCTIONS):
        assert "callers" in text and "commit" in text


def test_agents_are_told_not_to_poll_after_a_hold():
    # Live run 2: a held agent called request_clearance again and again. Every text it reads says not to.
    from clearance.engine import render_reason
    hold = render_reason({"verdict": "HOLD", "path": "api/session.py", "nearby": []})
    ctx = session_start_context({"agent": "agent-2"})["hookSpecificOutput"]["additionalContext"]
    req = next(t for t in TOOLS if t["name"] == "request_clearance")["description"]
    for text in (hold, ctx, INSTRUCTIONS, req):
        assert "loop" in text
