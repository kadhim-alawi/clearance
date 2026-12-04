// Append one event to a session's timeline and link it to what it concerned.
MATCH (s:Session {id: $session})
SET s.seq = s.seq + 1, s.last_seen = datetime($now)
CREATE (s)-[:EMITTED]->(e:Event {session: $session, seq: s.seq, gseq: $gseq,
        kind: $kind, verdict: $verdict, file: $path, at: datetime($now),
        agent: s.agent, tool: $tool, evidence: $evidence, blocked_by: $blocked_by})
WITH s, e
OPTIONAL MATCH (s)-[:EMITTED]->(prev:Event) WHERE prev.seq = e.seq - 1
FOREACH (_ IN CASE WHEN prev IS NULL THEN [] ELSE [1] END | CREATE (prev)-[:NEXT]->(e))
WITH e
OPTIONAL MATCH (f:File {path: $path})
FOREACH (_ IN CASE WHEN f IS NULL THEN [] ELSE [1] END | CREATE (e)-[:ABOUT]->(f))
WITH e
OPTIONAL MATCH (c:Claim {id: $blocked_by})
FOREACH (_ IN CASE WHEN c IS NULL THEN [] ELSE [1] END | CREATE (e)-[:BLOCKED_BY]->(c))
RETURN e.seq AS seq
