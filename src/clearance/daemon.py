"""The Clearance daemon: the one process that owns a repository's Relate store.

It serves agent hooks, the MCP bridge, the Tower view and its live event
stream on 127.0.0.1 only. Write routes need the random token stored beside the
store; the read-only query route opens its own read-only connection.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import posixpath
import re
import secrets
import signal
import socket
import threading
import time
from importlib import resources
from pathlib import Path

import relate
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import RELATE_VERSION, __version__
from .engine import Engine, Settings
from .hooks import EDIT_TOOLS, file_path_of, infer_mode, pre_tool_use_response, session_start_context
from .indexer import IndexOptions, index_repo, load_salt
from .paths import RepoPaths, branch_of, find_repo, rel_path
from .store import Db, DbThread

MAX_BODY = 1_000_000
WRITE_WORDS = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD|FOREACH|CALL\s+\{[^}]*\}\s+IN\s+TRANSACTIONS)\b", re.I)
EXAMPLE_QUERIES = [
    ("Active claims", "MATCH (s:Session)-[:HOLDS]->(c:Active)-[:ON]->(f:File)\nRETURN s.agent AS agent, f.path AS file, c.mode AS mode, c.intent AS intent"),
    ("Why was each hold issued?", "MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim),\n      (e)-[:ABOUT]->(f:File)\nRETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file, c.intent AS their_intent\nORDER BY e.gseq"),
    ("Files coupled by history only", "MATCH (a:File)-[c:COUPLED]->(b:File)\nWHERE NOT 'import' IN c.why\nRETURN a.path AS a, b.path AS b, c.co_count AS shared_commits\nORDER BY shared_commits DESC LIMIT 20"),
    ("Most coupled files", "MATCH (f:File)\nRETURN f.path AS file, COUNT { (f)-[:COUPLED]-() } AS degree\nORDER BY degree DESC LIMIT 15"),
    ("One session's timeline", "MATCH (s:Session)-[:EMITTED]->(e:Event)\nWITH s ORDER BY s.started_at LIMIT 1\nMATCH (s)-[:EMITTED]->(e:Event)\nRETURN e.seq AS seq, e.kind AS kind, e.verdict AS verdict, e.file AS file\nORDER BY seq"),
    ("Shortest coupling path between two files", "MATCH p = SHORTEST 1 (a:File {path: 'ui/login.tsx'})-[:COUPLED]-+(b:File {path: 'auth/token.py'})\nRETURN [n IN nodes(p) | n.path] AS path, length(p) AS hops"),
]


def free_port(preferred: int = 7421) -> int:
    for port in [preferred, *range(preferred + 1, preferred + 50)]:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def jsonable(x):
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    if hasattr(x, "isoformat"):
        return x.isoformat()
    if isinstance(x, relate.Node):
        return {"labels": list(getattr(x, "labels", [])), "properties": jsonable(dict(getattr(x, "properties", {}) or {}))}
    return str(x)


class Daemon:
    def __init__(self, store: str, repo: RepoPaths | None = None, token: str | None = None,
                 settings: Settings | None = None, engine: Engine | None = None,
                 demo_banner: str | None = None):
        self.store = store
        self.repo = repo
        self.token = token or secrets.token_urlsafe(24)
        if engine is None:
            self.dbt = DbThread(store)
            engine = Engine(self.dbt, settings)
        else:
            self.dbt = engine.dbt
        self.engine = engine
        self.started = time.time()
        self.demo_banner = demo_banner
        self.clients: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.engine.subscribe(self._broadcast)
        self._sweeper_stop = threading.Event()
        self.app = self._build_app()

    # -- events ----------------------------------------------------------------
    def _broadcast(self, msg: dict) -> None:
        if not self.loop:
            return
        data = json.dumps(jsonable(msg))
        for q in list(self.clients):
            self.loop.call_soon_threadsafe(q.put_nowait, data)

    async def stream(self, request: Request) -> Response:
        q: asyncio.Queue = asyncio.Queue()
        self.loop = asyncio.get_running_loop()
        self.clients.add(q)

        async def gen():
            try:
                yield "retry: 1000\n\n"
                while True:
                    try:
                        data = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {data}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
                    if await request.is_disconnected():
                        break
            finally:
                self.clients.discard(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # -- helpers ---------------------------------------------------------------
    async def body(self, request: Request) -> dict:
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise ValueError("body too large")
        if not raw:
            return {}
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("body must be a JSON object")
        return data

    def authorised(self, request: Request) -> bool:
        tok = request.headers.get("x-clearance-token") or request.query_params.get("token")
        return bool(tok) and secrets.compare_digest(tok, self.token)

    def _session_for(self, data: dict) -> tuple[str, str, str]:
        """Map a host's payload to (session id, worktree, branch)."""
        worktree = data.get("worktree") or ""
        cwd = data.get("cwd") or ""
        if not worktree and cwd:
            try:
                worktree = str(find_repo(cwd).toplevel)
            except (RuntimeError, OSError):
                worktree = cwd
        branch = data.get("branch") or (branch_of(worktree) if worktree and os.path.isdir(worktree) else "")
        sid = data.get("session_id") or data.get("session")
        if not sid:
            sid = self.engine.find_session_by_worktree(worktree) if worktree else None
            sid = sid or ("wt:" + (worktree or "unknown"))
        return str(sid)[:200], worktree, branch

    def _path_for(self, data: dict) -> str | None:
        if data.get("path"):
            # A repo-relative path, as the hook client and MCP bridge send it.
            p = posixpath.normpath(str(data["path"]).replace("\\", "/"))
            if p.startswith(("/", "../")) or p in ("..", ".") or re.match(r"^[A-Za-z]:", p):
                return None  # path traversal or an absolute path is refused
            return p
        fp = file_path_of(data.get("tool_name", ""), data.get("tool_input") or {})
        if not fp:
            return None
        mapped = rel_path(fp, data.get("cwd"))
        if not mapped:
            return None
        rel, repo = mapped
        if self.repo and repo.common_dir != self.repo.common_dir:
            return None  # a file in some other repository is not ours to coordinate
        return rel

    # -- routes ------------------------------------------------------------------
    def _build_app(self) -> Starlette:
        web_dir = str(resources.files("clearance") / "web")

        async def guard(request: Request, handler, write: bool = True):
            if write and not self.authorised(request):
                return JSONResponse({"error": "missing or wrong token"}, status_code=401)
            try:
                return await handler(request)
            except (ValueError, KeyError, TypeError) as e:
                return JSONResponse({"error": f"bad request: {e}"}, status_code=400)
            except relate.Error as e:
                return JSONResponse({"error": f"engine error: {e}"}, status_code=500)

        def route(path, handler, methods=("POST",), write=True):
            async def endpoint(request: Request):
                return await guard(request, handler, write)
            return Route(path, endpoint, methods=list(methods))

        async def index(request: Request):
            html = (Path(web_dir) / "index.html").read_text()
            cfg = {"token": self.token, "demo": bool(request.query_params.get("demo")),
                   "banner": self.demo_banner}
            html = html.replace("/*CLEARANCE_CONFIG*/", "window.CLEARANCE = " + json.dumps(cfg) + ";")
            return HTMLResponse(html, headers={"Cache-Control": "no-store"})

        async def health(request: Request):
            return JSONResponse({"ok": True, "version": __version__, "relate": RELATE_VERSION,
                                 "store": self.store, "pid": os.getpid(),
                                 "uptime_s": round(time.time() - self.started, 1)})

        async def snapshot(request: Request):
            snap = await run_in_threadpool(self.engine.snapshot)
            snap["store"] = self.store
            snap["relate"] = RELATE_VERSION
            snap["version"] = __version__
            snap["banner"] = self.demo_banner
            return JSONResponse(jsonable(snap))

        async def metrics(request: Request):
            return JSONResponse(self.engine.metrics())

        async def hook(request: Request):
            event = request.path_params["event"]
            data = await self.body(request)
            sid, worktree, branch = self._session_for(data)
            if event == "session-start":
                info = await run_in_threadpool(self.engine.register, sid, None, data.get("agent_kind") or "claude-code", worktree, branch)
                return JSONResponse(session_start_context(info))
            if event == "session-end":
                await run_in_threadpool(self.engine.end_session, sid)
                return JSONResponse({})
            tool = data.get("tool_name", "")
            if tool and tool not in EDIT_TOOLS:
                return JSONResponse({})  # unknown tools are ignored
            path = self._path_for(data)
            if not path:
                return JSONResponse({})
            if event == "pre-tool-use":
                mode = data.get("mode") or infer_mode(tool, data.get("tool_input") or {})
                if not await run_in_threadpool(self._known, sid):
                    await run_in_threadpool(self.engine.register, sid, None, "claude-code", worktree, branch)
                d = await run_in_threadpool(self.engine.request, sid, path, mode, data.get("intent"), tool)
                out = pre_tool_use_response(d.as_dict()) or {}
                if request.headers.get("x-clearance-verbose"):
                    # The simulator asks for the verdict; real hooks stay silent when allowed.
                    out = {**out, "clearance": {"verdict": d.verdict, "allowed": d.allowed,
                                                "acknowledged": d.acknowledged, "reason": d.reason}}
                return JSONResponse(out)
            if event == "post-tool-use":
                await run_in_threadpool(self.engine.post_edit, sid, path, tool)
                return JSONResponse({})
            return JSONResponse({"error": f"unknown hook {event}"}, status_code=404)

        async def check(request: Request):
            data = await self.body(request)
            d = await run_in_threadpool(
                self.engine.request, str(data["session"]), str(data["path"]),
                data.get("mode") or "edit", data.get("intent"), data.get("tool") or "api",
                bool(data.get("grant", True)))
            out = d.as_dict()
            return JSONResponse(jsonable(out))

        async def register(request: Request):
            data = await self.body(request)
            sid, worktree, branch = self._session_for(data)
            out = await run_in_threadpool(self.engine.register, sid, data.get("agent"),
                                          data.get("kind") or "agent", worktree, branch)
            return JSONResponse(jsonable(out))

        async def end(request: Request):
            data = await self.body(request)
            out = await run_in_threadpool(self.engine.end_session, str(data["session"]))
            return JSONResponse(jsonable(out))

        async def release(request: Request):
            data = await self.body(request)
            if data.get("claim"):
                rows = await run_in_threadpool(self.engine.release_claim, str(data["claim"]), data.get("actor") or "human")
            else:
                paths = data.get("paths")
                rows = await run_in_threadpool(self.engine.release, str(data["session"]),
                                               list(paths) if paths else None, data.get("actor") or "session")
            return JSONResponse(jsonable({"released": rows}))

        async def flight_plan(request: Request):
            data = await self.body(request)
            out = await run_in_threadpool(self.engine.flight_plan, str(data["session"]), str(data["text"]),
                                          data.get("mode") or "edit", data.get("paths"))
            return JSONResponse(jsonable(out))

        async def note(request: Request):
            data = await self.body(request)
            out = await run_in_threadpool(self.engine.leave_note, str(data["session"]), str(data["path"]), str(data["text"]))
            return JSONResponse(jsonable(out))

        async def traffic(request: Request):
            data = await self.body(request)
            return JSONResponse(jsonable(await run_in_threadpool(self.engine.traffic, str(data["session"]))))

        async def resolve_session(request: Request):
            data = await self.body(request)
            sid, worktree, branch = self._session_for(data)
            if not await run_in_threadpool(self._known, sid):
                await run_in_threadpool(self.engine.register, sid, None, data.get("kind") or "mcp", worktree, branch)
            return JSONResponse({"session": sid})

        async def radius(request: Request):
            path = request.query_params["path"]
            hops = int(request.query_params.get("hops") or self.engine.settings.radius)
            rows = await run_in_threadpool(self.engine.radius, path, hops)
            notes = await run_in_threadpool(self.engine.notes, path)
            return JSONResponse(jsonable({"path": path, "hops": hops, "radius": rows, "notes": notes}))

        async def cypher(request: Request):
            data = await self.body(request)
            q = str(data.get("query", ""))
            if WRITE_WORDS.search(re.sub(r"'[^']*'|\"[^\"]*\"", "", q)):
                return JSONResponse({"error": "the console is read-only; write statements are refused"}, status_code=403)
            params = data.get("params") or {}
            rows = await run_in_threadpool(self._read_only_query, q, params)
            return JSONResponse(jsonable({"rows": rows, "count": len(rows)}))

        async def statement_text(request: Request):
            name = request.query_params.get("name", "check")
            if name not in ("check", "grant", "radius", "traffic", "flight_plan", "why_held", "release", "sweep"):
                return JSONResponse({"error": "unknown statement"}, status_code=404)
            from .store import statement as load
            text = load(name, radius=self.engine.settings.radius) if "{radius}" in load(name) else load(name)
            return JSONResponse({"name": name, "cypher": text})

        async def examples(request: Request):
            return JSONResponse([{"title": t, "query": q} for t, q in EXAMPLE_QUERIES])

        async def reindex(request: Request):
            if not self.repo:
                return JSONResponse({"error": "no repository attached"}, status_code=400)
            data = await self.body(request)
            salt = load_salt(self.repo)
            extra = {k: data[k] for k in ("since", "max_files") if data.get(k) is not None}
            opts = IndexOptions(min_co_change=self.engine.settings.min_co_change, salt=salt, **extra)
            res = await run_in_threadpool(self.dbt.call, lambda db: index_repo(db, self.repo.main_worktree, opts), 600)
            self._broadcast({"type": "index", **res.as_dict()})
            return JSONResponse(res.as_dict())

        async def shutdown(request: Request):
            threading.Timer(0.2, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
            return JSONResponse({"ok": True})

        async def evidence(request: Request):
            p = Path(web_dir) / "evidence.json"
            if not p.exists():
                return JSONResponse({"experiments": []})
            return Response(p.read_text(), media_type="application/json")

        routes = [
            Route("/", index),
            Route("/api/health", health),
            Route("/api/snapshot", snapshot),
            Route("/api/metrics", metrics),
            Route("/api/stream", self.stream),
            Route("/api/examples", examples),
            Route("/api/statement", statement_text),
            Route("/api/evidence", evidence),
            route("/api/radius", radius, methods=("GET",), write=False),
            route("/hooks/{event}", hook),
            route("/api/check", check),
            route("/api/register", register),
            route("/api/end", end),
            route("/api/release", release),
            route("/api/flight-plan", flight_plan),
            route("/api/note", note),
            route("/api/traffic", traffic),
            route("/api/session", resolve_session),
            route("/api/cypher", cypher, write=False),
            route("/api/reindex", reindex),
            route("/api/shutdown", shutdown),
            Mount("/static", StaticFiles(directory=web_dir), name="static"),
        ]

        @contextlib.asynccontextmanager
        async def lifespan(app):
            self.loop = asyncio.get_running_loop()
            threading.Thread(target=self._sweeper, daemon=True).start()
            yield
            self._sweeper_stop.set()

        return Starlette(routes=routes, lifespan=lifespan)

    def _known(self, sid: str) -> bool:
        return bool(self.dbt.call(lambda db: db.run("MATCH (s:Session {id: $id}) RETURN s.id AS id", {"id": sid})))

    def _sweeper(self) -> None:
        while not self._sweeper_stop.wait(15):
            try:
                self.engine.sweep()
            except Exception:
                pass

    def _read_only_query(self, q: str, params: dict) -> list[dict]:
        if self.store == ":memory:" or self.store.endswith(".rl"):
            # A single-file store cannot be read beside its writer; use the owner thread.
            rows = self.dbt.call(lambda db: db.run(q, params))
        else:
            ro = Db(self.store, read_only=True)
            try:
                rows = ro.run(q, params)
            finally:
                ro.close()
        return rows[:1000]


# --------------------------------------------------------------------------- run

def write_daemon_file(repo: RepoPaths, port: int, token: str) -> None:
    repo.home.mkdir(parents=True, exist_ok=True)
    tmp = repo.daemon_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"port": port, "token": token, "pid": os.getpid(),
                               "url": f"http://127.0.0.1:{port}", "started": time.time()}))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, repo.daemon_file)


def serve(daemon: Daemon, port: int, repo: RepoPaths | None = None) -> None:
    import uvicorn

    if repo:
        write_daemon_file(repo, port, daemon.token)
    config = uvicorn.Config(daemon.app, host="127.0.0.1", port=port, log_level="warning",
                            access_log=False, lifespan="on")
    server = uvicorn.Server(config)
    try:
        server.run()
    finally:
        daemon._sweeper_stop.set()
        if repo:
            info = repo.daemon_info()
            if info and info.get("pid") == os.getpid():
                try:
                    repo.daemon_file.unlink()
                except OSError:
                    pass
        daemon.dbt.close()
