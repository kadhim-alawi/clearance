"""Turn a git repository into the code half of the graph.

Writes File, Folder, Commit and Author nodes, and IMPORTS, CO_CHANGED,
TOUCHED, AUTHORED and CONTAINS relationships, then derives COUPLED: the only
edge the verdict walks. File contents never enter the store; only paths,
symbol names, commit subjects and salted hashes of author emails do.

Import resolution is deliberately heuristic and language-agnostic in shape:
each resolver maps a specifier to a path in the tree and states a confidence.
Co-change history is the backstop for everything a parser misses.
"""
from __future__ import annotations

import hashlib
import os
import posixpath
import re
import secrets
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .paths import RepoPaths, git
from .store import Db, ensure_schema

LANGS = {
    ".py": "python", ".pyi": "python",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".go": "go", ".rs": "rust",
}
JS_EXTS = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".d.ts"]
MAX_SOURCE_BYTES = 1_000_000
BATCH = 2000


@dataclass
class IndexOptions:
    since: str = "12 months ago"
    max_commit_files: int = 50       # skip mass reformatting commits, as git-to-graph does
    min_co_change: int = 5
    max_files: int = 50_000
    salt: str = ""


@dataclass
class IndexResult:
    files: int = 0
    folders: int = 0
    imports: int = 0
    commits: int = 0
    co_changed: int = 0
    coupled: int = 0
    unparsed: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def as_dict(self) -> dict:
        return {
            "files": self.files, "folders": self.folders, "imports": self.imports,
            "commits": self.commits, "co_changed": self.co_changed,
            "coupled": self.coupled, "unparsed": len(self.unparsed),
            "seconds": round(self.seconds, 2),
        }


# --------------------------------------------------------------------------- files

def list_files(root: Path) -> list[str]:
    out = git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"], root)
    files = sorted({p for p in out.split("\0") if p})
    return [f for f in files if (root / f).is_file()]


def lang_of(path: str) -> str:
    if path.endswith(".d.ts"):
        return "typescript"
    return LANGS.get(posixpath.splitext(path)[1], "")


def read_source(root: Path, path: str) -> str | None:
    p = root / path
    try:
        if p.stat().st_size > MAX_SOURCE_BYTES:
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


# --------------------------------------------------------------------------- symbols

SYMBOL_PATTERNS = {
    "python": re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)", re.M),
    "typescript": re.compile(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?|class|interface|type|enum|const|let)\s+([A-Za-z_$][\w$]*)",
        re.M),
    "go": re.compile(r"^\s*(?:func(?:\s*\([^)]*\))?|type)\s+([A-Za-z_]\w*)", re.M),
    "rust": re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|type|mod)\s+([A-Za-z_]\w*)", re.M),
}
SYMBOL_PATTERNS["javascript"] = SYMBOL_PATTERNS["typescript"]


def symbols_of(lang: str, src: str) -> list[str]:
    pat = SYMBOL_PATTERNS.get(lang)
    if not pat:
        return []
    seen: dict[str, None] = {}
    for m in pat.finditer(src):
        seen.setdefault(m.group(1), None)
        if len(seen) >= 200:
            break
    return list(seen)


def search_text(path: str, symbols: list[str]) -> str:
    """Words for the full-text index: path segments, then symbols split at case and underscores."""
    words = re.split(r"[/._\-]+", path)
    for s in symbols:
        words.append(s)
        words.extend(w for w in re.split(r"_|(?<=[a-z0-9])(?=[A-Z])", s) if w)
    return " ".join(w.lower() for w in words if w)


# --------------------------------------------------------------------------- imports

