# Clearance

**Air traffic control for parallel coding agents, on an embedded Relate graph.**

Before an agent edits a file, Clearance checks a graph of your repository for other agents
working on that file *or on code connected to it*, and answers **CLEAR**, **ADVISORY** or
**HOLD**, with the graph path as the reason.

![The Tower view: agent-2 is held on api/session.py because agent-1 holds auth/token.py, one import away, for an interface change](docs/img/tower-hold.png)

## Use case

**Who it is for:** developers who run two or more coding agents (Claude Code, or any MCP host)
on one repository, each in its own git worktree.

**The problem it solves:**

You run three coding agents at once, one git worktree each. Agent 1 changes the signature
of `refresh_token` in `auth/token.py`. Agent 2 adds a call to it from `api/session.py`.
They never touch the same file, so git merges both branches cleanly, and the build breaks.

Anything that locks file paths misses this by construction: it cannot see a conflict
between two different files. Conflicts travel along dependencies (imports, and files that
always change together), and only a traversal can follow them.

**The relationships that matter:** a file *imports* another file; two files *change
together* in git history; a session *holds a claim* on a file. A conflict risk is a path
through these: from the file an agent wants to edit, across imports and shared history, to
a file another agent holds.

**Measured.** On four public repositories, Clearance's 2-hop radius warned on 35% to 82%
of pairs of files that later commits changed together, against 0% for a file lock and
21% to 39% for a folder lock. Its false-alarm rate on independent pairs ranged from 1% to
25%. [Method and full tables](#evidence).

## How it uses Relate

- **Mode: directory** while running (`.git/clearance/graph`), and **single file** for the
  shipped, inspectable session ([`demo/session.rl`](demo/session.rl)). Embedded in Python
  through `relate-db` 1.5.0.
- **Why this mode:** a directory store can be opened read-only by other processes while the
  daemon writes, so the console, `clearance export` and Relate's own tools can inspect the
  live graph. A finished session is copied into one `.rl` file because a single file is the
  easiest thing to commit, attach to a pull request, hand to a judge, or replay. In-memory
  is used only by the tests and the E1 experiment, where nothing needs to persist.
- **What the graph models:** files and folders, imports, git commits and which files change
  together (the code map); and sessions, their intents, the claims they hold on files, and
  every verdict with the claim that caused it (the airspace). A verdict is a path from the
  file an agent wants, across coupling edges, to another agent's claim.
- **Why a graph:** a lock on file names cannot see a conflict between two different files.
  The dependency that makes them conflict is a relationship, and the check is a traversal.

| Relate capability | What Clearance does with it | Where |
| --- | --- | --- |
| Variable-length traversal | The verdict: from the target file across `COUPLED*1..2` to other sessions' active claims, returning the path and per-hop evidence in the same rows | [`check.cypher`](src/clearance/cypher/check.cypher) |
| Uniqueness constraint | The lock. `Active` claims are unique by file, so the engine refuses a double grant; Clearance reports it as HOLD | [`schema.cypher`](src/clearance/cypher/schema.cypher) |
| Explicit transactions | Sweep, verdict, grant and event commit together or not at all | [`engine.py`](src/clearance/engine.py) |
| Node keys | Each session's event log is gap-free: `(session, seq)` is a node key, chained with `NEXT` | [`event.cypher`](src/clearance/cypher/event.cypher) |
| Full-text `SEARCH` | A flight plan resolves intent text ("add sliding renewal to the session store") to files by path and symbol names, then expands one hop | [`flight_plan.cypher`](src/clearance/cypher/flight_plan.cypher) |
| Quantified paths and `SHORTEST` | Ablations in E1, and the shipped queries | [`evals.py`](src/clearance/evals.py), [`demo/queries.md`](demo/queries.md) |
| Directory store, read-only opens | The daemon writes; the console, `export` and `relate` itself read beside it | [`daemon.py`](src/clearance/daemon.py) |
| Single-file `.rl` store | A finished session is one file you can commit, attach to a pull request, or replay | [`demo/session.rl`](demo/session.rl) |
| Temporal types | Claims keep `granted_at`, `expires_at`, `released_at`, so the Tower can replay any moment | [`grant.cypher`](src/clearance/cypher/grant.cypher) |

Remove the graph and you are left with a list of locked file names, which is what
path-based claim tools are.

## Setup and run

Needs Python 3.10+ and git. No account, no API key, no model download.

```bash
git clone https://github.com/kadhim-alawi/clearance && cd clearance
pip install .
clearance demo
```

`clearance demo` builds a small sample repository with a real, scripted git history,
indexes it into Relate, opens the Tower view in your browser, and replays three scripted
agents through the same hook payloads Claude Code sends. It ends with
`Verdicts: {'CLEAR': 3, 'ADVISORY': 2, 'HOLD': 1} (as expected)`. Use `--headless` to
print the transcript without a browser.

On your own repository:

```bash
cd your-repo
clearance init      # index files, imports and git history; install Claude Code hooks and .mcp.json
clearance up        # start the daemon and open the Tower
```

Then commit `.claude/settings.json` and `.mcp.json`, so new worktrees get the hooks, and
start Claude Code in two worktrees (`git worktree add ../feature-a -b feature-a`).
Every edit is checked; a held edit is blocked and the agent reads why.

**With real Claude Code sessions.** [docs/live-run.md](docs/live-run.md) is a step-by-step
test with two real sessions on the sample repository, including Windows notes. We ran it
twice on Windows.
- **Run 1:** agent A at first released its claim early, and the break got through, so we
  changed what agents are told about releasing. On a second attempt, agent B was held on
  `api/session.py` while agent A held `auth/token.py` for an interface change.
- **Run 2:** agent B asked through the MCP tool before editing, and got a HOLD carrying
  agent A's stated intent. It named the risky `refresh_token` call and did not edit. It
  then polled for clearance in a loop, so the HOLD text now tells agents not to.

Neither run showed an ADVISORY with real agents, and run 2 did not reach the final merge
step. These are manual checks, not measurements.

## Where the data lives

| Data | Location |
| --- | --- |
| Live store | `<repo>/.git/clearance/graph` (directory store) |
| Daemon port and token | `<repo>/.git/clearance/daemon.json`, mode 0600 |
| Settings | `<repo>/.git/clearance/config.json`: radius, claim lifetime, co-change threshold |
| Shipped session | [`demo/session.rl`](demo/session.rl), plus [`demo/session.cypher`](demo/session.cypher), a plain Cypher seed that rebuilds it |

Nothing leaves your machine. File contents never enter the store.

## What the agent reads

CLEAR prints nothing: silence on the common path is a design rule, because every injected
line costs context on every later turn. A HOLD is about 80 tokens:

```text
HOLD api/session.py
agent-1 holds auth/token.py (1 hop: api/session.py imports auth/token.py, 9 shared commits)
Their intent (interface change): Change refresh_token to take a session id instead of a user. Claim expires 14:30 UTC.
Options: work on another file (call traffic), or stop and tell the user you are waiting. Do not retry in a loop: the claim lasts until they finish.
```

An ADVISORY is denied once with the same kind of reason; a retry within two minutes is
allowed and logged as acknowledged:

```text
ADVISORY api/routes.py
agent-3 holds ui/login.tsx (1 hop: api/routes.py and ui/login.tsx changed together in 6 commits, no import)
```

That second edge is one no import parser can find: a front-end form and a back-end route
linked only by history.

| Verdict | When | Effect |
| --- | --- | --- |
| CLEAR | No other session holds a claim within 2 hops | Allowed; claim granted |
| ADVISORY | Another session holds a file 1 or 2 hops away, and neither side changes an interface | First attempt denied with the reason; a retry within 2 minutes proceeds |
| HOLD | Another session holds the same file, or a file 1 hop away where either side changes an interface | Blocked, with who, what, why and options |

## What connects to what

Sessions hold claims on files. Files are coupled by imports and by shared git history. A
verdict is a path from the file an agent wants to another agent's claim, and that path is
the reason.

```text
(:Session)-[:HOLDS]->(:Claim:Active)-[:ON]->(:File)-[:COUPLED {why: ['import','co-change']}]-(:File)
(:Session)-[:EMITTED]->(:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(:Claim)
```

## Storage details

- **Live: a directory store** at `.git/clearance/graph` in the repository's git common
  directory. Every worktree shares that directory and git never tracks it. A directory
  store, unlike a `.rl` file, can be opened read-only by other processes while the daemon
  writes, which the console and `clearance export` rely on.
- **Shipped: a single `.rl` file**, [`demo/session.rl`](demo/session.rl): the whole demo
  session (code graph, three agents, every claim, verdict and its evidence). It is the
  easiest thing for a judge to copy and open.
- **Embedded Python**, `relate-db` 1.5.0, pinned. One process owns the store: Relate
  allows one writer, and its Python client binds a connection to one thread. Clearance
  sends every claim through that one thread, which also rules out the write skew
  Relate's optimistic transactions do not detect. See
  [docs/architecture.md](docs/architecture.md).

## Graph model

| Node | Key | Written by |
| --- | --- | --- |
| `File`, `Folder` | `path` | Indexer |
| `Commit`, `Author` | `sha`; salted hash of the email | Indexer |
| `Session`, `Intent`, `Note` | `id` | Daemon |
| `Claim`, plus `Active` while held | `id`; `file` unique among `Active` | Daemon |
| `Event` | (`session`, `seq`) node key | Daemon |

| Relationship | Meaning |
| --- | --- |
| `IMPORTS {confidence, line}` | Raw evidence from parsing Python, JS/TS, Go and Rust |
| `CO_CHANGED {count, last_at}` | Raw evidence from git history (commits over 50 files skipped) |
| `COUPLED {why, w, co_count}` | Derived: an import, or 5+ shared commits. The only edge a verdict walks |
| `HOLDS`, `ON` | Ownership |
| `EMITTED`, `NEXT`, `ABOUT`, `BLOCKED_BY` | The audit trail: every verdict links to the file and the claim that caused it |
| `DECLARED`, `TARGETS` | Flight plans |

Full model: [docs/graph-model.md](docs/graph-model.md).

## Explore the graph

- **The Tower** (`clearance up` or `clearance demo`): flight strips, the coupling graph
  with claims and evidence paths, a feed of verdicts, an inspector (Why, Who, Query,
  Notes), and a timeline that replays any moment.
- **The console tab**: read-only Cypher with example queries.
- **The shipped file**, with Relate directly:

  ```python
  import relate
  db = relate.connect("demo/session.rl", read_only=True)
  cur = db.cursor()
  cur.execute("""MATCH (s:Session)-[:EMITTED]->(e:Event {verdict: 'HOLD'})-[:BLOCKED_BY]->(c:Claim),
                       (e)-[:ABOUT]->(f:File)
                 RETURN s.agent AS held, f.path AS file, c.agent AS blocker, c.file AS their_file""")
  print(cur.fetchall())
  # [{'held': 'agent-2', 'file': 'api/session.py', 'blocker': 'agent-1', 'their_file': 'auth/token.py'}]
  ```

  The same query as a script: `python demo/show_hold.py`.

  Nine queries with their documented output: [demo/queries.md](demo/queries.md). CI
  checks that they still return those rows.
- **Replay the session in the Tower:** `clearance replay demo/session.rl`.

![Inspector, Query tab: the exact Cypher statement behind a verdict, with its parameters and rows](docs/img/tower-query.png)

## Commands

| Command | Purpose |
| --- | --- |
| `clearance init` | Index the repository, create the store, write hooks to `.claude/settings.json` and the MCP server to `.mcp.json` (`--hooks local` writes `settings.local.json` instead) |
| `clearance up` / `down` | Start or stop the daemon and Tower |
| `clearance status` | Sessions, active claims, recent verdicts |
| `clearance radius <file>` | Impact preview: coupled files with evidence per hop |
| `clearance check <file> --session ID` | A verdict from the shell. Exit 0 clear, 3 advisory, 4 hold |
| `clearance release --claim ID` | The human's override, logged as an event |
| `clearance query "<cypher>"` | Read-only Cypher against the store |
| `clearance demo` | Three scripted agents on the sample repository |
| `clearance replay <file.rl>` | Open a recorded session in the Tower |
| `clearance export --out s.rl` | Write the store to a single `.rl` file (works while the daemon runs) |
| `clearance eval e1 --repo PATH` | Experiment E1 on any git repository |
| `clearance doctor` | Check versions, store, daemon and hooks |

## Agents and hosts

| Host | How | Level |
| --- | --- | --- |
| Claude Code | `SessionStart`, `PreToolUse`, `PostToolUse` and `SessionEnd` command hooks, written by `clearance init` | **Enforced**: a HOLD blocks the edit |
| Any MCP host | `clearance mcp`, a stdio server with six tools: `file_flight_plan`, `request_clearance`, `traffic`, `radius`, `release`, `leave_note` | **Cooperative**: the agent must ask |

Hooks fail open: if the daemon is down, edits proceed with a warning. Clearance coordinates
cooperative agents; it is not a sandbox. A post-edit hook logs any edit to a file the
session never cleared as a violation.

## Evidence

### E1: does the graph see coupled work that a lock cannot?

A temporal holdout, so the graph is never scored on the data it was built from. Each
repository is indexed as it stood at 80% of its history. Ground truth comes from later
commits: two files changed together by a later task-sized commit (2 to 10 files) count as
coupled work; random pairs that no later commit changed together count as independent work.

Each cell shows warnings on coupled work / false alarms on independent work. There are up
to 400 pairs of each kind per repository, each repository is pinned to a commit, and the
seed is fixed.

| Detector | flask (Python) | requests (Python) | relate (Rust) | got (TypeScript) |
| --- | --- | --- | --- | --- |
| File lock (same path) | 0% / 0% | 0% / 0% | 0% / 0% | 0% / 0% |
| Folder lock (same directory) | 33% / 4% | 31% / 9% | 21% / 2% | 39% / 9% |
| Clearance, imports only, 2 hops | 26% / 4% | 23% / 8% | 33% / 1% | 60% / 12% |
| Clearance, history only, 2 hops | 37% / 4% | 38% / 5% | 4% / 0% | 70% / 15% |
| Clearance, 1 hop | 20% / 2% | 27% / 3% | 15% / 0% | 49% / 8% |
| **Clearance, 2 hops (default)** | **49% / 7%** | **41% / 10%** | **35% / 1%** | **82% / 25%** |

What it shows, and what it does not:

- The two evidence sources complement each other. History alone is weak on Relate, whose
  history is short; imports alone are weaker on the Python repositories.
- The default radius catches more coupled work than a folder lock on all four
  repositories. It also raises more false alarms on three of them, and a quarter of
  independent pairs on got. Radius 1 is the quieter setting.
- "Changed together later" is a proxy for coupled work, not proof that two edits would
  have conflicted.

Reproduce with `python eval/run_e1.py`. Per-repository tables are in
[eval/results/e1.md](eval/results/e1.md).

### Latency

`python eval/bench.py`. A verdict is the whole transaction an edit triggers (sweep, check,
grant or event, commit). Each run is 1,000 verdicts with 6 sessions on Linux x86_64.

| Graph | Index time | p50 | p95 |
| --- | --- | --- | --- |
| Relate's own repository: 5,062 files, 6,909 coupling edges | 9.2 s | 8.7 ms | 33.6 ms |
| Synthetic: 20,000 files, about 60,000 edges | 4.3 s | 9.5 ms | 13.1 ms |

### Tests

`make test` runs 44 tests against the real engine:

- the three verdicts and their paths;
- a double grant refused by the constraint;
- advisory read-back and its window;
- expiry;
- a gap-free event log;
- stored evidence paths re-walked in the graph;
- 8 threads issuing concurrent requests, with at most one active claim per file;
- a read-only console and token checks;
- path traversal;
- the hook client in two real git worktrees;
- the MCP bridge;
- the shipped store answering the README queries;
- the warning when `init` finds no history, and reindexing with a history window while the
  daemon runs;
- a flight plan's mode applying to requests that give none, and agents being told to keep
  claims and not to poll after a HOLD.

## Architecture

![The console: read-only Cypher against the live store](docs/img/console.png)

One local Python process (Starlette and Uvicorn) owns the Relate store. A single database
thread holds the only connection and runs each check-and-grant as one transaction. Agent
hooks are a small standard-library client that maps the file path from inside the agent's
own worktree, posts to the daemon on loopback with a token, and fails open. The Tower is
plain HTML, CSS and JavaScript served by the daemon, with server-sent events and no build
step. Details and the diagram: [docs/architecture.md](docs/architecture.md).

```text
src/clearance/
  cypher/       every statement the engine runs, one file each
  indexer.py    files, imports (Python, JS/TS, Go, Rust), git history, coupling
  engine.py     verdicts, claims, events, the reason text
  store.py      the single database thread
  daemon.py     HTTP API, hooks, event stream, read-only console
  hookclient.py `clearance hook`: what Claude Code runs
  mcp_server.py `clearance mcp`: six tools over stdio
  sim.py        scripted agents for the demo and tests
  export.py     .rl export and Cypher seed
  evals.py      experiment E1
  web/          the Tower view
  samples/      the tollbooth sample repository
```

## Technologies used

- Relate (`relate-db` 1.5.0, Apache-2.0), the embedded graph engine.
- Python 3.10+, with Starlette and Uvicorn (BSD-3-Clause) for the daemon.
- Plain JavaScript and SVG for the Tower, with no framework and no CDN.
- pytest and Playwright for tests and screenshots.

See [NOTICE](NOTICE).

## AI and third-party tools used

- **Claude Code** (Anthropic) wrote most of the code, tests and documentation in this
  repository, working from the author's execution plan in sessions the author directed.
- **Clearance itself uses no language model.** Verdicts are deterministic Cypher queries,
  and the agents bring their own models.
- **E1** reads public git history from pallets/flask, psf/requests, relatedb/relate and
  sindresorhus/got at pinned commits. It publishes only aggregate counts.

## Limits

See [docs/limits.md](docs/limits.md).

- Enforcement covers Claude Code; other hosts are cooperative.
- Only Claude Code's file-edit tools are guarded; a shell command that writes a file is not.
- A claim protects only while it is held; an agent that releases early lets coupled edits through.
- Import resolution is heuristic, and interface mode is inferred from the edit text.
- The whole graph lives in memory, as Relate requires.
- CI installs and tests on Linux, macOS and Windows on every push.

## Prior art

The simplest way to coordinate parallel agents is a lock or claim on file paths: a shared
list of who is editing which file. Clearance differs in four ways:

1. The claim covers a neighbourhood in a graph, not a path.
2. The reason is the path the verdict walked, with evidence on each hop.
3. It has two levels, modelled on aviation advisories, so it is not a blunt lock.
4. It ships a measured comparison against file and folder locks.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
