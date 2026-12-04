// The verdict, in one statement: the target file, any other session's claim on
// it, and other sessions' claims within {radius} COUPLED hops, nearest first.
// The evidence path is returned from the same rows that decide the verdict.
MATCH (f:File {path: $path})
OPTIONAL MATCH (f)<-[:ON]-(mine:Active) WHERE mine.session = $session
OPTIONAL MATCH (f)<-[:ON]-(same:Active) WHERE same.session <> $session
WITH f, head(collect(DISTINCT mine)) AS mine, head(collect(DISTINCT same)) AS same
OPTIONAL MATCH p = (f)-[:COUPLED*1..{radius}]-(n:File), (n)<-[:ON]-(near:Active)
  WHERE near.session <> $session AND n.path <> f.path
WITH f, mine, same, near, p ORDER BY length(p), near.id
WITH f, mine, same, near, head(collect(p)) AS p
WITH f, mine, same, near, p ORDER BY length(p), near.id
WITH f, mine, same, [x IN collect(CASE WHEN near IS NULL THEN null ELSE
       {claim: near.id, session: near.session, agent: near.agent, intent: near.intent,
        mode: near.mode, file: near.file, expires_at: toString(near.expires_at),
        hops: length(p), path: [x IN nodes(p) | x.path],
        edges: [r IN relationships(p) | {from: startNode(r).path, to: endNode(r).path,
                                         why: r.why, co: coalesce(r.co_count, 0)}]} END)
     WHERE x IS NOT NULL][0..5] AS nearby
RETURN CASE
    WHEN same IS NOT NULL THEN 'HOLD'
    WHEN any(x IN nearby WHERE x.hops = 1
             AND (x.mode = 'interface' OR $mode = 'interface')) THEN 'HOLD'
    WHEN size(nearby) > 0 THEN 'ADVISORY'
    ELSE 'CLEAR' END AS verdict,
  CASE WHEN same IS NOT NULL
       THEN {claim: same.id, session: same.session, agent: same.agent, intent: same.intent,
             mode: same.mode, file: same.file, expires_at: toString(same.expires_at)} END AS held_by,
  mine.id AS mine,
  nearby
