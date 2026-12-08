# Devpost entry (draft to paste)

Fields below follow the Official Rules, Section 4. Replace the two links marked TODO.

## Title

Clearance

## Tagline

Air traffic control for parallel coding agents, on an embedded Relate graph.

## What it does

When you run several coding agents on one repository, each in its own git worktree, they
can break each other's work without ever touching the same file. One agent changes a
function's signature; another adds a call to it from a different file. Git merges both
branches cleanly, and the build breaks.

Clearance checks every edit before it happens. It keeps a Relate graph of the repository:
which files import which, which files change together in git history, and which agent
holds a claim on which file. Before an agent edits a file, one Cypher traversal walks from
that file to other agents' claims and answers:

- **CLEAR**: nobody is working nearby. The edit proceeds and the agent is told nothing.
- **ADVISORY**: another agent holds a file one or two hops away. The agent is told who,
  what they intend, and the path between them, and may proceed on a retry.
- **HOLD**: another agent holds the same file, or a file one hop away and one side is
  changing an interface. The edit is blocked, with the reason.

The reason is the path the query walked, for example "api/session.py imports
auth/token.py, 9 shared commits". It is rendered from the same rows as the verdict, so it
cannot disagree with the decision.

## Who it helps

Developers who run two or more coding agents (Claude Code, or any MCP host) on one
repository. Claude Code is enforced through hooks; other hosts cooperate through six MCP
tools.

## What connects to what

`File -IMPORTS-> File`, `File -CO_CHANGED-> File` and the derived `COUPLED` edge form the
code map. `Session -HOLDS-> Claim -ON-> File` is the airspace.
`Event -BLOCKED_BY-> Claim` is the audit trail: every hold links to the claim that caused
it.

## How we use Relate

- Embedded Python (`relate-db` 1.5.0). The live store is a directory, so other processes
  can read it while the daemon writes. The shipped session is a single `.rl` file judges
  can open: `demo/session.rl`.
- Variable-length traversal for the verdict, with the path and per-hop evidence returned.
- A uniqueness constraint on active claims is the lock: the engine refuses a double grant.
- Explicit transactions: sweep, verdict, grant and event commit together.
- Node keys for a gap-free event log per agent.
- Full-text `SEARCH` to resolve a sentence of intent to files.
- Quantified paths and `SHORTEST` in the experiment and the shipped queries.
- Temporal properties, so the Tower view can replay any moment of a session.

## Evidence

On four public repositories (Flask, requests, Relate itself, got), with a temporal
holdout, the 2-hop radius warned on 35% to 82% of file pairs that later commits changed
together, against 0% for a file lock and 21% to 39% for a folder lock. False alarms on
independent pairs ranged from 1% to 25%. Verdict p95 is 34 ms on Relate's repository
(5,062 files). Everything is reproducible with one command; tables are in the README.

The demo's agents are scripted, but they send the same hook payloads Claude Code sends. We
also ran Clearance twice with two real Claude Code sessions in two worktrees, on Windows.

- In the first run, agent A at first released its claim right after its edit, and the
  break got through. That taught us to change what agents are told about releasing.
- In the second run, agent B asked through the MCP tool before editing, and got a HOLD
  carrying agent A's stated intent. It identified the risky call and did not edit. It
  then polled in a loop, so the HOLD text now tells agents not to.

Neither run showed an ADVISORY with real agents. These are manual checks, not
measurements; the steps and an honest record are in `docs/live-run.md`.

## Try it

```bash
git clone https://github.com/kadhim-alawi/clearance && cd clearance
pip install .
clearance demo
```

No account, API key or language model is needed.

## Built with

relate, python, cypher, starlette, uvicorn, javascript, svg, mcp, claude-code, git

## Statement of capabilities, third-party tools and AI tools

- **Relate capabilities:** embedded Python library; directory and single-file stores;
  read-only opens beside a writer; Cypher traversal, quantified paths and `SHORTEST`;
  uniqueness constraints and node keys; explicit transactions; full-text indexes and
  `SEARCH`; temporal types.
- **Third-party software:**
  - Starlette and Uvicorn (BSD-3-Clause) for the local daemon.
  - pytest and Playwright for tests and screenshots.
  - Public git history of pallets/flask, psf/requests, relatedb/relate and
    sindresorhus/got, read at pinned commits for experiment E1. Only aggregate counts are
    published.
- **AI tools:** Claude Code (Anthropic) wrote most of the code, tests and documentation,
  working from my execution plan in sessions I directed. Clearance itself calls no
  language model: verdicts are deterministic Cypher queries.
- **No reused prior code.** The project was started during the Contest Period.

## Links

- Repository: https://github.com/kadhim-alawi/clearance
- Demo video: TODO
