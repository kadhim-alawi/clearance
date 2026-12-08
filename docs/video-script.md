# Demo video: a step-by-step recording guide

**Target length:** 1:45. The limit is 2:00, so you have 15 seconds of slack.

**What you record:** two pieces, which you then join in an editor.

| Piece | What it is | Used in the video |
| --- | --- | --- |
| **A. Real-session clip** | Two real Claude Code sessions. Agent B asks to work on `session.py` and is held | About 15 seconds (scene 3) |
| **B. Tower demo** | `clearance demo --record`: scripted agents, which you step through yourself | Everything else |

**Why two pieces:** the scripted demo is reliable and shows every verdict. The real clip
answers the question judges will ask: *"the agents are scripted; does it work with real
ones?"*

**Time to allow:**
- about 30 minutes to set up;
- 10 minutes for piece A;
- 10 minutes for piece B;
- 30 minutes to edit.

The rules say the video must be your own work. Record your own screen and your own voice.
Use no music, or only music you have permission to use.

---

## 1. Before you record (one time)

### 1.1 Install and test

Run these from the repository folder:

```bash
pip install .
```

```bash
clearance demo --headless
```

The last line must say `Verdicts: {'CLEAR': 3, 'ADVISORY': 2, 'HOLD': 1}  (as expected)`.
If it does not, stop and fix that first.

```bash
python demo/show_hold.py
```

This must end with `agent-2 was held on api/session.py: agent-1 holds auth/token.py.`

### 1.2 Make the screen readable on video

- **Terminals:** font size 18 pt or larger, dark theme. Run `clear` (or `cls`) before each
  take.
- **Browser:** a fresh window with no other tabs, no bookmarks bar, zoom at 100%.
- **Screen:** record at 1920×1080 if you can. Turn on Do Not Disturb, so no notifications
  appear. Hide desktop icons.

### 1.3 Privacy: check before you upload

- The Tower's **bottom status bar** shows the store's full folder path, which can include
  your user name. So does a terminal prompt. Use short, neutral folders (below), and crop
  or blur anything personal when you edit.
- In piece A, Claude Code's screen can show your account, other MCP servers or other
  projects. Keep only the part you need.

### 1.4 Pick a recorder

| Your computer | Simplest choice | How |
| --- | --- | --- |
| Windows | Clipchamp (built in) or OBS Studio (free) | Clipchamp: **Record & create → Screen**. OBS: add a **Display Capture** source and your mic |
| macOS | Built in | Cmd+Shift+5, choose **Record Entire Screen**, and pick your mic under **Options** |
| Linux | OBS Studio (free) | Add a **Screen Capture** source and your mic |

**Recommended:** record the screen **without talking**, then record your voice over the
edited video. That is easier when you join two recordings, and you can redo a line without
redoing the screen.

### 1.5 Paths on Windows

Programs such as `git`, `python` and `clearance` don't understand `~` on Windows. In
PowerShell, use `$HOME` instead: `$HOME\clearance-video` rather than `~/clearance-video`.
The commands below show both.

---

## 2. Piece A: the real-session clip

You need the setup from [live-run.md](live-run.md), steps 1 to 5, done **off camera**:

- the `tollbooth` practice repository, indexed with `--since all`;
- the hook files committed;
- `clearance up` running;
- two worktrees, `agent-a` and `agent-b`;
- **agent A running in T2**, holding `auth/token.py` and **not released**.

Check the Tower: agent-1 holds `auth/token.py` in Flight strips.

### 2.1 Arrange the screen

- **Left half:** T3, a terminal in the `agent-b` folder, with `claude` already started
  and the folder-trust and MCP questions already answered. Approve only `clearance`.
- **Right half:** the Tower in the browser.

Copy agent B's prompt to the clipboard:

```text
In api/session.py, add a parameter sliding: bool = True to the renew method of the session store.
```

### 2.2 Record

1. Start the recorder.
2. Wait two seconds, then paste the prompt into T3 and press Enter.
3. Watch for the moment agent B is **held**. It can happen in one of two ways:
   - agent B asks first, through the `clearance` MCP tool, and gets a HOLD (this is what
     happened in our second run);
   - or it goes straight to an Edit, and the hook denies it.

   Either way:
   - T3 shows the HOLD reason;
   - the Tower draws a **red line** from `api/session.py` to `auth/token.py`;
   - agent-2's strip says **HOLDING**.
4. Let Claude finish its reply, which says it won't edit the file. Then stop the recorder.
   If Claude starts asking for clearance again and again, press **Esc**: the part you need
   is already recorded.

