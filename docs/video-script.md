# Demo video script (target 1:45, limit 2:00)

Record your own screen and voice; the rules require the video to be your own work. Use no
music, or music you have permission for. Upload so it plays without a login.

Setup: a terminal at 18 pt or larger, then `clearance demo --record --delay 3`. The
`--record` flag opens the Tower with larger type. The agents are scripted: say so.

| Time | On screen | Say |
| --- | --- | --- |
| 0:00 to 0:12 | Two diffs: `refresh_token(user)` becomes `refresh_token(session_id)`; a new call in `api/session.py` | "Two coding agents, two worktrees. One changes a function, the other calls it from another file. Git merges both cleanly. The build breaks." |
| 0:12 to 0:22 | `pip install .` then `clearance demo --record` | "Clearance is air traffic control for coding agents. It indexes the repo into an embedded Relate graph: files, imports, and which files change together in git history." |
| 0:22 to 0:40 | Tower: agent-1 claims auth/token.py, agent-3 claims ui/login.tsx | "Three scripted agents send the same hook events Claude Code sends. Agent one claims the token module for an interface change. Agent three takes the login form." |
| 0:40 to 0:58 | The HOLD: red path from api/session.py to auth/token.py; the Why tab | "Agent two reaches for session.py, one import away. Held: who is there, what they intend, and the path between them." |
| 0:58 to 1:10 | Query tab with the Cypher | "Every verdict is one Cypher query. The reason is the path it walked, so it cannot drift from the decision." |
| 1:10 to 1:24 | ADVISORY: amber path, "changed together in 6 commits, no import" | "It moves to routes.py and gets an advisory. No import links the route to the login form, but git history does: six shared commits." |
| 1:24 to 1:36 | Evidence tab | "On four real repositories, the graph warns on 35 to 82 percent of coupled work. A file lock: zero. False alarms are in the table too." |
| 1:36 to 1:48 | Terminal: the Python snippet from the README opening `demo/session.rl` | "The whole session is one Relate file. No server, no account, no API key. Clearance: because conflicts don't respect file boundaries." |