class Resolver:
    """Resolves import specifiers to repository paths, with a confidence."""

    def __init__(self, files: list[str], root: Path):
        self.files = set(files)
        self.root = root
        self.by_dir: dict[str, list[str]] = defaultdict(list)
        for f in files:
            self.by_dir[posixpath.dirname(f)].append(f)
        self.py_roots = [""] + sorted({r for r in ("src", "lib", "python") if any(f.startswith(r + "/") for f in files)})
        self.go_module, self.go_root = self._go_module()
        self.ts_aliases = {"@/": "src/", "~/": "src/"}

    # Python ---------------------------------------------------------------
    PY_IMPORT = re.compile(r"^\s*import\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)", re.M)
    PY_FROM = re.compile(r"^\s*from\s+(\.*)([\w.]*)\s+import\s+(\([^)]*\)|[^\n#]+)", re.M)

    def _py_module(self, dotted: str, base: str | None = None) -> str | None:
        parts = [p for p in dotted.split(".") if p]
        roots = [base] if base is not None else self.py_roots
        for r in roots:
            stem = posixpath.join(r, *parts) if parts else r
            for cand in (stem + ".py", stem + ".pyi", posixpath.join(stem, "__init__.py")):
                cand = cand.lstrip("/")
                if cand in self.files:
                    return cand
        return None

    def python(self, path: str, src: str) -> list[tuple[str, float, int]]:
        out = []
        for m in self.PY_IMPORT.finditer(src):
            line = src.count("\n", 0, m.start()) + 1
            for item in m.group(1).split(","):
                mod = item.strip().split()[0]
                hit = self._py_module(mod)
                if hit:
                    out.append((hit, 1.0, line))
        for m in self.PY_FROM.finditer(src):
            line = src.count("\n", 0, m.start()) + 1
            dots, mod = m.group(1), m.group(2)
            names = [n.strip().split()[0] for n in m.group(3).strip("() \n").split(",") if n.strip()]
            if dots:
                base = posixpath.dirname(path)
                for _ in range(len(dots) - 1):
                    base = posixpath.dirname(base)
                hit = self._py_module(mod, base) if mod else None
                found_sub = False
                for n in names:
                    sub = self._py_module(f"{mod}.{n}" if mod else n, base)
                    if sub:
                        out.append((sub, 1.0, line))
                        found_sub = True
                if hit and not (found_sub and hit.endswith("__init__.py")):
                    out.append((hit, 1.0, line))
            else:
                hit = self._py_module(mod)
                found_sub = False
                for n in names:
                    sub = self._py_module(f"{mod}.{n}")
                    if sub:
                        out.append((sub, 1.0, line))
                        found_sub = True
                if hit and not (found_sub and hit.endswith("__init__.py")):
                    out.append((hit, 1.0, line))
        return out

    # JavaScript and TypeScript -------------------------------------------
    JS_SPEC = re.compile(
        r"""(?:import\s+(?:type\s+)?(?:[\w*${}\s,]+\s+from\s+)?|export\s+(?:type\s+)?[\w*${}\s,]+\s+from\s+|require\s*\(\s*|import\s*\(\s*)['"]([^'"]+)['"]""")

    def _js_file(self, stem: str) -> str | None:
        stem = posixpath.normpath(stem)
        if stem in self.files:
            return stem
        root, ext = posixpath.splitext(stem)
        if ext in (".js", ".jsx", ".mjs", ".cjs"):  # TS sources imported with a .js suffix
            for e in (".ts", ".tsx", ".mts", ".cts"):
                if root + e in self.files:
                    return root + e
        for e in JS_EXTS:
            if stem + e in self.files:
                return stem + e
        for e in JS_EXTS:
            cand = posixpath.join(stem, "index" + e)
            if cand in self.files:
                return cand
        return None

    def javascript(self, path: str, src: str) -> list[tuple[str, float, int]]:
        out = []
        for m in self.JS_SPEC.finditer(src):
            spec = m.group(1)
            line = src.count("\n", 0, m.start()) + 1
            if spec.startswith("."):
                hit = self._js_file(posixpath.join(posixpath.dirname(path), spec))
                if hit:
                    out.append((hit, 1.0, line))
                continue
            for alias, target in self.ts_aliases.items():
                if spec.startswith(alias):
                    hit = self._js_file(target + spec[len(alias):])
                    if hit:
                        out.append((hit, 0.6, line))
        return out

    # Go -----------------------------------------------------------------
    GO_IMPORT_BLOCK = re.compile(r"^import\s*\(([^)]*)\)", re.M | re.S)
    GO_IMPORT_ONE = re.compile(r'^import\s+(?:\w+\s+)?"([^"]+)"', re.M)

    def _go_module(self) -> tuple[str, str]:
        for f in sorted(self.files, key=lambda x: x.count("/")):
            if posixpath.basename(f) == "go.mod":
                try:
                    text = (self.root / f).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                m = re.search(r"^module\s+(\S+)", text, re.M)
                if m:
                    return m.group(1), posixpath.dirname(f)
        return "", ""

    def go(self, path: str, src: str) -> list[tuple[str, float, int]]:
        if not self.go_module:
            return []
        specs: list[tuple[str, int]] = []
        for m in self.GO_IMPORT_BLOCK.finditer(src):
            base_line = src.count("\n", 0, m.start()) + 1
            for i, ln in enumerate(m.group(1).splitlines()):
                q = re.search(r'"([^"]+)"', ln)
                if q:
                    specs.append((q.group(1), base_line + i))
        for m in self.GO_IMPORT_ONE.finditer(src):
            specs.append((m.group(1), src.count("\n", 0, m.start()) + 1))
        out = []
        for spec, line in specs:
            if spec == self.go_module or spec.startswith(self.go_module + "/"):
                d = posixpath.join(self.go_root, spec[len(self.go_module):].lstrip("/")).strip("/")
                pkg = [f for f in self.by_dir.get(d, []) if f.endswith(".go") and not f.endswith("_test.go")]
                for f in pkg[:20]:
                    out.append((f, 0.8, line))
        return out

    # Rust ---------------------------------------------------------------
    RS_MOD = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;", re.M)
    RS_USE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+(crate|super|self)::([\w:]+)", re.M)

    def _rs_crate_root(self, path: str) -> str:
        d = posixpath.dirname(path)
        while d:
            if posixpath.basename(d) == "src":
                return d
            d = posixpath.dirname(d)
        return "src" if path.startswith("src/") else posixpath.dirname(path)

    def _rs_mod_dir(self, path: str) -> str:
        base = posixpath.basename(path)
        d = posixpath.dirname(path)
        if base in ("mod.rs", "lib.rs", "main.rs"):
            return d
        return posixpath.join(d, posixpath.splitext(base)[0])

    def _rs_find(self, d: str, parts: list[str]) -> str | None:
        for n in range(len(parts), 0, -1):
            stem = posixpath.join(d, *parts[:n])
            for cand in (stem + ".rs", posixpath.join(stem, "mod.rs")):
                if cand in self.files:
                    return cand
        return None

    def rust(self, path: str, src: str) -> list[tuple[str, float, int]]:
        out = []
        for m in self.RS_MOD.finditer(src):
            hit = self._rs_find(self._rs_mod_dir(path), [m.group(1)])
            if hit:
                out.append((hit, 1.0, src.count("\n", 0, m.start()) + 1))
        for m in self.RS_USE.finditer(src):
            kind, rest = m.group(1), [p for p in m.group(2).split("::") if p]
            if kind == "crate":
                d = self._rs_crate_root(path)
            elif kind == "self":
                d = self._rs_mod_dir(path)
            else:
                d = posixpath.dirname(self._rs_mod_dir(path))
            hit = self._rs_find(d, rest)
            if hit and hit != path:
                out.append((hit, 0.8, src.count("\n", 0, m.start()) + 1))
        return out

    def resolve(self, lang: str, path: str, src: str) -> list[tuple[str, float, int]]:
        fn = {"python": self.python, "typescript": self.javascript,
              "javascript": self.javascript, "go": self.go, "rust": self.rust}.get(lang)
        if not fn:
            return []
        best: dict[str, tuple[float, int]] = {}
        for target, conf, line in fn(path, src):
            if target == path:
                continue
            if target not in best or conf > best[target][0]:
                best[target] = (conf, line)
        return [(t, c, ln) for t, (c, ln) in sorted(best.items())]


