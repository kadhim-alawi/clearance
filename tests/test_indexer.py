from pathlib import Path

from clearance.indexer import IndexOptions, Resolver, index_repo, search_text, symbols_of
from clearance.store import Db

EXPECTED_IMPORTS = {
    ("api/routes.py", "api/session.py"),
    ("api/session.py", "auth/token.py"),
    ("billing/invoice.py", "billing/tax.py"),
    ("tests/test_session.py", "api/session.py"),
    ("tests/test_token.py", "auth/token.py"),
    ("ui/app.tsx", "ui/login.tsx"),
}


def index(root):
    db = Db(":memory:")
    return db, index_repo(db, root, IndexOptions(since="", salt="t"))


def test_sample_counts_are_exact(sample_repo):
    db, r = index(sample_repo)
    assert (r.files, r.folders, r.imports, r.commits) == (13, 5, 6, 35)
    got = {(x["a"], x["b"]) for x in db.run("MATCH (a:File)-[:IMPORTS]->(b:File) RETURN a.path AS a, b.path AS b")}
    assert got == EXPECTED_IMPORTS


def test_coupling_carries_evidence(sample_repo):
    db, _ = index(sample_repo)
    rows = {(x["a"], x["b"]): (x["why"], x["co"]) for x in db.run(
        "MATCH (a:File)-[c:COUPLED]->(b:File) RETURN a.path AS a, b.path AS b, c.why AS why, c.co_count AS co")}
    assert rows[("api/session.py", "auth/token.py")] == (["import", "co-change"], 9)
    assert rows[("api/routes.py", "api/session.py")] == (["import", "co-change"], 14)
    assert rows[("api/routes.py", "ui/login.tsx")] == (["co-change"], 6)   # history knows; no parser does
    assert ("ui/app.tsx", "ui/login.tsx") in rows                           # 3 shared commits: import only
    assert rows[("ui/app.tsx", "ui/login.tsx")] == (["import"], 0)
    # Every coupling edge states its evidence.
    assert not db.run("MATCH ()-[c:COUPLED]->() WHERE size(c.why) = 0 RETURN c")


def test_second_run_changes_nothing(sample_repo):
    db, r1 = index(sample_repo)
    before = db.run("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS n ORDER BY l")
    r2 = index_repo(db, sample_repo, IndexOptions(since="", salt="t"))
    after = db.run("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS n ORDER BY l")
    assert before == after and r1.as_dict()["coupled"] == r2.as_dict()["coupled"]


def test_authors_are_pseudonymised(sample_repo):
    db, _ = index(sample_repo)
    ids = [r["id"] for r in db.run("MATCH (a:Author) RETURN a.id AS id")]
    assert ids and all(i.startswith("a-") and "@" not in i for i in ids)
    props = db.run("MATCH (n) RETURN properties(n) AS p")
    assert not any("tollbooth.example" in str(r["p"]) for r in props)


def test_python_resolver():
    files = ["pkg/__init__.py", "pkg/a.py", "pkg/sub/__init__.py", "pkg/sub/b.py", "src/lib2/c.py", "top.py"]
    r = Resolver(files, Path("."))
    src = "import pkg.a\nfrom . import a\nfrom .sub import b\nfrom ..top import x\nfrom lib2.c import y\nimport os\n"
    got = {t for t, _, _ in r.resolve("python", "pkg/z.py", src)}
    assert got == {"pkg/a.py", "pkg/sub/b.py", "src/lib2/c.py", "top.py"}


def test_typescript_resolver():
    files = ["src/a.ts", "src/b/index.tsx", "src/c.ts", "src/d.js"]
    r = Resolver(files, Path("."))
    src = ("import { x } from './c';\nimport y from './b';\nexport * from './c.js';\n"
           "const z = require('./d');\nimport q from '@/c';\nimport r from 'react';\n")
    got = {(t, c) for t, c, _ in r.resolve("typescript", "src/a.ts", src)}
    assert ("src/c.ts", 1.0) in got and ("src/b/index.tsx", 1.0) in got and ("src/d.js", 1.0) in got


def test_go_and_rust_resolvers(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/app\n")
    files = ["go.mod", "cmd/main.go", "internal/store/db.go", "internal/store/db_test.go",
             "src/lib.rs", "src/engine/mod.rs", "src/engine/plan.rs", "src/util.rs"]
    r = Resolver(files, tmp_path)
    go = r.resolve("go", "cmd/main.go", 'package main\nimport (\n  "fmt"\n  "example.com/app/internal/store"\n)\n')
    assert [t for t, _, _ in go] == ["internal/store/db.go"]
    rs = {t for t, _, _ in r.resolve("rust", "src/lib.rs", "mod engine;\nmod util;\nuse crate::engine::plan::Plan;\n")}
    assert rs == {"src/engine/mod.rs", "src/util.rs", "src/engine/plan.rs"}


def test_symbols_and_search_text():
    syms = symbols_of("python", "def refresh_token(x):\n    pass\nclass SessionStore:\n    pass\n")
    assert syms == ["refresh_token", "SessionStore"]
    text = search_text("auth/token.py", syms)
    assert "refresh" in text.split() and "session" in text.split() and "store" in text.split()
