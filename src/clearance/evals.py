"""Experiment E1: does the graph see coupled work that a lock cannot?

Method (a temporal holdout, so the graph is never scored on the data it was built from):

1. Pick a cutoff at 80% of a repository's non-merge history. Index the repository
   as it stood at the cutoff: files, imports and co-change history up to then.
2. Ground truth comes from the future, the commits after the cutoff:
   - coupled work: two different files that a later, task-sized commit (2 to
     10 files) changed together: had two agents split that commit, their work
     was coupled;
   - independent work: two files, chosen at random with a fixed seed, that no
     later commit changed together.
3. Each detector says whether it would have warned two agents working on the
   two files at the same time. Recall is measured on coupled work; the false
   alarm rate on independent work.

Detectors: a file lock (path equality), a folder lock (same directory), and
Clearance's graph at radius 1 and 2, with ablations using only import edges or
only history edges. Pairs whose files did not exist at the cutoff are skipped.
"""
from __future__ import annotations

import posixpath
import random
import shutil
import subprocess
import tempfile
from pathlib import Path

from .indexer import IndexOptions, index_repo
from .paths import git
from .store import Db

DETECTORS = [
    ("File lock (same path)", None),
    ("Folder lock (same directory)", None),
    ("Clearance, imports only, 2 hops", "EXISTS { (a)-[c:COUPLED WHERE 'import' IN c.why]-{1,2}(b) }"),
    ("Clearance, history only, 2 hops", "EXISTS { (a)-[c:COUPLED WHERE 'co-change' IN c.why]-{1,2}(b) }"),
    ("Clearance, 1 hop", "EXISTS { (a)-[:COUPLED]-(b) }"),
    ("Clearance, 2 hops (default)", "EXISTS { (a)-[:COUPLED]-{1,2}(b) }"),
]


def _commits(root: Path, rev_range: str | None = None) -> list[tuple[str, list[str]]]:
    args = ["log", "--no-merges", "--no-renames", "--name-only", "--format=%x1e%H", "--reverse"]
    if rev_range:
        args.append(rev_range)
    out = git(args, root)
    res = []
    for chunk in out.split("\x1e"):
        lines = [ln.strip() for ln in chunk.strip().splitlines() if ln.strip()]
        if lines:
            res.append((lines[0], lines[1:]))
    return res


def run_e1(repo: str | None, max_pairs: int = 400, seed: int = 7, cutoff_frac: float = 0.8,
           max_commit_files: int = 50, min_co_change: int = 5, max_truth_files: int = 10) -> dict:
    from .sample import build_sample
    tmp = Path(tempfile.mkdtemp(prefix="clearance-e1-"))
    try:
        if repo is None:
            root = build_sample(tmp / "tollbooth")
            name = "tollbooth (bundled sample; synthetic history)"
        else:
            root = Path(repo).resolve()
            name = root.name
        history = _commits(root)
        if len(history) < 20:
            raise RuntimeError("E1 needs a repository with at least 20 non-merge commits")
        cut_idx = int(len(history) * cutoff_frac)
        cutoff = history[cut_idx - 1][0]
        wt = tmp / "at-cutoff"
        git(["worktree", "add", "--detach", "-q", str(wt), cutoff], root)
        try:
            db = Db(":memory:")
            res = index_repo(db, wt, IndexOptions(since="", min_co_change=min_co_change, salt="e1",
                                                  max_commit_files=max_commit_files))
            files = sorted(r["path"] for r in db.run("MATCH (f:File) RETURN f.path AS path"))
            present = set(files)
            future = history[cut_idx:]
            together: set[tuple[str, str]] = set()
            future_commits = 0
            for _, changed in future:
                live = sorted({f for f in changed if f in present})
                if 2 <= len(changed) <= max_truth_files and len(live) >= 2:
                    future_commits += 1
                    for i, a in enumerate(live):
                        for b in live[i + 1:]:
                            together.add((a, b))
            rng = random.Random(seed)
            positives = sorted(together)
            rng.shuffle(positives)
            positives = positives[:max_pairs]
            negatives: set[tuple[str, str]] = set()
            attempts = 0
            while len(negatives) < len(positives) and attempts < 200 * max_pairs and len(files) > 2:
                attempts += 1
                a, b = sorted(rng.sample(files, 2))
                if (a, b) not in together:
                    negatives.add((a, b))
            negatives_l = sorted(negatives)

            def detect(pairs: list[tuple[str, str]]) -> dict[str, int]:
                counts = {n: 0 for n, _ in DETECTORS}
                if not pairs:
                    return counts
                counts["File lock (same path)"] = sum(1 for a, b in pairs if a == b)
                counts["Folder lock (same directory)"] = sum(
                    1 for a, b in pairs if posixpath.dirname(a) == posixpath.dirname(b))
                rows = [{"a": a, "b": b} for a, b in pairs]
                cols = ", ".join(f"{expr} AS d{i}" for i, (_, expr) in enumerate(DETECTORS) if expr)
                out = db.run(f"UNWIND $rows AS r MATCH (a:File {{path: r.a}}), (b:File {{path: r.b}}) RETURN {cols}",
                             {"rows": rows})
                for i, (n, expr) in enumerate(DETECTORS):
                    if expr:
                        counts[n] = sum(1 for r in out if r[f"d{i}"])
                return counts

            pos, neg = detect(positives), detect(negatives_l)
            db.close()
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=root, capture_output=True)
        def pct(x: int, n: int) -> str:
            return f"{100 * x / n:.0f}% ({x}/{n})" if n else "n/a"
        rows = [[n, pct(pos[n], len(positives)), pct(neg[n], len(negatives_l))] for n, _ in DETECTORS]
        table_lines = [f"E1 on {name}: cutoff {cutoff[:10]} after {cut_idx} of {len(history)} commits; "
                       f"graph at cutoff has {res.files} files, {res.coupled} coupling edges.",
                       f"Ground truth from {future_commits} later commits of 2 to {max_truth_files} files: {len(positives)} coupled pairs, "
                       f"{len(negatives_l)} independent pairs (seed {seed}).", ""]
        w = max(len(r[0]) for r in rows)
        table_lines.append(f"{'Detector':{w}}  {'Warns on coupled work':>22}  {'False alarms':>14}")
        for r in rows:
            table_lines.append(f"{r[0]:{w}}  {r[1]:>22}  {r[2]:>14}")
        return {
            "repo": name, "cutoff": cutoff, "commits": len(history), "cutoff_index": cut_idx,
            "future_commits": future_commits, "files_at_cutoff": res.files, "coupling_edges": res.coupled,
            "positives": len(positives), "negatives": len(negatives_l), "seed": seed,
            "detectors": [{"name": n, "recall": pos[n], "false_alarms": neg[n]} for n, _ in DETECTORS],
            "columns": ["Detector", "Warns on coupled work", "False alarms on independent work"],
            "rows": rows, "table": "\n".join(table_lines),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
