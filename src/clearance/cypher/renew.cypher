// Renew this session's claim on a file; upgrade it to interface mode if asked.
MATCH (c:Active {file: $path}) WHERE c.session = $session
SET c.expires_at = datetime($now) + duration({minutes: $ttl}),
    c.mode = CASE WHEN $mode = 'interface' THEN 'interface' ELSE c.mode END,
    c.intent = coalesce($intent, c.intent)
RETURN c.id AS claim, toString(c.expires_at) AS expires_at
