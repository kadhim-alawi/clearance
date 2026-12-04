// Other sessions' claims near mine, nearest first.
MATCH (me:Session {id: $session})-[:HOLDS]->(:Active)-[:ON]->(mine:File)
MATCH p = (mine)-[:COUPLED*1..{radius}]-(n:File), (n)<-[:ON]-(c:Active)<-[:HOLDS]-(o:Session)
WHERE o.id <> $session
WITH o, c, n, mine, p ORDER BY length(p)
WITH o, c, n, head(collect({mine: mine.path, hops: length(p), path: [x IN nodes(p) | x.path]})) AS best
RETURN o.agent AS agent, c.intent AS intent, c.mode AS mode, n.path AS their_file,
       best.mine AS my_file, best.hops AS hops, best.path AS path
ORDER BY hops, their_file LIMIT 10
