# Limits

What Clearance does not do, and where its numbers come from.

- **It coordinates cooperative agents.** An agent that bypasses its hooks, or an MCP host
  whose agent never asks, is not stopped. Clearance is not a sandbox.
- **Enforcement is Claude Code only.** Other hosts get the MCP tools, which are advisory.
- **Coupling is heuristic.** Imports are resolved with per-language rules for Python,
  JavaScript and TypeScript, Go and Rust. Dynamic imports, re-exports through package
  indexes, and generated code are missed or approximated. Co-change history is the backstop.
- **Interface mode is inferred from the edit text.** An edit that removes or rewrites a
  definition line (`def`, `class`, `export`, `pub fn`, exported `func`) counts as an
  interface change. A flight plan can declare it explicitly.
- **History is a window.** `clearance init` reads 12 months of history by default; pass
  `--since all` for everything. Commits touching more than 50 files are ignored for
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
