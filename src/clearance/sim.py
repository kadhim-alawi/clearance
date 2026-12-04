"""Scripted agents for `clearance demo` and the tests.

The simulator sends the same hook payloads a real Claude Code session sends,
either straight into the engine (headless) or over HTTP to a running daemon
(live, with the Tower view). It drives the real engine; nothing is mocked.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable

from .hooks import infer_mode

# The edits the scripted agents make. The old/new text is what an Edit tool
# call carries, so the interface-mode inference runs on realistic input.
TOKEN_EDIT = {
    "old_string": "def refresh_token(user: str, old: str, now: float | None = None) -> str:",
    "new_string": "def refresh_token(session_id: str, old: str, now: float | None = None) -> str:",
}
SESSION_EDIT = {
    "old_string": "    def renew(self, token: str) -> str:",
    "new_string": "    def renew(self, token: str, sliding: bool = True) -> str:",
}
ROUTES_EDIT = {
    "old_string": "def refresh(token: str) -> dict:",
    "new_string": "def logout(token: str) -> dict:\n    store.close(token)\n    return {}\n\n\ndef refresh(token: str) -> dict:",
}
LOGIN_EDIT = {
    "old_string": '      <button type="submit">Sign in</button>',
    "new_string": '      <label><input type="checkbox" name="remember" /> Remember me</label>\n      <button type="submit">Sign in</button>',
}

AGENTS = {
    "s-agent-1": ("agent-1", "feat/token-session-id"),
    "s-agent-2": ("agent-2", "feat/sliding-sessions"),
    "s-agent-3": ("agent-3", "feat/remember-me"),
}

# (session, action, args). Narration is printed in live and headless modes.
SCENARIO: list[tuple[str, str, dict]] = [
    ("s-agent-1", "start", {}),
    ("s-agent-1", "plan", {"text": "Change refresh_token to take a session id instead of a user", "mode": "interface"}),
    ("s-agent-1", "edit", {"path": "auth/token.py", "tool_input": TOKEN_EDIT}),
    ("s-agent-3", "start", {}),
    ("s-agent-3", "plan", {"text": "Add a remember me checkbox to the login form", "mode": "edit"}),
    ("s-agent-3", "edit", {"path": "ui/login.tsx", "tool_input": LOGIN_EDIT}),
    ("s-agent-2", "start", {}),
    ("s-agent-2", "plan", {"text": "Add sliding renewal to the session store", "mode": "edit"}),
    ("s-agent-2", "edit", {"path": "api/session.py", "tool_input": SESSION_EDIT}),
    ("s-agent-2", "traffic", {}),
    ("s-agent-2", "edit", {"path": "api/routes.py", "tool_input": ROUTES_EDIT}),
    ("s-agent-2", "edit", {"path": "api/routes.py", "tool_input": ROUTES_EDIT}),
    ("s-agent-1", "note", {"path": "auth/token.py", "text": "refresh_token now takes session_id instead of user."}),
    ("s-agent-1", "end", {}),
    ("s-agent-3", "end", {}),
    ("s-agent-2", "edit", {"path": "api/session.py", "tool_input": SESSION_EDIT}),
    ("s-agent-2", "end", {}),
]
EXPECTED_VERDICTS = ["CLEAR", "CLEAR", "HOLD", "ADVISORY", "ADVISORY", "CLEAR"]


@dataclass
class Transcript:
    lines: list[str] = field(default_factory=list)
    verdicts: list[str] = field(default_factory=list)
    echo: Callable[[str], None] | None = print

    def say(self, text: str) -> None:
        self.lines.append(text)
        if self.echo:
            self.echo(text)


class LocalClient:
    """Calls the engine in-process, the way the daemon's routes do."""

    def __init__(self, engine):
        self.engine = engine

    def start(self, sid, agent, branch):
        return self.engine.register(sid, agent, "simulated", f"worktrees/{agent}", branch)

    def plan(self, sid, text, mode):
        return self.engine.flight_plan(sid, text, mode)

    def edit(self, sid, path, tool_input):
        mode = infer_mode("Edit", tool_input)
        d = self.engine.request(sid, path, mode, None, "Edit").as_dict()
        if d["allowed"]:
            self.engine.post_edit(sid, path, "Edit")
        return d

    def traffic(self, sid):
        return self.engine.traffic(sid)

    def note(self, sid, path, text):
        return self.engine.leave_note(sid, path, text)

    def end(self, sid):
        return self.engine.end_session(sid)


