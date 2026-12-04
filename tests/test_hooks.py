from clearance.hooks import HOOK_SETTINGS, infer_mode, merge_hook_settings, pre_tool_use_response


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
