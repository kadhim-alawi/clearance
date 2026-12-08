# Limits

What Clearance does not do, and where its numbers come from.

- **It coordinates cooperative agents.** An agent that bypasses its hooks, or an MCP host
  whose agent never asks, is not stopped. Clearance is not a sandbox.
- **Enforcement is Claude Code only.** Other hosts get the MCP tools, which are advisory.
- **Only the file-edit tools are guarded.** The hooks match Claude Code's Edit, Write,
  MultiEdit and NotebookEdit tools. A shell command that writes a file (`sed -i`,
  `Set-Content`, `python -c ...`, `git apply`) goes past Clearance unchecked. A held agent
  could use one to get round a HOLD. Keep Claude Code's permission prompts on for shell
  commands, and deny any that edit files Clearance has held. Deny any request to bypass
  hooks or the sandbox, too.
- **A held agent may poll.** In a live run, a held agent called `request_clearance` in a
  loop. The HOLD text now says not to, but that is guidance: repeated calls only add
  HOLD events to the feed.
- **A claim protects only while it is held.** If an agent releases its claim before its
  whole task is done, other agents get CLEAR on coupled files. We saw this in a live run:
  an agent released right after an interface change, before callers were updated, and the
  break got through ([live run](live-run.md)). The session-start text, the MCP
  instructions and the `release` tool now tell agents to keep their claims until the task
  is done and committed, but that is guidance, not enforcement.
- **A CLEAR is not a merge.** Worktrees are on separate branches. After one agent finishes,
  another sees its change only once it is committed and merged into that agent's branch.
- **Coupling is heuristic.** Imports are resolved with per-language rules for Python,
  JavaScript and TypeScript, Go and Rust. Dynamic imports, re-exports through package
  indexes, and generated code are missed or approximated. Co-change history is the backstop.
- **Interface mode is inferred from the edit text.** An edit that removes or rewrites a
  definition line (`def`, `class`, `export`, `pub fn`, exported `func`) counts as an
  interface change. A flight plan can declare it explicitly.
- **History is a window.** `clearance init` reads 12 months of history by default; pass
  `--since all` for everything. If the window finds no commits in a repository that has
  some, `init` warns, because the graph then has no co-change edges. Commits touching more than 50 files are ignored for
  co-change, as Relate's git-to-graph extension does.
- **One machine.** The daemon serves one repository on one machine. Agents on other
  machines are out of scope.
- **The whole graph lives in memory**, as Relate requires. A 5,062-file repository used
  about 200 MB of resident memory in the benchmark, including Python.
- **E1 measures a proxy.** "Changed together later" stands in for coupled work. It is not
  proof that two edits would have conflicted. False alarms vary widely by repository: 1%
  on Relate, 25% on got at the default radius.
- **Tested platforms.** CI installs and runs the full test suite and the demo on Linux,
  macOS and Windows on every push. Local development used Linux x86_64.