### 2.3 Takes

Claude's wording changes from run to run. Do **two or three takes** and keep the clearest.
To reset between takes:

1. In T3, type `/exit`.
2. In the `agent-b` folder, undo any change with `git checkout -- .`.
3. Start `claude` again.

Agent A keeps its claim in the meantime: don't exit it.

**What to keep in the edit:** about 15 seconds, from just before the HOLD until Claude
says it won't edit. It's fine to speed up the part where Claude is thinking.

**Errors from other plugins:** if another Claude Code plugin's hook prints errors (in our
run, a `headroom` hook failed on Windows), crop them out, or speed past them in the edit.
They aren't part of Clearance. Better still, turn that plugin off with `/plugin` before
you record. Restarting agent A releases its claim, so redo live-run step 5 afterwards.

**If you also get an ADVISORY** (live-run step 7), keep it as a spare. The script below
doesn't depend on it.

---

## 3. Piece B: the Tower demo

### 3.1 Start it

macOS and Linux:

```bash
clearance demo --record --dir ~/clearance-video
```

PowerShell:

```powershell
clearance demo --record --dir $HOME\clearance-video
```

Wait until the terminal prints `The Tower stays up at http://127.0.0.1:...`. The scripted
agents have finished by then. Leave it running.

### 3.2 How to step through it

- Click the round handle on the timeline slider at the bottom of the Tower, so it has
  keyboard focus.
- Press **Home** to jump to the first event.
- Press **→** to go one event forward, and **←** to go back.
- The text to the right of the slider names the event, for example
  `agent-2 HOLD api/session.py`.
- On a HOLD or ADVISORY, the **Inspector** on the right opens it by itself, and the graph
  draws the path: red for HOLD, amber for ADVISORY.

| Presses of → from Home | Slider label | On screen |
| --- | --- | --- |
| 10 | `agent-2 HOLD api/session.py` | **HOLD:** red line from api/session.py to auth/token.py |
| 11 | `agent-2 ADVISORY api/routes.py` | **ADVISORY:** amber dashed line to ui/login.tsx |
| 12 | `agent-2 ADVISORY api/routes.py` | The retry that acknowledges it; the edit goes ahead |

The agents' letters and colours: **agent-1 = A (blue), agent-3 = B (green),
agent-2 = C (red when held)**.

### 3.3 Record these shots

Record each one as its own short clip, or all of them in one take with a pause between
them. Hold each final frame for two or three seconds, so you have room for the voice.

| Shot | Do |
| --- | --- |
| **B1** | In a terminal, run the `grep` below. Hold on the three lines it prints |
| **B2** | Scroll the demo's terminal to the line `Indexed 13 files, 6 imports, 35 commits, 7 coupling edges.` and hold |
| **B3** | Browser: click the slider handle, press **Home**, then **→** ten times, to the HOLD. Move the mouse slowly over the red line, then over **What the agent read** in the Inspector |
| **B4** | Click the Inspector's **Query** tab. Scroll slowly down to **Rows at the moment of the verdict** |
| **B5** | Click **Why**. Press **→** once (ADVISORY), pause, then **→** once more (acknowledged) |
| **B6** | Click **Evidence** at the top. Point at the **File lock** row, then at **Clearance, 2 hops (default)** |
| **B7** | Terminal: press Ctrl-C to stop the Tower, run `clear`, then `python demo/show_hold.py` |

The command for **B1**:

macOS and Linux:

```bash
grep -n "refresh_token" ~/clearance-video/tollbooth/auth/token.py ~/clearance-video/tollbooth/api/session.py
```

PowerShell:

```powershell
Select-String -Path $HOME\clearance-video\tollbooth\auth\token.py, $HOME\clearance-video\tollbooth\api\session.py -Pattern refresh_token
```

---

## 4. The edited video, scene by scene

Join the clips in this order and record the voice over them. Speak slowly, about 2.5
words a second. The times are a guide.

### Scene 1: the problem (0:00 to 0:15). Clip: B1

**On screen:** `auth/token.py` defines `refresh_token(user: ...)`, and `api/session.py`
imports and calls it.

**Say:**
> "Here's a bug no file lock can catch. Agent one changes `refresh_token`. Agent two edits
> `session.py`, which calls it. Different files, so git merges both cleanly, and the
> build breaks."

### Scene 2: what Clearance is (0:15 to 0:27). Clip: B2

**Say:**
> "Clearance is air traffic control for coding agents. It indexes the repo into an
> embedded Relate graph: files, imports, and which files change together in git history."

