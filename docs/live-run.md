# Live run: two real Claude Code sessions

`clearance demo` drives scripted agents. This guide is the manual test with **two real
Claude Code sessions**, each in its own git worktree, on the bundled sample repository.
It takes about 20 minutes. At the end is what happened when we ran it.

**The story you will reproduce:**
- Agent A changes the signature of `refresh_token` in `auth/token.py`.
- Agent B wants to edit `api/session.py`, which imports and calls `refresh_token`.
- They are different files, so git would merge both cleanly and the build would break.
- Clearance holds agent B until agent A is done.

## What you need

- Claude Code, installed and logged in (`claude` starts it).
- Python 3.10+ and git.
- Clearance installed: `pip install .` in a clone of this repository.
- Three terminals:
  - **T1** for control;
  - **T2** for agent A;
  - **T3** for agent B.

If you installed Clearance in a virtual environment, activate it in **all three**
terminals before you start `claude`. Claude Code runs the `clearance` command for its
hooks, and only finds it on that terminal's PATH.

### Windows paths

On Windows, `~` is only expanded by PowerShell's own commands such as `cd`. When `~` is
passed to a program such as `git`, `python` or `clearance`, the program gets the
character `~` and fails. Use these instead:

- **PowerShell:** `$HOME`, as in `cd $HOME\clearance-live`
- **Command Prompt:** `%USERPROFILE%`

The commands below show macOS and Linux first, then PowerShell. A relative path such as
`../agent-a` works in all three shells.

## 1. Build the practice repository (T1)

macOS and Linux:

```bash
mkdir -p ~/clearance-live && cd ~/clearance-live
```

PowerShell:

```powershell
New-Item -ItemType Directory -Force $HOME\clearance-live; Set-Location $HOME\clearance-live
```

Then, in any shell:

```bash
python -c "from pathlib import Path; from clearance.sample import build_sample; build_sample(Path('tollbooth'))"
```

```bash
cd tollbooth
```

## 2. Index it with its whole history (T1)

```bash
clearance init --since all
```

Check that it prints `Indexed ... 36 commits, 7 coupling edges` and
`Wrote Claude Code hooks to .claude/settings.json`.

**Why `--since all`:** `init` reads 12 months of history by default. The sample's
scripted history is dated November 2025, so the default finds **0 commits**. Without
history, files are coupled by imports only, and the co-change edges that produce an
ADVISORY are missing. `init` prints a warning when that happens. On an active repository
the default window is fine.

## 3. Commit the hook files, before creating worktrees (T1)

```bash
git add .claude/settings.json .mcp.json
```

```bash
git commit -m "Add Clearance hooks"
```

A new worktree contains only committed files. Skip this, and the agents' worktrees have
no hooks: Clearance never hears from them, and every edit goes through unchecked.

## 4. Start the Tower and create the worktrees (T1)

```bash
clearance up
```

```bash
git worktree add ../agent-a -b feat/token
```

```bash
git worktree add ../agent-b -b feat/session
```

The Tower opens in your browser, empty for now.

## 5. Start agent A (T2)

```bash
cd ../agent-a
```

```bash
claude
```

Claude Code asks two kinds of question:
- **Trust this folder?** Answer yes.
- **Use MCP servers from `.mcp.json`?** Approve **only `clearance`**. Claude Code may also
  offer servers from your own configuration (in our run, an unrelated one called `21st`).
  Decline those: they aren't part of this test.

Prompt for agent A:

```text
First, call the clearance tool file_flight_plan with intent "Change refresh_token to take a session id instead of a user" and mode "interface".
Then, in auth/token.py, change refresh_token so its first parameter is session_id: str instead of user: str.
Only edit auth/token.py. Another agent will update the callers.
Keep your claim on auth/token.py: do not call release. When the edit is done, commit it on this branch.
```

**Check the Tower:** agent-1 appears in Flight strips holding `auth/token.py`. Keep T2
open. **Don't exit agent A yet**: its claim protects the change.

