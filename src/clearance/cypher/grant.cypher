// Grant a claim. If another session already holds the file, the active_file
// constraint refuses the write and the caller reports HOLD.
MATCH (s:Session {id: $session}), (f:File {path: $path})
CREATE (s)-[:HOLDS]->(c:Claim:Active {id: $claim, file: $path, session: $session,
        agent: s.agent, mode: $mode, intent: $intent, granted_at: datetime($now),
        expires_at: datetime($now) + duration({minutes: $ttl})})-[:ON]->(f)
RETURN c.id AS claim, toString(c.expires_at) AS expires_at
