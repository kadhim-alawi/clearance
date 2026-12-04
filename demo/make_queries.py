"""Run every query in demo/queries.md against demo/session.rl and write the output tables.

    python demo/make_queries.py
"""
import json
from pathlib import Path

import relate

HERE = Path(__file__).resolve().parent
QUERIES = [
    ("Why was each hold issued?",
     "The audit trail links each HOLD event to the claim that caused it.",
     """MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim),
      (e)-[:ABOUT]->(f:File)
RETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file, c.intent AS their_intent"""),
    ("Every verdict, in order",
     "One event per verdict; acknowledged advisories are their own kind.",
     """MATCH (e:Event) WHERE e.verdict IS NOT NULL
RETURN e.gseq AS n, e.agent AS agent, e.kind AS kind, e.verdict AS verdict, e.file AS file
ORDER BY n"""),
    ("Files coupled by history alone",
     "The edge no import parser can find: a form and a route that changed together.",
     """MATCH (a:File)-[c:COUPLED]->(b:File) WHERE NOT 'import' IN c.why
RETURN a.path AS a, b.path AS b, c.co_count AS shared_commits"""),
    ("The radius of the token module",
     "What a change to auth/token.py can reach, and why, hop by hop.",
     """MATCH p = (:File {path: 'auth/token.py'})-[:COUPLED]-{1,2}(n:File)
WITH n, p ORDER BY length(p)
WITH n, head(collect(p)) AS p
RETURN n.path AS file, length(p) AS hops, [r IN relationships(p) | r.why] AS evidence
ORDER BY hops, file"""),
    ("The shortest path between two agents' files",
     "Why agent-2's route edit was advised about agent-3's login form and agent-1's token module.",
     """MATCH p = SHORTEST 1 (a:File {path: 'ui/login.tsx'})-[:COUPLED]-+(b:File {path: 'auth/token.py'})
RETURN [n IN nodes(p) | n.path] AS path, length(p) AS hops"""),
    ("Claims over the session",
     "Every claim keeps its lifetime, so any past moment can be reconstructed.",
     """MATCH (s:Session)-[:HOLDS]->(c:Claim)-[:ON]->(f:File)
RETURN s.agent AS agent, f.path AS file, c.mode AS mode,
       toString(c.granted_at) AS granted, toString(c.released_at) AS released
ORDER BY granted"""),
    ("Flight plans and what they resolved to",
     "Intent text resolved to files by full-text search over paths and symbol names.",
     """MATCH (s:Session)-[:DECLARED]->(i:Intent)-[t:TARGETS]->(f:File)
RETURN s.agent AS agent, i.text AS intent, f.path AS target, round(t.score, 3) AS score
ORDER BY agent, score DESC"""),
    ("One agent's timeline",
     "Events chain per session with NEXT, so a timeline is a path.",
     """MATCH (s:Session {agent: 'agent-2'})-[:EMITTED]->(first:Event {seq: 1})
MATCH p = (first)-[:NEXT]->*(last:Event) WHERE NOT EXISTS { (last)-[:NEXT]->() }
RETURN [e IN nodes(p) | e.kind + coalesce(' ' + e.verdict, '') + coalesce(' ' + e.file, '')] AS timeline"""),
    ("Notes left for the next agent",
     "Free text attached to a file.",
     """MATCH (n:Note)-[:ON]->(f:File) RETURN n.agent AS agent, f.path AS file, n.text AS note"""),
]


def fmt(v):
    if isinstance(v, (list, dict)):
        return json.dumps(v)
    return "" if v is None else str(v)


def main():
    db = relate.connect(str(HERE / "session.rl"), read_only=True)
    cur = db.cursor()
    out = ["# Queries for the shipped session",
           "",
           "`demo/session.rl` is one Relate file holding the whole demo session: the sample repository's",
           "code graph, three agents, their claims, every verdict and its evidence. Open it read-only:",
           "",
           "```python",
           "import relate",
           "db = relate.connect('demo/session.rl', read_only=True)",
           "cur = db.cursor(); cur.execute('MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n'); print(cur.fetchall())",
           "```",
           "",
           "or with the Clearance CLI from inside a repository: `clearance replay demo/session.rl`.",
           "Each output below was produced by `python demo/make_queries.py` and is checked in CI.",
           ""]
    for title, why, q in QUERIES:
        cur.execute(q)
        rows = [dict(r) for r in cur.fetchall()]
        out += [f"## {title}", "", why, "", "```cypher", q, "```", ""]
        if rows:
            cols = list(rows[0])
            out.append("| " + " | ".join(cols) + " |")
            out.append("| " + " | ".join("---" for _ in cols) + " |")
            for r in rows:
                out.append("| " + " | ".join(fmt(r[c]).replace("|", "\\|") for c in cols) + " |")
        else:
            out.append("(no rows)")
        out.append("")
    (HERE / "queries.md").write_text("\n".join(out))


if __name__ == "__main__":
    main()
