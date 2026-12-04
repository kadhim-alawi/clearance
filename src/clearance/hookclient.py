"""`clearance hook <event>`: the command an agent host runs on each hook.

Reads the host's JSON payload on stdin, maps the file to a repo-relative path
from inside the agent's own worktree, asks the daemon, and prints the daemon's
answer. It imports only the standard library so it starts fast, and it fails
open: if the daemon is down or slow, the edit proceeds and a warning goes to
stderr.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

from .hooks import EDIT_TOOLS, file_path_of
from .paths import branch_of, find_repo, rel_path

TIMEOUT_S = 4


def _trim(value, limit: int = 20_000):
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, list):
        return [_trim(v, limit) for v in value[:50]]
    if isinstance(value, dict):
        return {k: _trim(v, limit) for k, v in value.items()
                if k in ("file_path", "notebook_path", "old_string", "new_string", "edits")}
    return value


def post(url: str, token: str, body: dict, timeout: float = TIMEOUT_S) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Clearance-Token": token})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def run(event: str, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr) -> int:
    try:
        payload = json.loads(stdin.read() or "{}")
    except ValueError:
        return 0
    cwd = payload.get("cwd") or "."
    try:
        repo = find_repo(cwd)
    except (RuntimeError, OSError):
        return 0  # not a git repository: nothing to coordinate
    info = repo.daemon_info()
    if not info:
        print("clearance: daemon not running; edit allowed. Start it with: clearance up", file=stderr)
        return 0
    body = {
        "session_id": payload.get("session_id"),
        "cwd": cwd,
        "worktree": str(repo.toplevel),
        "branch": branch_of(repo.toplevel),
        "tool_name": payload.get("tool_name", ""),
        "agent_kind": "claude-code",
    }
    if event in ("pre-tool-use", "post-tool-use"):
        tool = payload.get("tool_name", "")
        if tool not in EDIT_TOOLS:
            return 0
        fp = file_path_of(tool, payload.get("tool_input") or {})
        mapped = rel_path(fp, cwd) if fp else None
        if not mapped or mapped[1].common_dir != repo.common_dir:
            return 0
        body["path"] = mapped[0]
        body["tool_input"] = _trim(payload.get("tool_input") or {})
    try:
        answer = post(f"{info['url']}/hooks/{event}", info["token"], body)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        print(f"clearance: daemon unreachable ({e}); edit allowed. Check with: clearance doctor", file=stderr)
        return 0
    if answer:
        stdout.write(json.dumps(answer))
        stdout.flush()
    return 0