### Scene 3: real Claude Code sessions (0:27 to 0:42). Clip: piece A

**On screen:** agent B's Claude Code session showing the HOLD reason, with the Tower's
red line beside it.

**Say:**
> "These are two real Claude Code sessions in two worktrees. Agent one is changing the
> token module. Agent two asks for clearance on `session.py`, and is held. Claude reads
> why, and leaves the file alone."

### Scene 4: why it was held (0:42 to 0:55). Clip: B3

**Say:**
> "The reason is a path in the graph: `session.py` imports the token module, which agent
> one holds for an interface change. Who, what, and how they're connected."

From here on, the footage is the scripted demo. That's why the voice doesn't say "real"
again.

### Scene 5: one query (0:55 to 1:03). Clip: B4

**Say:**
> "Every verdict is one Cypher query, and the reason comes from the same rows."

### Scene 6: the ADVISORY (1:03 to 1:17). Clip: B5

**Say:**
> "Here's an advisory. No import links `routes.py` to the login form, but git history
> does: six shared commits. The agent retries to acknowledge it."

### Scene 7: the evidence (1:17 to 1:32). Clip: B6

**Say:**
> "On four open-source repositories, the graph warned on 35 to 82 percent of work that
> later proved to be coupled. A file lock caught none. False alarms are in the table too."

### Scene 8: the shipped file and the close (1:32 to 1:45). Clip: B7

**Say:**
> "The whole session ships as one Relate file. No server, no account, no API key.
> Clearance: because conflicts don't respect file boundaries."

---

## 5. Keep it honest

- Say **"real Claude Code sessions"** only over scene 3, which is the only real footage.
- Show or describe a live ADVISORY only if you actually recorded one in piece A.
- Show no edit going through in piece A unless it happened in that take.

## 6. If something goes wrong

| Problem | Fix |
| --- | --- |
| Piece A: agent B's edit goes through | Agent A released its claim, or the hook files weren't committed before the worktrees were made. Check the Tower: agent-1 must hold `auth/token.py`. See [live-run.md](live-run.md) |
| Piece A: the HOLD says intent "not stated" | Agent A's `clearance` MCP server wasn't approved, so it filed no flight plan. Still usable; the voice doesn't mention intent text |
| Piece B: the browser didn't open | Copy the `Tower: http://127.0.0.1:...?demo=1` address from the terminal into the browser |
| The arrow keys do nothing | Click the round handle on the slider first |
| The Inspector stays empty | You're on a CLEAR or a takeoff event. Keep pressing **→** until the label says HOLD |
| The graph looks squashed | Click the **Tower** tab again; it re-fits the graph |
| `Address already in use` | An old Tower is still running. Press Ctrl-C in its terminal, or run `clearance down` |
| You want the demo picture without re-running it | `clearance replay demo/session.rl`, then add `?demo=1` to the end of the address |

## 7. After recording

1. **Edit:** join the clips in the order of section 4, record the voice, and trim.
   Clipchamp, iMovie, CapCut or DaVinci Resolve all work.
2. **Check the length:** under 2:00.
3. **Watch it once** with the sound on, on a laptop screen. Check that the text is
   readable, and that no user name, email, path or notification shows.
4. **Upload to YouTube or Vimeo** as *Public*, so judges can play it without logging in.
   For example: *"Clearance: air traffic control for coding agents (Relate hackathon)"*.
5. **Paste the link** into the Devpost form, and replace the video TODO in
   [devpost.md](devpost.md).

---

## 8. One-page cue card

| # | Time | Clip | Key words |
| --- | --- | --- | --- |
| 1 | 0:00 | B1: `grep refresh_token` | Bug no lock can catch. Different files, clean merge, broken build |
| 2 | 0:15 | B2: `Indexed 13 files` | Air traffic control. Relate graph: files, imports, co-change |
| 3 | 0:27 | **A: real sessions** | Two real Claude Code sessions. Asks for `session.py`, held. Claude leaves the file alone |
| 4 | 0:42 | B3: Tower HOLD | `session.py` imports the token module. Who, what, how connected |
| 5 | 0:55 | B4: Query tab | One Cypher query. Reason from the same rows |
| 6 | 1:03 | B5: ADVISORY | No import, six shared commits. Retry to acknowledge |
| 7 | 1:17 | B6: Evidence | Four repos, 35–82%. File lock: none |
| 8 | 1:32 | B7: `show_hold.py` | One Relate file. No server, account or key. Conflicts don't respect file boundaries |
