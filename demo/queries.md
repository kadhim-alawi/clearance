# Queries for the shipped session

`demo/session.rl` is one Relate file holding the whole demo session: the sample repository's
code graph, three agents, their claims, every verdict and its evidence. Open it read-only:

```python
import relate
db = relate.connect('demo/session.rl', read_only=True)
cur = db.cursor(); cur.execute('MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n'); print(cur.fetchall())
```

or with the Clearance CLI from inside a repository: `clearance replay demo/session.rl`.
Each output below was produced by `python demo/make_queries.py` and is checked in CI.

## Why was each hold issued?

The audit trail links each HOLD event to the claim that caused it.

```cypher
MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim),
      (e)-[:ABOUT]->(f:File)
RETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file, c.intent AS their_intent
```

| held | file | blocker | their_file | their_intent |
| --- | --- | --- | --- | --- |
| agent-2 | api/session.py | agent-1 | auth/token.py | Change refresh_token to take a session id instead of a user |

## Every verdict, in order

One event per verdict; acknowledged advisories are their own kind.

```cypher
MATCH (e:Event) WHERE e.verdict IS NOT NULL
RETURN e.gseq AS n, e.agent AS agent, e.kind AS kind, e.verdict AS verdict, e.file AS file
ORDER BY n
```

| n | agent | kind | verdict | file |
| --- | --- | --- | --- | --- |
| 3 | agent-1 | grant | CLEAR | auth/token.py |
| 7 | agent-3 | grant | CLEAR | ui/login.tsx |
| 11 | agent-2 | check | HOLD | api/session.py |
| 12 | agent-2 | check | ADVISORY | api/routes.py |
| 13 | agent-2 | acknowledged | ADVISORY | api/routes.py |
| 18 | agent-2 | grant | CLEAR | api/session.py |

## Files coupled by history alone

The edge no import parser can find: a form and a route that changed together.

```cypher
MATCH (a:File)-[c:COUPLED]->(b:File) WHERE NOT 'import' IN c.why
RETURN a.path AS a, b.path AS b, c.co_count AS shared_commits
```

| a | b | shared_commits |
| --- | --- | --- |
| api/routes.py | ui/login.tsx | 6 |

## The radius of the token module

What a change to auth/token.py can reach, and why, hop by hop.

```cypher
MATCH p = (:File {path: 'auth/token.py'})-[:COUPLED]-{1,2}(n:File)
WITH n, p ORDER BY length(p)
WITH n, head(collect(p)) AS p
RETURN n.path AS file, length(p) AS hops, [r IN relationships(p) | r.why] AS evidence
ORDER BY hops, file
```

| file | hops | evidence |
| --- | --- | --- |
| api/session.py | 1 | [["import", "co-change"]] |
| tests/test_token.py | 1 | [["import"]] |
| api/routes.py | 2 | [["import", "co-change"], ["import", "co-change"]] |
| tests/test_session.py | 2 | [["import", "co-change"], ["import"]] |

## The shortest path between two agents' files

Why agent-2's route edit was advised about agent-3's login form and agent-1's token module.

```cypher
MATCH p = SHORTEST 1 (a:File {path: 'ui/login.tsx'})-[:COUPLED]-+(b:File {path: 'auth/token.py'})
RETURN [n IN nodes(p) | n.path] AS path, length(p) AS hops
```

| path | hops |
| --- | --- |
| ["ui/login.tsx", "api/routes.py", "api/session.py", "auth/token.py"] | 3 |

## Claims over the session

Every claim keeps its lifetime, so any past moment can be reconstructed.

```cypher
MATCH (s:Session)-[:HOLDS]->(c:Claim)-[:ON]->(f:File)
RETURN s.agent AS agent, f.path AS file, c.mode AS mode,
       toString(c.granted_at) AS granted, toString(c.released_at) AS released
ORDER BY granted
```

| agent | file | mode | granted | released |
| --- | --- | --- | --- | --- |
| agent-1 | auth/token.py | interface | 2026-12-07T14:00:04Z | 2026-12-07T14:00:17Z |
| agent-3 | ui/login.tsx | edit | 2026-12-07T14:00:08Z | 2026-12-07T14:00:18Z |
| agent-2 | api/routes.py | edit | 2026-12-07T14:00:14Z | 2026-12-07T14:00:21Z |
| agent-2 | api/session.py | interface | 2026-12-07T14:00:19Z | 2026-12-07T14:00:21Z |

## Flight plans and what they resolved to

Intent text resolved to files by full-text search over paths and symbol names.

```cypher
MATCH (s:Session)-[:DECLARED]->(i:Intent)-[t:TARGETS]->(f:File)
RETURN s.agent AS agent, i.text AS intent, f.path AS target, round(t.score, 3) AS score
ORDER BY agent, score DESC
```

| agent | intent | target | score |
| --- | --- | --- | --- |
| agent-1 | Change refresh_token to take a session id instead of a user | auth/token.py | 2.741 |
| agent-1 | Change refresh_token to take a session id instead of a user | api/session.py | 1.853 |
| agent-1 | Change refresh_token to take a session id instead of a user | tests/test_token.py | 1.737 |
| agent-1 | Change refresh_token to take a session id instead of a user | tests/test_session.py | 1.347 |
| agent-1 | Change refresh_token to take a session id instead of a user | api/routes.py | 0.872 |
| agent-2 | Add sliding renewal to the session store | api/session.py | 2.583 |
| agent-2 | Add sliding renewal to the session store | tests/test_session.py | 0.674 |
| agent-3 | Add a remember me checkbox to the login form | ui/login.tsx | 2.846 |
| agent-3 | Add a remember me checkbox to the login form | api/routes.py | 1.083 |

## One agent's timeline

Events chain per session with NEXT, so a timeline is a path.

```cypher
MATCH (s:Session {agent: 'agent-2'})-[:EMITTED]->(first:Event {seq: 1})
MATCH p = (first)-[:NEXT]->*(last:Event) WHERE NOT EXISTS { (last)-[:NEXT]->() }
RETURN [e IN nodes(p) | e.kind + coalesce(' ' + e.verdict, '') + coalesce(' ' + e.file, '')] AS timeline
```

| timeline |
| --- |
| ["register", "flight_plan", "check HOLD api/session.py", "check ADVISORY api/routes.py", "acknowledged ADVISORY api/routes.py", "edit api/routes.py", "grant CLEAR api/session.py", "edit api/session.py", "land"] |

## Notes left for the next agent

Free text attached to a file.

```cypher
MATCH (n:Note)-[:ON]->(f:File) RETURN n.agent AS agent, f.path AS file, n.text AS note
```

| agent | file | note |
| --- | --- | --- |
| agent-1 | auth/token.py | refresh_token now takes session_id instead of user. |
