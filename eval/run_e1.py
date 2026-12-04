"""Reproduce experiment E1 on four public repositories, each pinned to a commit.

    python eval/run_e1.py            # clones into eval/.repos (about 60 MB) and runs
    python eval/run_e1.py --offline  # reuse existing clones only

Writes eval/results/e1.json, eval/results/e1.md and the Tower's Evidence tab data.
Only aggregate counts are written: no author names, emails or file contents.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from clearance.evals import run_e1  # noqa: E402

REPOS = [
    ("flask", "https://github.com/pallets/flask", "49943b5a94413a530761350f04e896f76e8d620e", "Python"),
    ("requests", "https://github.com/psf/requests", "76dfda3dbbe33933fa68700320ad889a3b97aa6a", "Python"),
    ("relate", "https://github.com/relatedb/relate", "124ea88954fc7212e7265220343e0ac7247a6034", "Rust"),
    ("got", "https://github.com/sindresorhus/got", "c196ad006b5c5c21717bafb93a384e68d2f33998", "TypeScript"),
]
METHOD = (
    "A temporal holdout, so the graph is never scored on the data it was built from. Each repository is indexed "
    "as it stood at 80% of its non-merge history: files, imports and co-change counts up to then. Ground truth "
    "comes from the later commits. Two different files changed together by a later task-sized commit (2 to 10 "
    "files) count as coupled work: had two agents split that commit, their work was coupled. Pairs of files that "
    "no later commit changed together, sampled with a fixed seed, count as independent work. Each detector says "
    "whether it would have warned two agents working on the two files at once. Up to 400 pairs of each kind per "
    "repository.")
LIMITS = (
    "Changing together later is a proxy for coupled work, not proof of a conflict. A file lock scores zero on "
    "cross-file pairs by construction. Import resolution is heuristic. The false-alarm column matters as much as "
    "recall: on got, Clearance at two hops warns on a quarter of independent pairs.")


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--cache", default=str(HERE / ".repos"))
    a = ap.parse_args()
    cache = Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    results, md = [], ["# E1 results", "", METHOD, ""]
    for name, url, sha, lang in REPOS:
        d = cache / name
        if not d.exists():
            if a.offline:
                print(f"skip {name}: no clone")
                continue
            print(f"cloning {url}")
            git("clone", "-q", "--filter=blob:none", url, str(d))
        git("checkout", "-q", "--detach", sha, cwd=d)
        out = run_e1(str(d))
        out.update({"repo": name, "url": url, "pinned": sha, "language": lang})
        results.append(out)
        print(out["table"], "\n")
        md += [f"## {name} ({lang}) at `{sha[:12]}`", "", "```text", out["table"], "```", ""]
    md += ["## Limits", "", LIMITS, "", "Reproduce: `python eval/run_e1.py`", ""]
    (HERE / "results" / "e1.json").write_text(json.dumps(results, indent=2) + "\n")
    (HERE / "results" / "e1.md").write_text("\n".join(md))
    # The Tower's Evidence tab: one summary table across repositories.
    det = [d["name"] for d in results[0]["detectors"]] if results else []
    rows = []
    for dn in det:
        row = [dn]
        for r in results:
            d = next(x for x in r["detectors"] if x["name"] == dn)
            row.append(f"{100 * d['recall'] / r['positives']:.0f}% / {100 * d['false_alarms'] / r['negatives']:.0f}%")
        rows.append(row)
    evidence = {"experiments": [{
        "title": "E1: warnings on coupled work, and false alarms on independent work",
        "method": METHOD, "limits": LIMITS, "command": "python eval/run_e1.py",
        "columns": ["Detector"] + [f"{r['repo']} ({r['language']}): coupled / false alarm" for r in results],
        "rows": rows}]}
    (HERE.parent / "src" / "clearance" / "web" / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
