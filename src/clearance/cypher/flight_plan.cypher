// Intent text to files: full-text search over paths and symbol names, then one
// hop of COUPLED expansion so the agent sees the neighbourhood it is entering.
MATCH (f:File) WHERE NOT coalesce(f.deleted, false)
SEARCH f IN (FULLTEXT INDEX file_text FOR $q LIMIT $k) SCORE AS score
WITH f, score ORDER BY score DESC, f.path LIMIT $k
OPTIONAL MATCH (f)-[:COUPLED]-(n:File)
RETURN f.path AS target, round(score, 4) AS score, collect(DISTINCT n.path) AS one_hop
ORDER BY score DESC, target
