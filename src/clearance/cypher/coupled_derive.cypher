// Derive the traversal edge from raw evidence: an import always couples;
// co-change couples at $min or more shared commits.
MATCH (a:File)-[:COUPLED]->(b:File) WITH a, b MATCH (a)-[c:COUPLED]->(b) DELETE c;
MATCH (a:File)-[i:IMPORTS]->(b:File) WHERE a.path <> b.path
WITH a, b, max(i.confidence) AS w
MERGE (a)-[c:COUPLED]->(b)
SET c.why = ['import'], c.w = w, c.co_count = 0;
MATCH (a:File)-[cc:CO_CHANGED]->(b:File) WHERE cc.count >= $min
OPTIONAL MATCH (a)-[x:COUPLED]-(b)
WITH a, b, cc, head(collect(x)) AS x
FOREACH (_ IN CASE WHEN x IS NULL THEN [1] ELSE [] END |
  CREATE (a)-[:COUPLED {why: ['co-change'], w: 0.5, co_count: cc.count}]->(b))
FOREACH (_ IN CASE WHEN x IS NULL THEN [] ELSE [1] END |
  SET x.why = x.why + 'co-change', x.co_count = cc.count);