class HttpClient:
    """Sends real hook payloads to a running daemon."""

    def __init__(self, url: str, token: str):
        self.url, self.token = url, token

    def _call(self, route, body, verbose=False):
        import json, urllib.request
        req = urllib.request.Request(self.url + route, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-Clearance-Token": self.token,
                                              **({"X-Clearance-Verbose": "1"} if verbose else {})})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
        return json.loads(raw) if raw else {}

    def start(self, sid, agent, branch):
        self._call("/api/register", {"session_id": sid, "agent": agent, "kind": "simulated",
                                     "worktree": f"worktrees/{agent}", "branch": branch})

    def plan(self, sid, text, mode):
        return self._call("/api/flight-plan", {"session": sid, "text": text, "mode": mode})

    def edit(self, sid, path, tool_input):
        payload = {"session_id": sid, "worktree": f"worktrees/{AGENTS[sid][0]}", "branch": AGENTS[sid][1],
                   "tool_name": "Edit", "path": path, "tool_input": {"file_path": path, **tool_input}}
        out = self._call("/hooks/pre-tool-use", payload, verbose=True)
        d = out["clearance"]
        if d["allowed"]:
            self._call("/hooks/post-tool-use", payload)
        else:
            assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
        return {**d, "path": path}

    def traffic(self, sid):
        return self._call("/api/traffic", {"session": sid})

    def note(self, sid, path, text):
        return self._call("/api/note", {"session": sid, "path": path, "text": text})

    def end(self, sid):
        return self._call("/hooks/session-end", {"session_id": sid})


def run_scenario(client, transcript: Transcript | None = None, delay: float = 0.0) -> Transcript:
    t = transcript or Transcript()
    last_verdict: dict[str, str] = {}
    for sid, action, args in SCENARIO:
        agent, branch = AGENTS[sid]
        if action == "start":
            client.start(sid, agent, branch)
            t.say(f"{agent:8} takes off on {branch}")
        elif action == "plan":
            client.plan(sid, args["text"], args["mode"])
            t.say(f"{agent:8} files a flight plan ({args['mode']}): {args['text']}")
        elif action == "edit":
            d = client.edit(sid, args["path"], args["tool_input"])
            verdict = d["verdict"]
            if verdict == "ADVISORY" and d["allowed"]:
                shown = "ADVISORY, acknowledged on retry: edit proceeds"
            elif verdict == "CLEAR" and d["allowed"]:
                shown = "CLEAR: edit proceeds"
            else:
                shown = f"{verdict}: edit blocked"
            t.verdicts.append(verdict)
            t.say(f"{agent:8} edits {args['path']:16} -> {shown}")
            if d.get("reason"):
                for line in d["reason"].splitlines()[1:]:
                    t.say(f"{'':12}| {line}")
            last_verdict[sid] = verdict
        elif action == "traffic":
            rows = client.traffic(sid)
            t.say(f"{agent:8} asks for traffic: {len(rows)} claim(s) near its files")
        elif action == "note":
            client.note(sid, args["path"], args["text"])
            t.say(f"{agent:8} leaves a note on {args['path']}")
        elif action == "end":
            client.end(sid)
            t.say(f"{agent:8} lands; its claims are released")
        if delay:
            time.sleep(delay)
    return t


def summary(t: Transcript) -> dict:
    counts = {v: t.verdicts.count(v) for v in ("CLEAR", "ADVISORY", "HOLD")}
    return {"verdicts": t.verdicts, "counts": counts, "expected": EXPECTED_VERDICTS,
            "matches_expected": t.verdicts == EXPECTED_VERDICTS}


def dumps(t: Transcript) -> str:
    return json.dumps(summary(t), indent=2)
