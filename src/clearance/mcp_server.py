"""`clearance mcp`: the six Clearance tools for any MCP host, over stdio.

A small, dependency-free JSON-RPC server: each host starts its own copy, and
every copy forwards to the one daemon that owns the store. The session is the
host's hook session in the same worktree when there is one, so a Claude Code
session that uses both hooks and MCP is one session in the graph.

MCP is cooperative coordination: the agent must ask. Claude Code hooks are
the enforced path.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

from . import __version__
from .hookclient import post
from .paths import find_repo, rel_path

INSTRUCTIONS = """Clearance coordinates coding agents that share this repository.
Before editing a file, call request_clearance with its path. CLEAR: go ahead.
ADVISORY: another agent works on coupled code; read the path, re-read that file, then call again to proceed.
HOLD: do not edit. Do not call again in a loop: the claim lasts until the other agent finishes.
Work on another file (call traffic), or stop and tell the user you are waiting.
Call file_flight_plan once with your task first; its mode applies to every request that gives none.
Keep your claims until your whole task is done, callers of anything you changed included, and commit
your work before the session ends. Releasing early exposes your half-done change to other agents;
ending the session releases every claim."""

MODE = {"type": "string", "enum": ["edit", "interface"],
        "description": "interface if you change a signature, rename or delete something other files use"}
TOOLS = [
    {"name": "file_flight_plan",
     "description": "Declare your task in one sentence. Returns the files it likely touches, their coupled neighbours, and other agents' claims nearby.",
     "inputSchema": {"type": "object", "properties": {
         "intent": {"type": "string"}, "paths": {"type": "array", "items": {"type": "string"}}, "mode": MODE},
         "required": ["intent"]}},
    {"name": "request_clearance",
     "description": ("Ask before editing a file. Returns CLEAR, ADVISORY or HOLD with the graph path as the reason, "
                     "and claims the file when clear. Without a mode, your flight plan's mode applies. "
                     "After a HOLD, do not call again in a loop: the claim lasts until the other agent finishes."),
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "mode": MODE}, "required": ["path"]}},
    {"name": "traffic",
     "description": "Other agents' claims near the files you hold, nearest first.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "radius",
     "description": "Files coupled to a file by imports or shared git history, with the evidence for each hop.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "hops": {"type": "integer", "minimum": 1, "maximum": 3}},
                     "required": ["path"]}},
    {"name": "release",
     "description": ("Release your claims on some files, or on all of them. Call this only when your whole "
                     "task is finished, callers of anything you changed included, and your work is committed. "
                     "Releasing early lets other agents edit coupled code against your half-done change. "
                     "Ending the session releases every claim, so you rarely need this tool."),
     "inputSchema": {"type": "object", "properties": {"paths": {"type": "array", "items": {"type": "string"}}}}},
    {"name": "leave_note",
     "description": "Leave a short note on a file for the next agent that works near it.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
                     "required": ["path", "text"]}},
]


class Bridge:
    def __init__(self, cwd: str | None = None):
        self.cwd = cwd or os.getcwd()
        self.repo = find_repo(self.cwd)
        self._session: str | None = os.environ.get("CLEARANCE_SESSION")

    def _daemon(self) -> dict:
        info = self.repo.daemon_info()
        if not info:
            raise RuntimeError("the Clearance daemon is not running; start it with `clearance up`")
        return info

    def call(self, route: str, body: dict) -> Any:
        info = self._daemon()
        return post(info["url"] + route, info["token"], body, timeout=10)

    def get(self, route: str) -> Any:
        info = self._daemon()
        req = urllib.request.Request(info["url"] + route, headers={"X-Clearance-Token": info["token"]})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def session(self) -> str:
        if not self._session:
            out = self.call("/api/session", {"worktree": str(self.repo.toplevel), "cwd": self.cwd, "kind": "mcp"})
            self._session = out["session"]
        return self._session

    def path(self, p: str) -> str:
        mapped = rel_path(p, str(self.repo.toplevel))
        if not mapped:
            raise ValueError(f"{p} is not inside this repository")
        return mapped[0]

    # -- tools -------------------------------------------------------------
    def tool(self, name: str, args: dict) -> str:
        s = self.session()
        if name == "file_flight_plan":
            out = self.call("/api/flight-plan", {"session": s, "text": args["intent"],
                                                 "mode": args.get("mode") or "edit",
                                                 "paths": [self.path(p) for p in args.get("paths") or []]})
            lines = [f"Flight plan filed ({out['mode']}). Likely files:"]
            for pv in out["previews"]:
                extra = ""
                if pv["held_by"]:
                    extra = f" held by {pv['held_by']['agent']}"
                elif pv["nearby"]:
                    n = pv["nearby"][0]
                    extra = f" {n['agent']} is {n['hops']} hop(s) away on {n['file']}"
                lines.append(f"- {pv['path']}: {pv['verdict']}{extra}")
            if not out["previews"]:
                lines.append("- none found by search; name paths explicitly with `paths`.")
            return "\n".join(lines)
        if name == "request_clearance":
            d = self.call("/api/check", {"session": s, "path": self.path(args["path"]),
                                         "mode": args.get("mode") or "edit", "tool": "mcp"})
            if d["allowed"]:
                tail = " (advisory acknowledged)" if d.get("acknowledged") else ""
                return f"CLEAR {d['path']}{tail}. Claim granted until released or idle for 30 minutes."
            return d["reason"]
        if name == "traffic":
            rows = self.call("/api/traffic", {"session": s})
            if not rows:
                return "No other agent holds a file within the radius of your claims."
            return "\n".join(f"- {r['agent']} on {r['their_file']}, {r['hops']} hop(s) from your {r['my_file']}: {r['intent'] or 'no intent stated'}"
                             for r in rows)
        if name == "radius":
            p = self.path(args["path"])
            out = self.get(f"/api/radius?path={urllib.request.quote(p)}&hops={int(args.get('hops') or 2)}")
            if not out["radius"]:
                return f"{p} has no coupled files within {out['hops']} hops."
            lines = [f"Files coupled to {p}:"]
            for r in out["radius"]:
                ev = "; ".join(("imports" if "import" in e["why"] else f"{e['co']} shared commits") for e in r["edges"])
                held = f" [held by {r['held_by']}]" if r.get("held_by") else ""
                lines.append(f"- {r['file']} ({r['hops']} hop(s): {ev}){held}")
            for n in out.get("notes") or []:
                lines.append(f"Note from {n['agent']}: {n['text']}")
            return "\n".join(lines)
        if name == "release":
            paths = [self.path(p) for p in args.get("paths") or []] or None
            out = self.call("/api/release", {"session": s, "paths": paths})
            files = [r["file"] for r in out["released"]]
            return f"Released {len(files)} claim(s): {', '.join(files) or 'none'}."
        if name == "leave_note":
            self.call("/api/note", {"session": s, "path": self.path(args["path"]), "text": args["text"]})
            return "Note left."
        raise ValueError(f"unknown tool {name}")


def handle(bridge: Bridge, msg: dict) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method")
    if mid is None:
        return None  # a notification
    try:
        if method == "initialize":
            requested = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
            result = {"protocolVersion": requested, "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "clearance", "version": __version__}, "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params") or {}
            try:
                text = bridge.tool(params.get("name", ""), params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": text}], "isError": False}
            except (RuntimeError, ValueError, KeyError, urllib.error.URLError, OSError) as e:
                result = {"content": [{"type": "text", "text": f"Clearance error: {e}"}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except Exception as e:  # never crash the host's server process
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}


def main(cwd: str | None = None) -> int:
    bridge = Bridge(cwd)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            out = handle(bridge, msg) if isinstance(msg, dict) else None
        if out is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()
    return 0
