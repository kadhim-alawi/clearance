"""The `clearance` command.

Exit codes for `clearance check`: 0 CLEAR, 3 ADVISORY, 4 HOLD.
Other commands: 0 success, 1 failure, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from . import RELATE_VERSION, __version__


# --------------------------------------------------------------------------- helpers

def die(msg: str, code: int = 1) -> int:
    print(f"clearance: {msg}", file=sys.stderr)
    return code


def repo_or_die(path: str = "."):
    from .paths import find_repo
    try:
        return find_repo(path)
    except (RuntimeError, OSError, FileNotFoundError):
        raise SystemExit(die(f"{Path(path).resolve()} is not inside a git repository"))


def load_settings(repo):
    from .engine import Settings
    s = Settings()
    try:
        data = json.loads(repo.config_file.read_text())
        for k, v in data.items():
            if hasattr(s, k) and isinstance(v, int):
                setattr(s, k, v)
    except (OSError, ValueError):
        pass
    s.radius = max(1, min(4, s.radius))
    return s


def daemon_alive(repo) -> dict | None:
    info = repo.daemon_info()
    if not info:
        return None
    try:
        with urllib.request.urlopen(info["url"] + "/api/health", timeout=2) as r:
            health = json.loads(r.read())
        info["health"] = health
        return info
    except (urllib.error.URLError, OSError, ValueError):
        return None


def api(info: dict, route: str, body: dict | None = None, timeout: float = 30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(info["url"] + route, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json", "X-Clearance-Token": info["token"]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error")
        except ValueError:
            msg = str(e)
        raise SystemExit(die(msg or str(e)))


def open_store(repo, read_only: bool = False):
    from .store import Db, ensure_schema
    import relate
    if read_only and not repo.store.exists():
        raise SystemExit(die("this repository is not indexed yet; run: clearance init"))
    try:
        db = Db(str(repo.store), read_only=read_only)
    except relate.Error as e:
        raise SystemExit(die(f"cannot open {repo.store}: {e}"))
    if not read_only:
        ensure_schema(db)
    return db


def print_rows(rows: list[dict]) -> None:
    if not rows:
        print("(no rows)")
        return
    cols = list(rows[0].keys())
    cells = [[_cell(r.get(c)) for c in cols] for r in rows]
    widths = [min(60, max(len(c), *(len(row[i]) for row in cells))) for i, c in enumerate(cols)]
    print("  ".join(c.ljust(w) for c, w in zip(cols, widths)))
    print("  ".join("-" * w for w in widths))
    for row in cells:
        print("  ".join(v[:w].ljust(w) for v, w in zip(row, widths)))


def _cell(v) -> str:
    if isinstance(v, (list, dict)):
        return json.dumps(v, default=str)
    return "" if v is None else str(v)


def edge_text(e: dict) -> str:
    if "import" in (e.get("why") or []):
        return f"imports{', ' + str(e['co']) + ' shared commits' if e.get('co') else ''}"
    return f"{e.get('co')} shared commits, no import"


# --------------------------------------------------------------------------- init

def history_window_warning(found: int, since: str, root: Path) -> str | None:
    """Explain an empty history window, which leaves the graph with no co-change edges."""
    if found or not since:
        return None
    out = subprocess.run(["git", "rev-list", "--count", "--no-merges", "HEAD"], cwd=str(root),
                         capture_output=True, text=True)
    total = int(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip().isdigit() else 0
    if not total:
        return None
    return (f"Warning: the history window (--since \"{since}\") found no commits, but the repository has "
            f"{total}. Without history the graph has no co-change edges, so only imports couple files.\n"
            f"  To read the whole history, run: clearance init --since all")


def cmd_init(a) -> int:
    from .hooks import merge_hook_settings
    from .indexer import IndexOptions, index_repo, load_salt
    repo = repo_or_die(a.path)
    root = repo.main_worktree
    settings = load_settings(repo)
    if a.min_co_change:
        settings.min_co_change = a.min_co_change
    repo.home.mkdir(parents=True, exist_ok=True)
    repo.config_file.write_text(json.dumps(settings.as_dict(), indent=2))
    info = daemon_alive(repo)
    since = "" if a.since == "all" else a.since
    print(f"Indexing {root} into {repo.store}")
    if info:
        if a.rebuild:
            print("  The daemon is running, so --rebuild is ignored; run clearance down first to rebuild.")
        res = api(info, "/api/reindex", {"since": since, "max_files": a.max_files}, timeout=600)
    else:
        if a.rebuild and repo.store.exists():
            shutil.rmtree(repo.store)
        opts = IndexOptions(since=since, min_co_change=settings.min_co_change,
                            salt=load_salt(repo), max_files=a.max_files)
        db = open_store(repo)
        try:
            res = index_repo(db, root, opts, progress=lambda m: print("  " + m)).as_dict()
        except RuntimeError as e:
            return die(str(e))
        finally:
            db.close()
    print(f"Indexed {res['files']} files, {res['imports']} imports, {res['commits']} commits, "
          f"{res['coupled']} coupling edges in {res['seconds']}s.")
    if res.get("unparsed"):
        print(f"  {res['unparsed']} source files could not be parsed; they have no import edges.")
    warning = history_window_warning(res.get("commits", 0), since, root)
    if warning:
        print(warning)
    if a.hooks != "none":
        target = root / ".claude" / ("settings.local.json" if a.hooks == "local" else "settings.json")
        target.parent.mkdir(exist_ok=True)
        try:
            existing = json.loads(target.read_text()) if target.exists() else {}
        except ValueError:
            return die(f"{target} is not valid JSON; fix it or pass --hooks none")
        target.write_text(json.dumps(merge_hook_settings(existing), indent=2) + "\n")
        mcp = root / ".mcp.json"
        try:
            m = json.loads(mcp.read_text()) if mcp.exists() else {}
        except ValueError:
            m = None
        if m is not None:
            m.setdefault("mcpServers", {})["clearance"] = {"command": "clearance", "args": ["mcp"]}
            mcp.write_text(json.dumps(m, indent=2) + "\n")
        print(f"Wrote Claude Code hooks to {target.relative_to(root)} and the MCP server to .mcp.json.")
        if a.hooks == "project":
            print("Commit both files so every new worktree picks them up.")
    print("Next: clearance up")
    return 0


# --------------------------------------------------------------------------- daemon

def cmd_daemon(a) -> int:
    """Run the daemon in the foreground (what `clearance up` starts)."""
    from .daemon import Daemon, free_port, serve
    import relate
    repo = repo_or_die(a.path)
    if not repo.store.exists():
        return die("this repository is not indexed yet; run: clearance init")
    try:
        d = Daemon(str(repo.store), repo=repo, settings=load_settings(repo))
    except relate.Error as e:
        return die(f"cannot open the store ({e}). Is another daemon running? Try: clearance doctor")
    port = a.port or free_port()
    print(f"clearance daemon on http://127.0.0.1:{port} (store {repo.store})", flush=True)
    serve(d, port, repo)
    return 0


def cmd_up(a) -> int:
    repo = repo_or_die(a.path)
    info = daemon_alive(repo)
    if info:
        print(f"Already running at {info['url']} (pid {info['pid']}).")
        if not a.no_browser:
            webbrowser.open(info["url"])
        return 0
    if not repo.store.exists():
        return die("this repository is not indexed yet; run: clearance init")
    if a.foreground:
        return cmd_daemon(a)
    repo.home.mkdir(parents=True, exist_ok=True)
    try:
        repo.daemon_file.unlink()
    except OSError:
        pass
    log = open(repo.log_file, "a")
    args = [sys.executable, "-m", "clearance", "daemon", "--path", str(repo.toplevel)]
    if a.port:
        args += ["--port", str(a.port)]
    kw: dict = {"stdout": log, "stderr": log, "stdin": subprocess.DEVNULL, "cwd": str(repo.toplevel)}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(args, **kw)
    for _ in range(100):
        time.sleep(0.1)
        info = daemon_alive(repo)
        if info:
            break
        if proc.poll() is not None:
            return die(f"the daemon exited; see {repo.log_file}")
    else:
        return die(f"the daemon did not answer within 10 seconds; see {repo.log_file}")
    print(f"Tower: {info['url']}   (pid {info['pid']}, store {repo.store})")
    if not a.no_browser:
        webbrowser.open(info["url"])
    return 0


def cmd_down(a) -> int:
    repo = repo_or_die(a.path)
    info = daemon_alive(repo)
    if not info:
        stale = repo.daemon_info()
        if stale and a.force:
            _kill(stale.get("pid"))
            repo.daemon_file.unlink(missing_ok=True)
            print("Removed a stale daemon record.")
            return 0
        print("Not running.")
        return 0
    try:
        api(info, "/api/shutdown", {})
    except SystemExit:
        if not a.force:
            raise
    for _ in range(50):
        time.sleep(0.1)
        if not daemon_alive(repo):
            break
    else:
        if a.force:
            _kill(info.get("pid"))
    print("Stopped.")
    return 0


def _kill(pid) -> None:
    if not pid:
        return
    try:
        import signal
        os.kill(int(pid), signal.SIGTERM)
    except (OSError, ValueError):
        pass


# --------------------------------------------------------------------------- queries

def cmd_status(a) -> int:
    repo = repo_or_die(a.path)
    info = daemon_alive(repo)
    if info:
        snap = api(info, "/api/snapshot")
        where = f"daemon {info['url']} (pid {info['pid']})"
    else:
        if not repo.store.exists():
            return die("not indexed; run: clearance init")
        from .engine import read_snapshot
        db = open_store(repo, read_only=True)
        try:
            snap = read_snapshot(db)
        finally:
            db.close()
        where = "daemon not running; read-only view of the store"
    if a.json:
        print(json.dumps(snap, indent=2, default=str))
        return 0
    print(f"Clearance {__version__} on Relate {RELATE_VERSION}: {where}")
    print(f"Store: {repo.store}   files: {snap.get('total_files')}")
    live = [s for s in snap["sessions"] if not s.get("ended_at")]
    print(f"\nSessions ({len(live)} active of {len(snap['sessions'])}):")
    for s in snap["sessions"]:
        state = "landed" if s.get("ended_at") else f"{s.get('active', 0)} claim(s)"
        print(f"  {s['agent']:10} {s.get('branch') or '':28} {state:12} {s.get('intent') or ''}")
    active = [c for c in snap["claims"] if c["active"]]
    print(f"\nActive claims ({len(active)}):")
    for c in active:
        print(f"  {c['agent']:10} {c['file']:40} {c['mode']:9} until {c['expires_at']}")
    verdicts = [e for e in snap["events"] if e.get("verdict")][-10:]
    print(f"\nRecent verdicts:")
    for e in verdicts:
        print(f"  {e['at'][11:19]}  {e['agent']:10} {e['verdict']:9} {e['file']}")
    m = snap.get("metrics") or {}
    if m.get("verdicts"):
        print(f"\nVerdicts this run: {m['counts']}  p95 {m['p95_ms']} ms")
    return 0


def cmd_radius(a) -> int:
    from .paths import rel_path
    repo = repo_or_die(".")
    mapped = rel_path(a.file)
    path = mapped[0] if mapped else a.file
    info = daemon_alive(repo)
    if info:
        rows = api(info, f"/api/radius?path={urllib.parse.quote(path)}&hops={a.hops}")["radius"]
    else:
        from .store import statement
        db = open_store(repo, read_only=True)
        rows = db.run(statement("radius", radius=a.hops), {"path": path})
        db.close()
    if a.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    if not rows:
        print(f"{path}: nothing coupled within {a.hops} hops (or the file is not indexed).")
        return 0
    print(f"Radius of {path} ({a.hops} hops):")
    for r in rows:
        chain = " -> ".join(r["path"][1:])
        ev = "; ".join(edge_text(e) for e in r["edges"])
        held = f"  [held by {r['held_by']}]" if r.get("held_by") else ""
        print(f"  {r['hops']} hop{'s' if r['hops'] > 1 else ' '}  {r['file']:40} {ev}{held}")
        if r["hops"] > 1:
            print(f"           via {chain}")
    return 0


def cmd_check(a) -> int:
    from .engine import EXIT_CODES
    from .paths import rel_path
    repo = repo_or_die(".")
    mapped = rel_path(a.file)
    path = mapped[0] if mapped else a.file
    body = {"session": a.session, "path": path, "mode": a.mode, "intent": a.intent,
            "grant": not a.no_grant, "tool": "cli"}
    info = daemon_alive(repo)
    if info:
        d = api(info, "/api/check", body)
    else:
        from .engine import Engine
        from .store import DbThread
        import relate
        try:
            dbt = DbThread(str(repo.store))
        except relate.Error as e:
            return die(f"cannot open the store: {e}")
        try:
            d = Engine(dbt, load_settings(repo)).request(a.session, path, a.mode, a.intent, "cli",
                                                         grant=not a.no_grant).as_dict()
        finally:
            dbt.close()
    if a.json:
        d.pop("query", None)
        print(json.dumps(d, indent=2, default=str))
    else:
        print(d["reason"] or f"{d['verdict']} {path}" + (" (claim granted)" if d.get("claim") else ""))
    return EXIT_CODES[d["verdict"]]


def cmd_release(a) -> int:
    repo = repo_or_die(".")
    info = daemon_alive(repo)
    if not info:
        return die("the daemon is not running; claims are released when it next sweeps or by: clearance up")
    if a.claim:
        out = api(info, "/api/release", {"claim": a.claim, "actor": "human"})
    elif a.session:
        out = api(info, "/api/release", {"session": a.session, "paths": a.paths or None, "actor": "human"})
    else:
        return die("give --claim ID or --session ID", 2)
    print(f"Released {len(out['released'])} claim(s).")
    return 0


def cmd_query(a) -> int:
    repo = repo_or_die(".")
    info = daemon_alive(repo)
    params = json.loads(a.params) if a.params else {}
    if info:
        rows = api(info, "/api/cypher", {"query": a.cypher, "params": params})["rows"]
    else:
        db = open_store(repo, read_only=True)
        try:
            rows = db.run(a.cypher, params)
        finally:
            db.close()
    if a.json:
        print(json.dumps(rows, indent=2, default=str))
    else:
        print_rows(rows)
    return 0


# --------------------------------------------------------------------------- demo

def cmd_demo(a) -> int:
    from datetime import datetime, timezone
    from .daemon import Daemon, free_port
    from .engine import Engine, Settings, VirtualClock
    from .indexer import IndexOptions, index_repo
    from .paths import find_repo
    from .sample import build_sample
    from .sim import HttpClient, LocalClient, Transcript, run_scenario, summary
    from .store import DbThread

    base = Path(a.dir or Path(tempfile.gettempdir()) / "clearance-demo")
    root = build_sample(base / "tollbooth")
    repo = find_repo(root)
    print(f"Sample repository: {root}")
    store = str(repo.store)
    repo.home.mkdir(parents=True, exist_ok=True)
    dbt = DbThread(store)
    res = dbt.call(lambda db: index_repo(db, root, IndexOptions(since="", salt="tollbooth-demo")))
    print(f"Indexed {res.files} files, {res.imports} imports, {res.commits} commits, {res.coupled} coupling edges.\n")
    clock = VirtualClock(datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)) if a.headless else None
    engine = Engine(dbt, Settings(), clock)

    if a.headless:
        t = run_scenario(LocalClient(engine))
    else:
        import threading
        import uvicorn
        from .daemon import write_daemon_file
        d = Daemon(store, repo=repo, engine=engine,
                   demo_banner="Demo: scripted agents on the bundled sample repository")
        port = a.port or free_port()
        url = f"http://127.0.0.1:{port}"
        write_daemon_file(repo, port, d.token)
        server = uvicorn.Server(uvicorn.Config(d.app, host="127.0.0.1", port=port, log_level="warning",
                                               access_log=False))
        th = threading.Thread(target=server.run, daemon=True)
        th.start()
        for _ in range(100):
            time.sleep(0.05)
            if server.started:
                break
        print(f"Tower: {url}{'?demo=1' if a.record else ''}")
        if not a.no_browser:
            webbrowser.open(url + ("?demo=1" if a.record else ""))
            time.sleep(a.wait)
        t = run_scenario(HttpClient(url, d.token), delay=a.delay)
    s = summary(t)
    print(f"\nVerdicts: {s['counts']}  ({'as expected' if s['matches_expected'] else 'UNEXPECTED: ' + str(s['verdicts'])})")
    if a.export:
        from .export import copy_store, write_seed
        counts = dbt.call(lambda db: copy_store(db, a.export))
        print(f"Exported the session to {a.export}: {counts['nodes']} nodes, {counts['relationships']} relationships.")
        if a.seed:
            dbt.call(lambda db: write_seed(db, a.seed))
            print(f"Wrote the Cypher seed to {a.seed}.")
    if not a.headless:
        if a.exit:
            server.should_exit = True
            th.join(timeout=5)
        else:
            print(f"\nThe Tower stays up at {url}. Press Ctrl-C to stop.")
            try:
                while th.is_alive():
                    th.join(0.5)
            except KeyboardInterrupt:
                server.should_exit = True
                th.join(timeout=5)
        repo.daemon_file.unlink(missing_ok=True)
    dbt.close()
    return 0 if s["matches_expected"] else 1


def cmd_replay(a) -> int:
    """Open a recorded `.rl` session in the Tower view."""
    from .daemon import Daemon, free_port, serve
    from .export import copy_store
    from .store import Db
    src_path = Path(a.file)
    if not src_path.exists():
        return die(f"{src_path} not found")
    work = Path(tempfile.mkdtemp(prefix="clearance-replay-")) / "graph"
    src = Db(str(src_path), read_only=True)
    try:
        copy_store(src, str(work))
    finally:
        src.close()
    d = Daemon(str(work), demo_banner=f"Recorded session: {src_path.name}. Use the timeline to replay it.")
    port = a.port or free_port()
    url = f"http://127.0.0.1:{port}"
    print(f"Replaying {src_path} at {url}. Press Ctrl-C to stop.")
    if not a.no_browser:
        import threading
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    serve(d, port, None)
    return 0


def cmd_export(a) -> int:
    from .export import copy_store, write_seed
    from .store import Db
    repo = repo_or_die(".")
    if not repo.store.exists():
        return die("not indexed; run: clearance init")
    src = Db(str(repo.store), read_only=True)  # a read-only open works beside the daemon
    try:
        counts = copy_store(src, a.out)
        print(f"Wrote {a.out}: {counts['nodes']} nodes, {counts['relationships']} relationships.")
        if a.seed:
            n = write_seed(src, a.seed)
            print(f"Wrote {a.seed}: {n} lines of Cypher.")
    finally:
        src.close()
    return 0


# --------------------------------------------------------------------------- doctor

def cmd_doctor(a) -> int:
    ok = True

    def line(good: bool, text: str, fix: str = "") -> None:
        nonlocal ok
        ok &= good
        print(f"  [{'ok' if good else '!!'}] {text}" + (f"\n        fix: {fix}" if fix and not good else ""))

    print(f"Clearance {__version__}")
    line(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "install Python 3.10 or newer")
    try:
        import relate
        v = getattr(relate, "__version__", "?")
        line(v == RELATE_VERSION, f"relate-db {v} (pinned {RELATE_VERSION})", f"pip install relate-db=={RELATE_VERSION}")
    except ImportError:
        line(False, "relate-db not installed", f"pip install relate-db=={RELATE_VERSION}")
    line(bool(shutil.which("git")), "git on PATH", "install git")
    line(bool(shutil.which("clearance")), "`clearance` on PATH (hooks call it)", "install with pip into an environment on PATH")
    from .paths import find_repo
    try:
        repo = find_repo(a.path)
    except (RuntimeError, OSError):
        print("  [--] not inside a git repository; repository checks skipped")
        return 0 if ok else 1
    print(f"Repository {repo.toplevel}")
    line(repo.store.exists(), f"store at {repo.store}", "clearance init")
    info = repo.daemon_info()
    alive = daemon_alive(repo)
    if alive:
        line(True, f"daemon at {alive['url']} (pid {alive['pid']})")
    elif info:
        line(False, f"a daemon record exists (pid {info.get('pid')}) but nothing answers", "clearance down --force")
    else:
        print("  [--] daemon not running (hooks fail open until: clearance up)")
    if repo.store.exists() and not alive:
        lock = repo.store / ".relate.writer"
        if lock.exists():
            try:
                from .store import Db
                Db(str(repo.store)).close()
                line(True, "store opens for writing")
            except Exception as e:
                line(False, f"store is locked: {e}", "stop the process holding it, or clearance down --force")
    root = repo.main_worktree
    hook_files = [root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"]
    has_hooks = any(p.exists() and "clearance hook" in p.read_text(errors="replace") for p in hook_files)
    line(has_hooks, "Claude Code hooks installed", "clearance init (or pass --hooks local)")
    return 0 if ok else 1


# --------------------------------------------------------------------------- eval

def cmd_eval(a) -> int:
    from .evals import run_e1
    out = run_e1(a.repo, a.pairs, a.seed)
    print(json.dumps(out, indent=2) if a.json else out["table"])
    if a.write:
        Path(a.write).write_text(json.dumps(out, indent=2) + "\n")
    return 0


# --------------------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="clearance", description="Air traffic control for parallel coding agents.")
    p.add_argument("--version", action="version", version=f"clearance {__version__} (relate-db {RELATE_VERSION})")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="index the repository and install agent hooks")
    s.add_argument("--path", default=".")
    s.add_argument("--rebuild", action="store_true", help="delete the store and index from scratch")
    s.add_argument("--since", default="12 months ago", help="git history window, or 'all'")
    s.add_argument("--min-co-change", type=int, default=0, help="shared commits before history couples two files (default 5)")
    s.add_argument("--max-files", type=int, default=50_000)
    s.add_argument("--hooks", choices=["project", "local", "none"], default="project",
                   help="write hooks to .claude/settings.json (project), settings.local.json (local), or nowhere")
    s.set_defaults(fn=cmd_init)

    for name, fn, hlp in (("up", cmd_up, "start the daemon and open the Tower view"),
                          ("daemon", cmd_daemon, "run the daemon in the foreground")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--path", default=".")
        s.add_argument("--port", type=int, default=0)
        s.add_argument("--no-browser", action="store_true")
        s.add_argument("--foreground", action="store_true")
        s.set_defaults(fn=fn)

    s = sub.add_parser("down", help="stop the daemon")
    s.add_argument("--path", default=".")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_down)

    s = sub.add_parser("status", help="sessions, active claims and recent verdicts")
    s.add_argument("--path", default=".")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("radius", help="impact preview: files coupled to a file")
    s.add_argument("file")
    s.add_argument("--hops", type=int, default=2, choices=[1, 2, 3])
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_radius)

    s = sub.add_parser("check", help="verdict for one file; exit 0 clear, 3 advisory, 4 hold")
    s.add_argument("file")
    s.add_argument("--session", required=True)
    s.add_argument("--mode", choices=["edit", "interface"], default="edit")
    s.add_argument("--intent")
    s.add_argument("--no-grant", action="store_true", help="check only; do not claim the file")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("release", help="release claims (the human controller's override)")
    s.add_argument("--claim")
    s.add_argument("--session")
    s.add_argument("paths", nargs="*")
    s.set_defaults(fn=cmd_release)

    s = sub.add_parser("query", help="run a read-only Cypher query against the store")
    s.add_argument("cypher")
    s.add_argument("--params", help="JSON object of parameters")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_query)

    s = sub.add_parser("demo", help="three scripted agents on the bundled sample repository")
    s.add_argument("--headless", action="store_true", help="no server or browser; print the transcript")
    s.add_argument("--dir", help="where to build the sample repository")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--delay", type=float, default=1.6, help="seconds between steps in live mode")
    s.add_argument("--wait", type=float, default=2.5, help="seconds to wait for the browser before starting")
    s.add_argument("--record", action="store_true", help="open the Tower in demo mode (larger type)")
    s.add_argument("--export", help="write the finished session to this .rl file")
    s.add_argument("--seed", help="also write a Cypher seed to this path")
    s.add_argument("--exit", action="store_true", help="stop the Tower when the scenario ends")
    s.set_defaults(fn=cmd_demo)

    s = sub.add_parser("replay", help="open a recorded .rl session in the Tower view")
    s.add_argument("file")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--no-browser", action="store_true")
    s.set_defaults(fn=cmd_replay)

    s = sub.add_parser("export", help="write the store to a single .rl file")
    s.add_argument("--out", default="clearance-session.rl")
    s.add_argument("--seed", help="also write a Cypher seed")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("eval", help="run experiment E1 and print its table")
    s.add_argument("experiment", choices=["e1"])
    s.add_argument("--repo", default=None, help="a git repository (default: the bundled sample)")
    s.add_argument("--pairs", type=int, default=400)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--json", action="store_true")
    s.add_argument("--write", help="also write the results as JSON here")
    s.set_defaults(fn=cmd_eval)

    s = sub.add_parser("doctor", help="check versions, store, daemon and hooks")
    s.add_argument("--path", default=".")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("hook", help="(called by agent hosts) handle one hook event from stdin")
    s.add_argument("event", choices=["pre-tool-use", "post-tool-use", "session-start", "session-end"])
    s.set_defaults(fn=lambda a: __import__("clearance.hookclient", fromlist=["run"]).run(a.event))

    s = sub.add_parser("mcp", help="(called by MCP hosts) serve the Clearance tools over stdio")
    s.set_defaults(fn=lambda a: __import__("clearance.mcp_server", fromlist=["main"]).main())
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args) or 0
    except KeyboardInterrupt:
        return 130
