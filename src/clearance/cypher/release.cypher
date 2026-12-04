// Release a session's claims: all of them, or only those on $paths.
MATCH (c:Active) WHERE c.session = $session AND ($paths IS NULL OR c.file IN $paths)
REMOVE c:Active SET c.released_at = datetime($now), c.released_by = $actor
RETURN c.id AS claim, c.file AS file
