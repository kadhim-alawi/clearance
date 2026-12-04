MERGE (s:Session {id: $id})
ON CREATE SET s.agent = $agent, s.kind = $kind, s.worktree = $worktree,
              s.branch = $branch, s.started_at = datetime($now), s.seq = 0,
              s.slot = $slot
SET s.last_seen = datetime($now), s.ended_at = null
RETURN s.id AS id, s.agent AS agent, s.slot AS slot
