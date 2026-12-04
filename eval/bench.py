"""Verdict latency: index a repository, place claims, time check-and-grant.

    python eval/bench.py --repo eval/.repos/relate      # a real repository
    python eval/bench.py --synthetic 20000              # a synthetic graph of N files

Prints index time, graph size and verdict latency percentiles. Each verdict is
the full transaction an agent's edit triggers: sweep, check, grant or event, commit.
"""
import argparse
import random
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from clearance.engine import Engine, Settings  # noqa: E402
from clearance.indexer import IndexOptions, index_repo  # noqa: E402
from clearance.store import DbThread  # noqa: E402


def synthetic(db, n: int, seed: int = 1) -> None:
    rng = random.Random(seed)
    files = [{"path": f"pkg{i % 200}/mod{i}.py", "name": f"mod{i}.py"} for i in range(n)]
    db.run("UNWIND $rows AS r CREATE (:File {path: r.path, name: r.name, lang: 'python', deleted: false, symbols: r.path})",
           {"rows": files})
    edges = []
    for i in range(n):
        for _ in range(3):  # about three imports per file, biased to its own package
            j = (i + rng.randint(1, 400) * 200) % n if rng.random() < 0.7 else rng.randrange(n)
            if j != i:
                edges.append({"a": files[i]["path"], "b": files[j]["path"]})
    for k in range(0, len(edges), 5000):
        db.run("""UNWIND $rows AS r MATCH (a:File {path: r.a}), (b:File {path: r.b})
                  CREATE (a)-[:COUPLED {why: ['import'], w: 1.0, co_count: 0}]->(b)""", {"rows": edges[k:k + 5000]})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo")
    ap.add_argument("--synthetic", type=int)
    ap.add_argument("--checks", type=int, default=1000)
    ap.add_argument("--sessions", type=int, default=6)
    a = ap.parse_args()
    dbt = DbThread(":memory:")
    t0 = time.perf_counter()
    if a.repo:
        res = dbt.call(lambda db: index_repo(db, Path(a.repo).resolve(), IndexOptions(salt="bench")), 1800)
        label = f"{Path(a.repo).name}: {res.files} files, {res.imports} imports, {res.commits} commits, {res.coupled} coupling edges"
    else:
        dbt.call(lambda db: synthetic(db, a.synthetic), 1800)
        label = f"synthetic: {a.synthetic} files, about {3 * a.synthetic} coupling edges"
    index_s = time.perf_counter() - t0
    files = [r["p"] for r in dbt.call(lambda db: db.run("MATCH (f:File) RETURN f.path AS p"))]
    eng = Engine(dbt, Settings())
    rng = random.Random(3)
    sessions = [f"s{i}" for i in range(a.sessions)]
    for s in sessions:
        eng.register(s)
        for _ in range(5):  # each session holds a few files
            eng.request(s, rng.choice(files))
    lat = []
    for _ in range(a.checks):
        t = time.perf_counter()
        eng.request(rng.choice(sessions), rng.choice(files), rng.choice(["edit", "edit", "interface"]))
        lat.append((time.perf_counter() - t) * 1000)
        if rng.random() < 0.05:
            eng.release(rng.choice(sessions))
    lat.sort()
    pct = lambda p: lat[min(len(lat) - 1, int(p * len(lat)))]
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(label)
    print(f"index {index_s:.1f}s; {a.checks} verdicts with {a.sessions} sessions: "
          f"p50 {pct(.5):.1f} ms, p95 {pct(.95):.1f} ms, max {lat[-1]:.1f} ms; peak RSS {rss:.0f} MB")
    dbt.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
