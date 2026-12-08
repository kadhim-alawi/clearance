"""Agent host hooks: payload parsing, mode inference and responses.

Claude Code calls a PreToolUse hook before each edit tool. A hook that prints
a `deny` permission decision with a reason blocks the call, and the agent reads
the reason. CLEAR prints nothing: silence on the common path is a design rule,
because every injected line is paid for on every later turn.
"""
from __future__ import annotations

import re

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

# A line that defines or exports something other files can depend on.
SIGNATURE = re.compile(
    r"^\s*(?:"
    r"(?:async\s+)?def\s+\w+|class\s+\w+"                                   # Python
    r"|export\s+|(?:async\s+)?function\*?\s+\w+|interface\s+\w+|type\s+\w+\s*="  # JS / TS
    r"|(?:pub(?:\([^)]*\))?\s+)(?:async\s+)?(?:fn|struct|enum|trait|type)\s+\w+"  # Rust
    r"|func\s+(?:\([^)]*\)\s*)?[A-Z]\w*"                                    # exported Go
    r")")


def file_path_of(tool_name: str, tool_input: dict) -> str | None:
    if not isinstance(tool_input, dict):
        return None
    p = tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path")
    return p if isinstance(p, str) and p else None


def _pairs(tool_name: str, tool_input: dict) -> list[tuple[str, str]]:
    if tool_name == "MultiEdit":
        return [(e.get("old_string", ""), e.get("new_string", ""))
                for e in tool_input.get("edits", []) if isinstance(e, dict)]
    if tool_name == "Edit":
        return [(tool_input.get("old_string", ""), tool_input.get("new_string", ""))]
    return []


def infer_mode(tool_name: str, tool_input: dict) -> str:
    """'interface' when an edit removes or rewrites a definition line, else 'edit'.

    A heuristic, and labelled as one: it looks only at the text of the edit.
    A flight plan can always declare interface mode explicitly.
    """
    for old, new in _pairs(tool_name, tool_input or {}):
        new_lines = {ln.strip() for ln in (new or "").splitlines()}
        for ln in (old or "").splitlines():
            if SIGNATURE.match(ln) and ln.strip() not in new_lines:
                return "interface"
    return "edit"


def pre_tool_use_response(decision: dict) -> dict | None:
    """The JSON a PreToolUse hook prints, or None to stay silent and allow."""
    if decision.get("allowed"):
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": decision.get("reason") or f"{decision.get('verdict')} {decision.get('path')}",
        }
    }


def session_start_context(info: dict) -> dict:
    text = (f"Clearance is coordinating agents in this repository. You are {info.get('agent')}. "
            "Edits to files other agents hold, or to files coupled to them, may be held with a reason. "
            "If held, work elsewhere, or stop and tell the user you are waiting; do not retry in a loop. "
            "If advised, re-read the coupled file, then retry. "
            "Your claims protect other agents from your unfinished work: keep them until your whole task "
            "is done, callers of anything you changed included, and commit your work before the session "
            "ends. Do not release claims early.")
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}


HOOK_SETTINGS = {
    "SessionStart": [{"hooks": [{"type": "command", "command": "clearance hook session-start", "timeout": 5}]}],
    "PreToolUse": [{"matcher": "Edit|Write|MultiEdit|NotebookEdit",
                    "hooks": [{"type": "command", "command": "clearance hook pre-tool-use", "timeout": 5}]}],
    "PostToolUse": [{"matcher": "Edit|Write|MultiEdit|NotebookEdit",
                     "hooks": [{"type": "command", "command": "clearance hook post-tool-use", "timeout": 5}]}],
    "SessionEnd": [{"hooks": [{"type": "command", "command": "clearance hook session-end", "timeout": 5}]}],
}


def merge_hook_settings(existing: dict) -> dict:
    """Add Clearance's hooks to a settings object without disturbing anything else."""
    out = dict(existing or {})
    hooks = dict(out.get("hooks") or {})
    for event, entries in HOOK_SETTINGS.items():
        current = list(hooks.get(event) or [])
        current = [e for e in current
                   if not any("clearance hook" in (h.get("command") or "") for h in e.get("hooks", []))]
        hooks[event] = current + entries
        out["hooks"] = hooks
    return out
