// Release one claim by id (the human controller's override).
MATCH (c:Active {id: $claim})
REMOVE c:Active SET c.released_at = datetime($now), c.released_by = $actor
RETURN c.id AS claim, c.file AS file, c.session AS session