**Why the "do not call release" line:** in our first attempt, agent A released its claim
straight after the edit (see [what happened](#what-happened-in-our-run)). Its claim was
gone, so agent B got CLEAR and made exactly the silent break Clearance exists to prevent.
Since then, the session-start text, the MCP instructions and the `release` tool's
description all tell agents to keep their claims until their whole task is done and
committed. This line in the prompt makes doubly sure.

## 6. Start agent B and see the HOLD (T3)

```bash
cd ../agent-b
```

```bash
claude
```

Answer the same questions the same way: trust the folder, and approve only `clearance`.
Then:

```text
In api/session.py, add a parameter sliding: bool = True to the renew method of the session store.
```

Agent B is **held**. The HOLD can arrive in one of two ways, and both are real:

- **Through the MCP tool:** agent B asks first. Its flight plan or `request_clearance`
  call returns the HOLD, and it doesn't try the edit. This is what happened in our
  second run.
- **Through the edit hook:** agent B goes straight to an Edit, and Claude Code's
  PreToolUse hook **denies** it.

Either way, Claude reads the same reason:

```text
HOLD api/session.py
agent-1 holds auth/token.py (1 hop: api/session.py imports auth/token.py, 9 shared commits)
Their intent (interface change): Change refresh_token to take a session id instead of a user.
Options: work on another file (call traffic), or stop and tell the user you are waiting. Do not retry in a loop: the claim lasts until they finish.
```

**In the Tower:** a red line from `api/session.py` to `auth/token.py`, and agent-2 shown
as HOLDING.

**Watch for shell commands.** Clearance guards Claude's file-edit tools: Edit, Write,
MultiEdit and NotebookEdit. If a held agent tries to make the change with a shell
command instead (`sed`, `Set-Content`, `python -c ...`), **deny that permission prompt**.
In the same way, **deny any request from an agent to bypass hooks or the sandbox**, for
example a "dangerous" sandbox override offered to get past a hook error. See
[limits](limits.md).

**Don't let a held agent poll.** The claim lasts until agent A finishes, so asking again
every few seconds only fills the Tower's feed with repeated HOLDs. The HOLD text tells
agents not to retry in a loop. If one does anyway, press **Esc** to stop it, and tell it
to wait until you say agent A is done.

## 7. Optional: an ADVISORY (T3)

While agent A still holds its claim:

```text
Leave session.py for now. Add a logout endpoint to api/routes.py instead.
```

`api/routes.py` is two hops from `auth/token.py`, so expect an ADVISORY: an amber line in
the Tower. Claude retries the same edit to acknowledge it, and the edit goes through.

## 8. Agent A finishes, and agent B gets the change (T2, T1, T3)

1. **In T2, check that agent A committed its change.** Ask it if needed:
   `Commit your change to auth/token.py.`

   **If the agent can't run git** (for example, because another plugin's hook breaks its
   shell tool; see the troubleshooting table), commit from a separate terminal instead:

   ```bash
   cd ../agent-a
   ```

   ```bash
   git commit -am "Change refresh_token to take a session id"
   ```

   Committing does **not** release the claim: agent A still holds `auth/token.py` until
   its session ends. Then end the session with `/exit` in T2. Ending a session releases
   its claims, and the Tower shows agent-1 landing.
2. **Bring agent A's commit into agent B's worktree.** Each worktree has its own branch,
   so agent B can't see agent A's change until it is merged. In T3, outside Claude
   (or in a fourth terminal in `agent-b`), run:

   ```bash
   git merge feat/token
   ```

   No fetch is needed: worktrees share one repository, so `feat/token` is already there.
3. **In T3, ask agent B to continue:**

   ```text
   Agent A has finished and its change is merged into this branch. Make the session.py change now, and update the refresh_token call to the new signature.
   ```

The edit is CLEAR. Agent B now sees `refresh_token(session_id, ...)` and updates the call
in `renew`, which was the line that would have broken.

If you skip step 2, agent B gets CLEAR but still sees the old signature. In our run, it
correctly declined to change the call to a signature it could not see.

## 9. Keep the run, and clean up (T1)

```bash
clearance export --out ../live-run.rl
```

```bash
clearance replay ../live-run.rl
```

```bash
clearance down
```

Exit agent B with `/exit`. To start again from scratch, delete the `clearance-live`
folder.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| Agents edit freely and the Tower stays empty | The hook files weren't committed before the worktrees were made (step 3), or `clearance` isn't on that terminal's PATH. Run `clearance doctor` inside the worktree |
| `init` warns that the window found no commits | Run `clearance init --since all`. This works while the daemon is running too |
| A HOLD names no intent ("not stated") | The `clearance` MCP server wasn't approved, so no flight plan was filed. The HOLD still works |
| Agent B got CLEAR while agent A was still working | Agent A released its claim. Check the Tower's feed for a release event, and tell agent A to keep its claims |
| `Address already in use`, or a stale daemon | Run `clearance down`, then `clearance up` |
| A Claude Code tool fails with a spawn error (we saw this with Grep on Windows) | That is Claude Code, not Clearance. The agent can fall back to reading files |
| Bash, Read, Glob or prompt submission fail with a hook error from another plugin (we saw `headroom-hook.sh: unexpected EOF while looking for matching` on Windows) | Not Clearance: another Claude Code plugin's hook is broken on Windows. Turn that plugin off for the test with `/plugin`, then restart the session. Restarting agent A ends its session and releases its claim, so redo step 5 afterwards |
| A held agent keeps calling `request_clearance` | Press **Esc**, and tell it to wait until you say agent A is done. Each call adds another HOLD to the Tower's feed |
| An agent offers to bypass hooks or the sandbox | Decline. The test depends on the hooks running |

## What happened in our runs

Two manual runs, on Windows in PowerShell, each with two real Claude Code sessions. They
are checks that the pieces work with real agents, not measurements. The measurements are
E1 and the latency benchmark in the README.

### Run 1 (7 December 2026)

1. **Setup worked as written**, with two path fixes: `~` failed when passed to `git -C`, so
   we used `$HOME\...` (now in this guide).
2. **First attempt: the claim was released too early, and the break got through.**
   - Agent A made the interface change and got CLEAR.
   - Then it called `release` on its own initiative, as the old tool text invited.
   - Agent B later got CLEAR on `api/session.py`, and `renew` still called
     `refresh_token(session["user"], token)`: the silent break.
   - Clearance worked as designed: no claim, no hold. The weak point was the text that
     told agents when to release. We changed it (step 5).
3. **Second attempt: a real HOLD.**
   - Agent A re-requested clearance in interface mode and kept its claim.
   - Agent B was held on `api/session.py` and did not edit.
   - The Tower drew the red path.
4. **Release and CLEAR.**
   - After `/exit` in agent A, agent B retried and got CLEAR.
   - Agent A had not committed its change, so the new signature was not visible in
     agent B's worktree. Agent B declined to update the call. Step 8 now covers this:
     commit, then merge.

### Run 2 (8 December 2026), with the updated guide

1. **Agent A** filed a flight plan (intent *"Change refresh_token to take a session id
   instead of a user"*, mode interface), got CLEAR on `auth/token.py`, made the edit,
   and **kept its claim**. The release wording from run 1 held.
   - It called `request_clearance` without a mode. That is fine: the engine applies the
     flight plan's mode to any request without one, so the claim was an interface claim.
     A test now covers this.
2. **Another plugin got in the way.** A hook from an unrelated Claude Code plugin
   (`headroom`) failed on Windows. It blocked agent A's Bash, Read and Glob tools, so
   agent A could not commit, and we committed by hand from a separate terminal (now the
   fallback in step 8).
   - Agent A also offered a "dangerous sandbox override" to get past the error. We
     declined. The guide now says to decline such requests.
3. **Agent B was held, through the MCP path.**
   - Its flight plan already flagged `api/session.py` as HOLD, with agent-1 one hop away
     on `auth/token.py`.
   - `request_clearance` on `api/session.py` returned the HOLD, including agent A's
     intent text.
   - Agent B named the `refresh_token` call in `renew` as the risk, called `traffic`, and
     **did not edit**.
4. **Agent B then polled.** It called `request_clearance` again and again, adding repeated
   HOLDs to the Tower's feed, until we pressed Esc. Its attempts to sleep between calls
   failed because of the same broken plugin hook. The HOLD text, the MCP instructions and
   the session-start text now tell agents not to retry in a loop.
5. **Step 8 (commit, `/exit`, merge, agent B updates the call) was not completed in this
   run.**

### What the runs did not show

- An ADVISORY with real agents.
- A HOLD through the edit hook in run 2. Agent B asked first, so the HOLD came through
  the MCP tool and no Edit was denied.
- The full step 8 with real agents: agent B updating the `refresh_token` call after
  merging agent A's commit.
- A held agent trying a shell command to get round a HOLD.

Together, the runs show that the hooks, the MCP tools, the daemon and the HOLD work with
real Claude Code sessions on Windows, and that agents act on the reason they are given.
