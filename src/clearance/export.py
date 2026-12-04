"""Copy a store into a single `.rl` file (or back), and write a Cypher seed.

The live store is a directory so other processes can open it read-only while
the daemon writes. A finished session is better as one file: it can be
committed, attached to a pull request, or opened with `relate` directly.
"""
from __future__ import annotations

import json
import math
import re
import shutil
from datetime import date, datetime, time as dtime
from pathlib import Path

import relate

from .store import Db, ensure_schema

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _labels_ok(labels: list[str]) -> list[str]:
    for lab in labels:
        if not IDENT.match(lab):
            raise ValueError(f"unexpected label {lab!r}")
    return labels


TEMPORAL_KINDS = ("datetime", "date", "localdatetime", "time", "localtime", "duration")
RESTORE = """UNWIND $rows AS r MATCH (n:_Copy {_xid: r.id})
SET n[r.key] = CASE r.kind WHEN 'datetime' THEN datetime(r.text) WHEN 'date' THEN date(r.text)
  WHEN 'localdatetime' THEN localdatetime(r.text) WHEN 'time' THEN time(r.text)
  WHEN 'localtime' THEN localtime(r.text) WHEN 'duration' THEN duration(r.text) END"""


def _split(owner: str, props: dict, out: list) -> dict:
    """Pass plain values through; queue engine-native temporals to be rebuilt from text.

    Relate returns nanosecond-precision temporals as its own Temporal type,
    which cannot travel back as a parameter, so they are restored in Cypher.
    """
    plain = {}
    for k, v in (props or {}).items():
        kind = getattr(v, "kind", None)
        if kind in TEMPORAL_KINDS and hasattr(v, "text"):
            out.append({"id": owner, "key": k, "kind": kind, "text": v.text})
        elif isinstance(v, relate.Duration):
            secs = v.seconds + v.days * 86400
            out.append({"id": owner, "key": k, "kind": "duration",
                        "text": f"P{v.months}M0DT{secs}.{v.nanoseconds:09d}S"})
        else:
            plain[k] = v
    return plain


def copy_store(src: Db, dest_path: str, batch: int = 1000) -> dict:
    """Copy every node and relationship from src into a fresh store at dest_path."""
    p = Path(dest_path)
    if p.exists():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    dest = Db(dest_path)
    try:
        ensure_schema(dest)
        dest.run("CREATE INDEX copy_xid IF NOT EXISTS FOR (n:_Copy) ON (n._xid)")
        nodes = src.run("MATCH (n) RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props")
        temporals: list[dict] = []
        for i in range(0, len(nodes), batch):
            rows = [{"id": n["id"], "labels": _labels_ok(list(n["labels"])) + ["_Copy"],
                     "props": _split(n["id"], n["props"], temporals)}
                    for n in nodes[i:i + batch]]
            dest.run("UNWIND $rows AS r CREATE (n) SET n:$(r.labels) SET n += r.props SET n._xid = r.id",
                     {"rows": rows})
        for i in range(0, len(temporals), batch):
            dest.run(RESTORE, {"rows": temporals[i:i + batch]})
        rels = src.run("""MATCH (a)-[r]->(b)
                          RETURN elementId(a) AS a, elementId(b) AS b, type(r) AS t, properties(r) AS props""")
        by_type: dict[str, list] = {}
        for r in rels:
            if not IDENT.match(r["t"]):
                raise ValueError(f"unexpected relationship type {r['t']!r}")
            rel_temporals: list = []
            props = _split("", r["props"], rel_temporals)
            if rel_temporals:  # no relationship Clearance writes has one; keep them as text
                props.update({t["key"]: t["text"] for t in rel_temporals})
            by_type.setdefault(r["t"], []).append({"a": r["a"], "b": r["b"], "props": props})
        for t, rows in sorted(by_type.items()):
            for i in range(0, len(rows), batch):
                dest.run(f"""UNWIND $rows AS r
                             MATCH (a:_Copy {{_xid: r.a}}), (b:_Copy {{_xid: r.b}})
                             CREATE (a)-[x:{t}]->(b) SET x += r.props""", {"rows": rows[i:i + batch]})
        dest.run("MATCH (n:_Copy) REMOVE n:_Copy REMOVE n._xid")
        dest.run("DROP INDEX copy_xid IF EXISTS")
        counts = dest.run("MATCH (n) RETURN count(n) AS nodes")[0]
        counts["relationships"] = dest.run("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
        return counts
    finally:
        dest.close()


# --------------------------------------------------------------------------- seed

def cypher_literal(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v) if math.isfinite(v) else "null"
    if isinstance(v, str):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n") + "'"
    if isinstance(v, datetime):
        return f"datetime('{v.isoformat().replace('+00:00', 'Z')}')"
    if isinstance(v, date):
        return f"date('{v.isoformat()}')"
    if isinstance(v, dtime):
        return f"time('{v.isoformat()}')"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(cypher_literal(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"`{k}`: {cypher_literal(x)}" for k, x in v.items()) + "}"
    if getattr(v, "kind", None) in TEMPORAL_KINDS and hasattr(v, "text"):
        return f"{v.kind}('{v.text}')"
    if isinstance(v, relate.Duration):
        return f"duration({{seconds: {int(v.seconds)}}})"
    return cypher_literal(str(v))


def write_seed(src: Db, out_path: str) -> int:
    """A Cypher script that rebuilds the store, for engines that cannot open .rl files."""
    nodes = src.run("MATCH (n) RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props ORDER BY id")
    ids = {n["id"]: i for i, n in enumerate(nodes)}
    lines = ["// Clearance session seed. Rebuilds the store with plain Cypher.",
             "// Each statement ends with a semicolon; _seed ids are removed at the end."]
    for n in nodes:
        props = dict(n["props"])
        props["_seed"] = ids[n["id"]]
        labels = ":".join(_labels_ok(list(n["labels"])))
        lines.append(f"CREATE (:{labels} {cypher_literal(props)});")
    rels = src.run("MATCH (a)-[r]->(b) RETURN elementId(a) AS a, elementId(b) AS b, type(r) AS t, properties(r) AS props")
    for r in rels:
        props = cypher_literal(r["props"]) if r["props"] else ""
        lines.append(f"MATCH (a {{_seed: {ids[r['a']]}}}), (b {{_seed: {ids[r['b']]}}}) "
                     f"CREATE (a)-[:{r['t']} {props}]->(b);")
    lines.append("MATCH (n) REMOVE n._seed;")
    Path(out_path).write_text("\n".join(lines) + "\n")
    return len(lines)


def write_json(src: Db, out_path: str) -> None:
    """A JSON snapshot for viewers that do not run Relate."""
    from .daemon import jsonable
    nodes = src.run("MATCH (n) RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props")
    rels = src.run("MATCH (a)-[r]->(b) RETURN elementId(a) AS a, elementId(b) AS b, type(r) AS t, properties(r) AS props")
    Path(out_path).write_text(json.dumps(jsonable({"nodes": nodes, "relationships": rels})))
