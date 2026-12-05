"""Materialise the bundled sample repository with a scripted git history.

The history is fixed, dated and replayed the same way on every machine, so the
co-change counts the demo relies on are real git data, not fixtures.
Each scripted commit touches exactly the files it names by updating a trailing
revision marker; the first commit adds the code as shipped.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from importlib import resources
from pathlib import Path

# (files touched, subject). With the initial commit, which adds every file, the
# shared-commit counts per pair are: api/routes.py + api/session.py 14,
# api/session.py + auth/token.py 9, api/routes.py + ui/login.tsx 6,
# billing/invoice.py + billing/tax.py 5, ui/app.tsx + ui/login.tsx 3, others 1.
HISTORY: list[tuple[list[str], str]] = (
    [(["api/routes.py", "api/session.py"], f"api: session route change {i + 1}") for i in range(13)]
    + [(["api/session.py", "auth/token.py"], f"auth: token handling in sessions {i + 1}") for i in range(8)]
    + [(["api/routes.py", "ui/login.tsx"], f"login: form and route move together {i + 1}") for i in range(5)]
    + [(["billing/invoice.py", "billing/tax.py"], f"billing: tax rule {i + 1}") for i in range(4)]
    + [(["ui/app.tsx", "ui/login.tsx"], f"ui: app shell {i + 1}") for i in range(2)]
    + [(["tests/test_token.py"], "tests: token cases"), (["README.md"], "docs: readme")]
)
# Interleave deterministically so the log reads like real work.
ORDER = sorted(range(len(HISTORY)), key=lambda i: ((i * 7919) % len(HISTORY), i))
AUTHORS = ["dev-a@tollbooth.example", "dev-b@tollbooth.example", "dev-c@tollbooth.example"]
START = 1_762_000_000  # 2025-11-01, a fixed epoch so every build is identical


def sample_source() -> Path:
    return Path(str(resources.files("clearance") / "samples" / "tollbooth"))


def _marker(path: str, n: int) -> str:
    return (f"// rev {n}\n" if path.endswith((".ts", ".tsx", ".js")) else
            f"<!-- rev {n} -->\n" if path.endswith(".md") else f"# rev {n}\n")


def _git(dest: Path, *args: str, when: int | None = None, email: str = AUTHORS[0]) -> None:
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": email.split("@")[0], "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": email.split("@")[0], "GIT_COMMITTER_EMAIL": email,
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    })
    if when is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"@{when} +0000"
    subprocess.run(["git", *args], cwd=dest, env=env, check=True, capture_output=True)


def build_sample(dest: Path) -> Path:
    """Create dest as a git repository holding tollbooth and its history."""
    dest = Path(dest)
    if dest.exists():
        # Git object files are read-only on Windows; clear the flag and retry.
        shutil.rmtree(dest, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
    shutil.copytree(sample_source(), dest, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    _git(dest, "init", "-q", "-b", "main")
    _git(dest, "add", "-A")
    _git(dest, "commit", "-q", "-m", "tollbooth: initial service", when=START)
    revs: dict[str, int] = {}
    for step, i in enumerate(ORDER):
        files, subject = HISTORY[i]
        for f in files:
            revs[f] = revs.get(f, 0) + 1
            p = dest / f
            text = p.read_text()
            lines = [ln for ln in text.splitlines(keepends=True)
                     if not ln.startswith(("# rev ", "// rev ", "<!-- rev "))]
            p.write_text("".join(lines) + _marker(f, revs[f]))
        _git(dest, "add", *files)
        _git(dest, "commit", "-q", "-m", subject, when=START + 3600 * (step + 1),
             email=AUTHORS[step % len(AUTHORS)])
    return dest
