// Release every claim whose lifetime has passed.
MATCH (c:Active) WHERE c.expires_at <= datetime($now)
REMOVE c:Active SET c.released_at = datetime($now), c.expired = true
RETURN c.id AS claim, c.file AS file, c.session AS session
