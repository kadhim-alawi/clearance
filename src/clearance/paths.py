"""Where a repository's Clearance data lives.

Everything sits in the git common directory, which every worktree of a
repository shares and git never tracks: ``<common-dir>/clearance/``.
This module imports nothing heavy, because the hook client uses it on every edit.
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path


def git(args: list[str], cwd: str | os.PathLike, check: bool = True) -> str:
    out = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    if check and out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout


@dataclass(frozen=True)
class RepoPaths:
    toplevel: Path        # the worktree we were asked about
    common_dir: Path      # shared .git directory

    @property
    def home(self) -> Path:
        return self.common_dir / "clearance"

    @property
    def store(self) -> Path:
        return self.home / "graph"

    @property
    def daemon_file(self) -> Path:
        return self.home / "daemon.json"

    @property
    def log_file(self) -> Path:
        return self.home / "daemon.log"

    @property
    def config_file(self) -> Path:
        return self.home / "config.json"

    @property
    def main_worktree(self) -> Path:
        # The common dir of a normal repository is <main worktree>/.git
        if self.common_dir.name == ".git":
            return self.common_dir.parent
        return self.toplevel

    def daemon_info(self) -> dict | None:
        try:
            return json.loads(self.daemon_file.read_text())
        except (OSError, ValueError):
            return None


def find_repo(start: str | os.PathLike = ".") -> RepoPaths:
    start = Path(start).resolve()
    if start.is_file():
        start = start.parent
    while not start.exists():
        start = start.parent
    top = git(["rev-parse", "--show-toplevel"], start).strip()
    common = git(["rev-parse", "--git-common-dir"], start).strip()
    common_path = Path(common)
    if not common_path.is_absolute():
        common_path = (start / common_path).resolve()
    return RepoPaths(Path(top).resolve(), common_path.resolve())


def branch_of(worktree: str | os.PathLike) -> str:
    try:
        return git(["rev-parse", "--abbrev-ref", "HEAD"], worktree).strip()
    except RuntimeError:
        return ""


def rel_path(file_path: str, cwd: str | None = None) -> tuple[str, RepoPaths] | None:
    """Map a path as an agent host sends it to a repo-relative, forward-slash path.

    Every worktree maps the same file to the same path, which is what lets two
    worktrees collide in the graph.
    """
    p = Path(file_path)
    if not p.is_absolute():
        p = Path(cwd or os.getcwd()) / p
    p = Path(os.path.normpath(str(p)))
    try:
        repo = find_repo(p.parent)
    except RuntimeError:
        return None
    try:
        rel = p.resolve().relative_to(repo.toplevel) if p.exists() else p.relative_to(repo.toplevel)
    except ValueError:
        try:
            rel = p.relative_to(repo.toplevel)
        except ValueError:
            return None
    return rel.as_posix(), repo
