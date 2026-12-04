# Architecture

One local Python process owns the Relate store and serves everything else: agent
hooks, MCP clients, the Tower view and the indexer. That shape is dictated by
Relate's one-writer rule, and it keeps the install to one command.

```mermaid
flowchart LR
  subgraph AG["Agents, one git worktree each"]
    A1["Claude Code session A"]
    A2["Claude Code session B"]
    A3["Any MCP host"]
  end
  subgraph DM["clearance daemon: one Python process on 127.0.0.1"]
    API["HTTP API: hooks, UI, event stream"]
    ENG["Decision engine: Cypher files"]
    DBT["Single database thread: the only relate-db connection"]
    IDX["Indexer: imports and git history"]
  end
  H1["clearance hook (stdlib only, fails open)"]
  M1["clearance mcp (stdio bridge)"]
  ST[("Relate directory store: .git/clearance/graph")]
  UI["Tower view in the browser"]
  RO["Read-only opens: console, export, relate"]
  RL[("session.rl: one-file export")]
  A1 -- "PreToolUse / PostToolUse" --> H1
  A2 -- "PreToolUse / PostToolUse" --> H1
  H1 -- "HTTP + token" --> API
  A3 -- "MCP over stdio" --> M1
  M1 -- "HTTP + token" --> API
  API --> ENG --> DBT --> ST
  IDX --> DBT
  API -- "server-sent events" --> UI
  ST -. "read-only open" .-> RO
  RO -- "copy" --> RL
```

Solid arrows are the enforced path; dotted arrows are read-only.

## One edit, end to end

1. The agent calls `Edit` on `api/session.py` in its worktree.
2. Claude Code runs `clearance hook pre-tool-use` with the event JSON on stdin.
3. The hook client maps the file to a repo-relative path from inside that worktree
   (every worktree of a repository maps a file to the same graph node), reads the
   daemon's port and token from `.git/clearance/daemon.json`, and posts the event.
4. The daemon puts the request on the database thread's queue.
5. In one transaction the thread sweeps expired claims, runs `check.cypher`, then either
   grants a claim (`grant.cypher`) or records the refusal, and writes an `Event` node.
6. The hook prints nothing on CLEAR. On HOLD or an unacknowledged ADVISORY it prints a
   `deny` decision whose reason is the text the agent reads.
7. The event is pushed to the Tower, which redraws the claim and the evidence path.

## Why one thread

- Relate allows one writable open of a store per process, and the Python client binds a
  connection to the thread that opened it.
- Relate's transactions are optimistic and do not detect write skew. Two
  check-then-grant transactions that run at once could each see the other's file as free.
- Sending every claim through one thread serialises check-and-grant, so that case cannot
  arise. The `active_file` uniqueness constraint is a second guard: a double grant fails in
  the engine and is reported as HOLD.

A verdict takes about 5 to 10 ms on the sample, with a p95 of 34 ms on Relate's own
repository (5,062 files), so a queue is not a bottleneck for a handful of agents.

## Enforcement and cooperation

| Host | Mechanism | Level |
| --- | --- | --- |
| Claude Code | `PreToolUse` command hook on `Edit`, `Write`, `MultiEdit`, `NotebookEdit`; deny with reason | Enforced: a HOLD blocks the tool call |
| Any MCP host | `clearance mcp`, six tools and a short instruction block | Cooperative: the agent must ask |

Hooks fail open. If the daemon is down or slow, the edit proceeds and a warning goes to
stderr. Clearance coordinates cooperative agents; it is not a sandbox.

## Security boundaries

- The daemon binds to 127.0.0.1 only. Write routes need the random token in
  `.git/clearance/daemon.json` (mode 0600). The Tower page receives it when served.
- The console route refuses write statements and opens its own read-only connection.
- All Cypher is parameterised. The only template value is the hop radius, an integer
  from 1 to 4 validated before use.
- File contents never enter the store: only paths, symbol names, commit subjects and
  salted hashes of author emails.
- Paths are normalised; absolute paths and `..` segments from a payload are refused, and
  a file in another repository is ignored.
