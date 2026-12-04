// Why was I held, from the audit trail.
MATCH (s:Session {id: $session})-[:EMITTED]->(e:Event {verdict: 'HOLD'})
      -[:BLOCKED_BY]->(c:Claim)<-[:HOLDS]-(o:Session), (e)-[:ABOUT]->(f:File)
RETURN e.seq AS seq, f.path AS file, o.agent AS blocker, c.intent AS their_intent
ORDER BY seq
