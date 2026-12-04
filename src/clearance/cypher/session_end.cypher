MATCH (s:Session {id: $id})
SET s.ended_at = datetime($now)
RETURN s.id AS id
