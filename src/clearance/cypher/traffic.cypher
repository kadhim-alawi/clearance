// Other sessions' claims near the files I hold or plan to touch, nearest first.
// A zero-length path catches another session holding one of those files itself.
MATCH (me:Session {id: $session})
OPTIONAL MATCH (me)-[:HOLDS]->(:Active)-[:ON]->(a:File)
OPTIONAL MATCH (me)-[:DECLARED]->(:Intent)-[:TARGETS]->(b:File)
WITH me, collect(DISTINCT a) + collect(DISTINCT b) AS mine
UNWIND mine AS m
WITH DISTINCT me, m
MATCH p = (m)-[:COUPLED*0..{radius}]-(n:File), (n)<-[:ON]-(c:Active)<-[:HOLDS]-(o:Session)
WHERE o.id <> $session
WITH o, c, n, m, p ORDER BY length(p)
WITH o, c, n, head(collect({mine: m.path, hops: length(p), path: [x IN nodes(p) | x.path]})) AS best
RETURN o.agent AS agent, c.intent AS intent, c.mode AS mode, n.path AS their_file,
       best.mine AS my_file, best.hops AS hops, best.path AS path
ORDER BY hops, their_file LIMIT 10