# --------------------------------------------------------------------------- history

def read_history(root: Path, opts: IndexOptions) -> list[dict]:
    fmt = "%x1e%H%x1f%at%x1f%ae%x1f%s"
    args = ["log", "--no-merges", "--name-only", f"--format={fmt}", "--no-renames"]
    if opts.since:
        args.append(f"--since={opts.since}")
    try:
        out = git(args, root)
    except RuntimeError:
        return []  # a repository with no commits yet
    commits = []
    for chunk in out.split("\x1e"):
        if not chunk.strip():
            continue
        head, _, body = chunk.partition("\n")
        parts = head.split("\x1f")
        if len(parts) < 4:
            continue
        sha, at, email, subject = parts[0], int(parts[1]), parts[2], parts[3]
        files = [ln.strip() for ln in body.splitlines() if ln.strip()]
        commits.append({"sha": sha, "at": at, "email": email, "subject": subject[:200], "files": files})
    return commits


def author_id(email: str, salt: str) -> str:
    return "a-" + hashlib.sha256((salt + email.lower()).encode()).hexdigest()[:12]


def iso(ts: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def load_salt(repo: RepoPaths) -> str:
    p = repo.home / "salt"
    try:
        return p.read_text().strip()
    except OSError:
        repo.home.mkdir(parents=True, exist_ok=True)
        salt = secrets.token_hex(16)
        p.write_text(salt)
        return salt


# --------------------------------------------------------------------------- write

def _batches(rows: list, size: int = BATCH):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


def index_repo(db: Db, root: Path, opts: IndexOptions | None = None, progress=None) -> IndexResult:
    """Index the worktree at root. Idempotent: a second run changes nothing."""
    opts = opts or IndexOptions()
    t0 = time.perf_counter()
    say = progress or (lambda *_: None)
    ensure_schema(db)
    res = IndexResult()

    files = list_files(root)
    if len(files) > opts.max_files:
        raise RuntimeError(
            f"{len(files)} files is above the tested limit of {opts.max_files}; "
            "pass --max-files to index anyway")
    resolver = Resolver(files, root)
    say(f"files: {len(files)}")

    file_rows, import_rows = [], []
    for path in files:
        lang = lang_of(path)
        syms: list[str] = []
        src = read_source(root, path) if lang else None
        if lang and src is None:
            res.unparsed.append(path)
        if src is not None:
            syms = symbols_of(lang, src)
            try:
                for target, conf, line in resolver.resolve(lang, path, src):
                    import_rows.append({"a": path, "b": target, "c": conf, "line": line})
            except Exception:  # a parser failure keeps the file, with no import edges
                res.unparsed.append(path)
        file_rows.append({
            "path": path, "name": posixpath.basename(path), "lang": lang,
            "loc": src.count("\n") + 1 if src else 0,
            "symbols": search_text(path, syms), "symbol_names": syms[:50],
        })
    res.files = len(file_rows)
    res.imports = len(import_rows)

    folders = sorted({posixpath.dirname(f) for f in files} - {""})
    all_folders: set[str] = set()
    for d in folders:
        while d:
            all_folders.add(d)
            d = posixpath.dirname(d)
    folder_rows = [{"path": d, "name": posixpath.basename(d), "parent": posixpath.dirname(d)}
                   for d in sorted(all_folders)]
    res.folders = len(folder_rows)

    commits = read_history(root, opts)
    present = set(files)
    co: Counter = Counter()
    co_last: dict[tuple[str, str], int] = {}
    commit_rows, touched_rows = [], []
    authors: dict[str, str] = {}
    for c in commits:
        aid = authors.setdefault(c["email"], author_id(c["email"], opts.salt))
        live = sorted({f for f in c["files"] if f in present})
        commit_rows.append({"sha": c["sha"], "subject": c["subject"], "at": iso(c["at"]),
                            "n": len(c["files"]), "author": aid})
        for f in live:
            touched_rows.append({"sha": c["sha"], "path": f})
        if 2 <= len(c["files"]) <= opts.max_commit_files:
            for i, a in enumerate(live):
                for b in live[i + 1:]:
                    co[(a, b)] += 1
                    co_last[(a, b)] = max(co_last.get((a, b), 0), c["at"])
    co_rows = [{"a": a, "b": b, "n": n, "last": iso(co_last[(a, b)])} for (a, b), n in sorted(co.items())]
    res.commits = len(commit_rows)
    res.co_changed = len(co_rows)
    say(f"imports: {res.imports}, commits: {res.commits}, co-change pairs: {res.co_changed}")

    def write(d: Db) -> None:
        # Raw evidence is rebuilt from scratch; files are merged so claims keep their targets.
        for rel in ("IMPORTS", "CO_CHANGED", "COUPLED", "TOUCHED", "AUTHORED", "CONTAINS"):
            d.run(f"MATCH ()-[r:{rel}]->() DELETE r")
        d.run("MATCH (c:Commit) DELETE c")
        d.run("MATCH (a:Author) DELETE a")
        d.run("MATCH (f:File) SET f.deleted = true")
        for b in _batches(file_rows):
            d.run("""UNWIND $rows AS r
                     MERGE (f:File {path: r.path})
                     SET f.name = r.name, f.lang = r.lang, f.loc = r.loc, f.symbols = r.symbols,
                         f.symbol_names = r.symbol_names, f.deleted = false, f.unindexed = false""",
                  {"rows": b})
        for b in _batches(folder_rows):
            d.run("UNWIND $rows AS r MERGE (x:Folder {path: r.path}) SET x.name = r.name", {"rows": b})
        d.run("""MATCH (x:Folder) WHERE NOT EXISTS { MATCH (f:File) WHERE f.path STARTS WITH x.path + '/' AND NOT f.deleted }
                 DETACH DELETE x""")
        for b in _batches(folder_rows):
            d.run("""UNWIND $rows AS r WITH r WHERE r.parent <> ''
                     MATCH (p:Folder {path: r.parent}), (c:Folder {path: r.path}) CREATE (p)-[:CONTAINS]->(c)""",
                  {"rows": b})
        file_dirs = [{"path": r["path"], "dir": posixpath.dirname(r["path"])} for r in file_rows]
        for b in _batches(file_dirs):
            d.run("""UNWIND $rows AS r WITH r WHERE r.dir <> ''
                     MATCH (p:Folder {path: r.dir}), (f:File {path: r.path}) CREATE (p)-[:CONTAINS]->(f)""",
                  {"rows": b})
        for b in _batches(import_rows):
            d.run("""UNWIND $rows AS r MATCH (a:File {path: r.a}), (b:File {path: r.b})
                     CREATE (a)-[:IMPORTS {confidence: r.c, line: r.line}]->(b)""", {"rows": b})
        for b in _batches(sorted(set(authors.values()))):
            d.run("UNWIND $rows AS id MERGE (:Author {id: id})", {"rows": b})
        for b in _batches(commit_rows):
            d.run("""UNWIND $rows AS r
                     CREATE (c:Commit {sha: r.sha, subject: r.subject, authored_at: datetime(r.at), files_changed: r.n})
                     WITH c, r MATCH (a:Author {id: r.author}) CREATE (a)-[:AUTHORED]->(c)""", {"rows": b})
        for b in _batches(touched_rows):
            d.run("""UNWIND $rows AS r MATCH (c:Commit {sha: r.sha}), (f:File {path: r.path})
                     CREATE (c)-[:TOUCHED]->(f)""", {"rows": b})
        for b in _batches(co_rows):
            d.run("""UNWIND $rows AS r MATCH (a:File {path: r.a}), (b:File {path: r.b})
                     CREATE (a)-[:CO_CHANGED {count: r.n, last_at: datetime(r.last)}]->(b)""", {"rows": b})
        d.script("coupled_derive", {"min": opts.min_co_change})
        # Deleted files with no claim history carry no information; drop them.
        d.run("MATCH (f:File) WHERE f.deleted AND NOT EXISTS { MATCH (f)<-[:ON]-(:Claim) } DETACH DELETE f")
        d.run("""MERGE (m:Meta {key: 'index'})
                 SET m.root_name = $root, m.indexed_at = datetime($now), m.files = $files,
                     m.min_co_change = $min, m.since = $since""",
              {"root": root.name, "files": len(file_rows), "min": opts.min_co_change, "since": opts.since,
               "now": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})

    # Each batch commits on its own, which keeps every commit far below Relate's
    # 64 MiB cap. The code map is derived data, so a failed run is simply re-run.
    write(db)
    res.coupled = db.run("MATCH ()-[c:COUPLED]->() RETURN count(c) AS n")[0]["n"]
    res.seconds = time.perf_counter() - t0
    say(f"coupled edges: {res.coupled}")
    return res
