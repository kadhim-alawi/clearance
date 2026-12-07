import subprocess
import sys
from pathlib import Path

import relate

from clearance.export import copy_store, write_seed
from clearance.sim import EXPECTED_VERDICTS, LocalClient, Transcript, run_scenario
from clearance.store import Db

ROOT = Path(__file__).resolve().parents[1]


def test_headless_scenario(engine):
    t = run_scenario(LocalClient(engine), Transcript(echo=None))
    assert t.verdicts == EXPECTED_VERDICTS


def test_export_round_trip_and_seed(engine, tmp_path):
    run_scenario(LocalClient(engine), Transcript(echo=None))
    out = tmp_path / "session.rl"
    counts = engine.dbt.call(lambda db: copy_store(db, str(out)))
    src_counts = engine.dbt.call(lambda db: db.run("MATCH (n) RETURN count(n) AS n")[0]["n"])
    assert counts["nodes"] == src_counts
    ro = Db(str(out), read_only=True)
    held = ro.run("""MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim), (e)-[:ABOUT]->(f:File)
                     RETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file""")
    assert held == [{"held": "agent-2", "file": "api/session.py", "blocker": "agent-1", "their_file": "auth/token.py"}]
    seed = tmp_path / "s.cypher"
    write_seed(ro, str(seed))
    ro.close()
    mem = Db(":memory:")
    for stmt in "\n".join(l for l in seed.read_text().splitlines() if not l.startswith("//")).split(";\n"):
        if stmt.strip():
            mem.run(stmt)
    assert mem.run("MATCH (n) RETURN count(n) AS n")[0]["n"] == src_counts


def test_shipped_store_answers_the_readme_queries():
    """demo/session.rl is in the repository; the README's queries must return the documented rows."""
    path = ROOT / "demo" / "session.rl"
    db = relate.connect(str(path), read_only=True)
    cur = db.cursor()
    cur.execute("""MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim),
                         (e)-[:ABOUT]->(f:File)
                   RETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file""")
    assert [dict(r) for r in cur.fetchall()] == [
        {"held": "agent-2", "file": "api/session.py", "blocker": "agent-1", "their_file": "auth/token.py"}]
    cur.execute("""MATCH (a:File)-[c:COUPLED]->(b:File) WHERE NOT 'import' IN c.why
                   RETURN a.path AS a, b.path AS b, c.co_count AS shared_commits""")
    assert [dict(r) for r in cur.fetchall()] == [{"a": "api/routes.py", "b": "ui/login.tsx", "shared_commits": 6}]
    cur.execute("MATCH (e:Event) WHERE e.verdict IS NOT NULL RETURN e.verdict AS v ORDER BY e.gseq")
    assert [r["v"] for r in cur.fetchall()] == EXPECTED_VERDICTS


def test_cli_demo_headless_exit_code(tmp_path):
    r = subprocess.run([sys.executable, "-m", "clearance", "demo", "--headless", "--dir", str(tmp_path)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "(as expected)" in r.stdout


def test_cli_check_exit_codes(tmp_path):
    from clearance.sample import build_sample
    root = build_sample(tmp_path / "t")
    run = lambda *a: subprocess.run([sys.executable, "-m", "clearance", *a], cwd=root, capture_output=True, text=True, timeout=120)
    assert run("init", "--since", "all", "--hooks", "local").returncode == 0
    assert (root / ".claude" / "settings.local.json").exists()
    assert run("check", "auth/token.py", "--session", "a", "--mode", "interface").returncode == 0
    assert run("check", "api/session.py", "--session", "b").returncode == 4
    assert run("check", "api/routes.py", "--session", "b").returncode == 3
    r = run("radius", "auth/token.py")
    assert r.returncode == 0 and "api/session.py" in r.stdout
    r = run("query", "MATCH (c:Active) RETURN c.file AS file")
    assert "auth/token.py" in r.stdout


def test_init_warns_when_the_history_window_is_empty(tmp_path):
    from clearance.sample import build_sample
    root = build_sample(tmp_path / "t")  # its scripted history is dated 2025-11
    run = lambda *a: subprocess.run([sys.executable, "-m", "clearance", *a], cwd=root, capture_output=True, text=True, timeout=120)
    r = run("init", "--since", "1 day ago", "--hooks", "none")
    assert r.returncode == 0 and "found no commits" in r.stdout and "--since all" in r.stdout
    r = run("init", "--since", "all", "--hooks", "none")
    assert r.returncode == 0 and "found no commits" not in r.stdout
