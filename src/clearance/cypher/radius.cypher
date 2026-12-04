// Impact preview: every file within {radius} COUPLED hops, by its shortest path,
// with the evidence on each hop.
MATCH (f:File {path: $path})
MATCH p = (f)-[:COUPLED*1..{radius}]-(n:File) WHERE n.path <> f.path
WITH n, p ORDER BY length(p)
WITH n, head(collect(p)) AS p
OPTIONAL MATCH (n)<-[:ON]-(c:Active)
RETURN n.path AS file, length(p) AS hops, [x IN nodes(p) | x.path] AS path,
       [r IN relationships(p) | {from: startNode(r).path, to: endNode(r).path,
                                 why: r.why, co: coalesce(r.co_count, 0)}] AS edges,
       c.agent AS held_by
ORDER BY hops, file
