# Demo video: a step-by-step recording guide

**Target length:** 1:50. The limit is 2:00, so you have 10 seconds of slack.
**What you need:** this repository installed, a terminal, a browser, and a screen recorder.
**Time to allow:** about 30 minutes to set up and rehearse, then 10 minutes per take.

The rules say the video must be your own work. Record your own screen and your own voice.
Use no music, or only music you have permission to use.

---

## 1. Before you record (one time, about 15 minutes)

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

- **Terminal:** font size 18 pt or larger. Dark theme. Make the window about half the screen
  wide. Clear it (`clear`) before each take.
- **Browser:** use a fresh window with no other tabs, no bookmarks bar, and zoom at 100%.
  Close extensions that show icons or pop-ups.
- **Screen:** record at 1920×1080 if you can. Turn on Do Not Disturb, so no notifications
  appear. Hide desktop icons.
- **Privacy:** the Tower's bottom status bar shows the store's full folder path, which can
  include your user name. That is why section 1.4 uses a short folder such as
  `~/clearance-video`. If your path still shows something personal, crop the bottom bar
  when you edit.

### 1.3 Pick a recorder

| Your computer | Simplest choice | How |
| --- | --- | --- |
| macOS | Built in | Press Cmd+Shift+5, choose **Record Entire Screen**, then under **Options** pick your microphone |
| Windows | Clipchamp (built in) or OBS Studio (free) | Clipchamp: **Record & create → Screen and camera**. OBS: add a **Display Capture** source and your mic |
| Linux | OBS Studio (free) | Add a **Screen Capture** source and your mic |

Use a headset or a quiet room. Do a 10-second test recording and listen to it.

### 1.4 Prepare the windows

Open two windows side by side, or one at a time if your screen is small.

1. **Terminal A**, in the repository folder. You will use it for the opening, the demo and
   the closing.
2. **Browser:** it opens by itself when you start the demo.

### 1.5 How the Tower works (read this once)

`clearance demo --record` builds the sample repository, opens the Tower in large-type mode,
and plays the three scripted agents in about 30 seconds. **Don't try to talk over it
live.** Let it finish, then step through it yourself with the **timeline** at the bottom
of the Tower:

- Click the slider's round handle once, so it has keyboard focus.
- Press **Home** to jump to the first event.
- Press **→** (right arrow) to move one event forward, and **←** to go back.
- The text to the right of the slider names the event, for example
  `agent-2 HOLD api/session.py`.
- When you land on a HOLD or ADVISORY, the **Inspector** on the right opens it by itself,
  and the graph draws the path: red for HOLD, amber for ADVISORY.

From **Home**, the events you need are:

| Arrow presses from Home | Slider label shows | What the screen shows |
| --- | --- | --- |
| 2 | `agent-1 CLEAR auth/token.py` | agent-1 (blue, A) claims the token module |
| 6 | `agent-3 CLEAR ui/login.tsx` | agent-3 (green, B) claims the login form |
| 10 | `agent-2 HOLD api/session.py` | **The HOLD.** A red line from api/session.py to auth/token.py; Inspector shows HOLD |
| 11 | `agent-2 ADVISORY api/routes.py` | **The ADVISORY.** An amber dashed line to ui/login.tsx |
| 12 | `agent-2 ADVISORY api/routes.py` | The retry that acknowledges it; the edit goes ahead |

The agents' colours and letters: **agent-1 = A (blue), agent-3 = B (green),
agent-2 = C (red when held)**. The letters follow the order the agents started in.

---

## 2. Rehearse once (about 10 minutes)

1. In Terminal A run:

   ```bash
   clearance demo --record --dir ~/clearance-video
   ```

2. Wait until the terminal prints `The Tower stays up at http://127.0.0.1:...`.
3. In the browser, click the slider handle, press **Home**, then press **→** ten times. Check
   that you see the HOLD.
4. Read every **Say** line below out loud with a timer. If you are over 1:55, cut the
   sentences marked *(optional)*.
5. Leave the Tower running. Press Ctrl-C in the terminal only when you finish recording.

---

## 3. The script, scene by scene

Each scene lists what to **Do**, what is **On screen**, and what to **Say**. Speak slowly:
about 2.5 words per second. The times are a guide, not a rule.

Start the recorder before Scene 1. Pause about one second between scenes: those pauses
are where you cut if you edit.

### Scene 1: the problem (0:00 to 0:15)

**Do** (in Terminal A, with the Tower already running from the rehearsal):

```bash
grep -n "refresh_token" ~/clearance-video/tollbooth/auth/token.py ~/clearance-video/tollbooth/api/session.py
```

**On screen:** three lines. `auth/token.py` defines `refresh_token(user: ...)`, and
`api/session.py` imports and calls it.

**Say:**
> "Here's a bug no file lock can catch. Agent one changes `refresh_token` in the token
> module. Agent two, in its own worktree, edits `session.py`, which calls it. Different
> files, so git merges both cleanly, and the build breaks."

### Scene 2: what Clearance is (0:15 to 0:27)

**Do:** scroll Terminal A up to the line from the demo run that starts `Indexed 13 files`.
Or just leave the terminal visible.

**On screen:** `Indexed 13 files, 6 imports, 35 commits, 7 coupling edges.`

**Say:**
> "Clearance is air traffic control for coding agents. It indexes the repo into an embedded
> Relate graph: files, imports, and which files change together in git history. Before
> every edit, it checks that graph."

### Scene 3: two agents get CLEAR (0:27 to 0:40)

**Do:** switch to the browser. Click the slider handle, press **Home**, then **→** twice
(agent-1 CLEAR). Pause. Then press **→** four more times (agent-3 CLEAR).

**On screen:** in **Flight strips** on the left, agent-1 is ACTIVE on `auth/token.py` and
agent-3 is ACTIVE on `ui/login.tsx`. The graph colours those two files.

**Say:**
> "These agents are scripted, but they send the same hook events Claude Code sends. Agent
> one claims the token module, for an interface change. Agent three takes the login form.
> Both clear, and the agents are told nothing."

### Scene 4: the HOLD (0:40 to 1:00): the key moment

**Do:** press **→** four more times, to `agent-2 HOLD api/session.py`. Stop. Hover the
mouse over the red line on the graph, then over the **What the agent read** box in the
Inspector.

**On screen:** a red line from `api/session.py` to `auth/token.py`, labelled
`import · 9 commits`. agent-2's strip says **HOLDING**. The Inspector says *"agent-2 was
held on api/session.py: agent-1 holds auth/token.py, 1 hop away, for an interface change."*

**Say:**
> "Now agent two reaches for `session.py`. Nobody holds that file, but it imports the token
> module that agent one is changing. Held. The reason names who's there, what they intend,
> and the path between them. This box is exactly what the agent reads."

### Scene 5: it is one query (1:00 to 1:12)

**Do:** in the Inspector, click the **Query** tab. Scroll slowly down to **Rows at the
moment of the verdict**.

**On screen:** the Cypher statement, with `COUPLED*1..2` in it, then the parameters and the
rows.

**Say:**
> "Every verdict is one Cypher query: a path from the file, across coupling edges, to
> another agent's claim. The reason is rendered from the same rows, so it can't drift from
> the decision."

### Scene 6: the ADVISORY (1:12 to 1:26)

**Do:** click the **Why** tab. Press **→** once, to `agent-2 ADVISORY api/routes.py`.
Then press **→** once more, to the acknowledged retry.

**On screen:** an amber dashed line from `api/routes.py` to `ui/login.tsx`, labelled
*changed together in 6 commits, no import*.

**Say:**
> "Agent two moves on to `routes.py`, and gets an advisory. No import links it to the login
> form, but git history does: six shared commits. The agent retries to acknowledge, and
> carries on."

### Scene 7: the evidence (1:26 to 1:40)

**Do:** click **Evidence** at the top of the Tower. Point the mouse at the
**File lock** row, then at the **Clearance, 2 hops (default)** row.

**On screen:** the E1 table for four repositories. The file lock is 0% everywhere, and
Clearance 2 hops is 35% to 82%.

**Say:**
> "Does it hold up on real code? On four open-source repositories, the graph warned on 35
> to 82 percent of work that later proved to be coupled. A file lock caught none. *(optional)*
> The false alarms are right there in the table too."

### Scene 8: the shipped file and the close (1:40 to 1:52)

**Do:** switch to Terminal A. Press Ctrl-C to stop the Tower, run `clear`, then:

```bash
python demo/show_hold.py
```

**On screen:** `Opened session.rl with Relate (read-only).`, the query, and
`agent-2 was held on api/session.py: agent-1 holds auth/token.py.`

**Say:**
> "The whole session ships as one Relate file. Here, plain Python opens it. No server, no
> account, no API key. Clearance: because conflicts don't respect file boundaries."

Stop the recorder.

---

## 4. If something goes wrong

| Problem | Fix |
| --- | --- |
| The browser didn't open | Copy the `Tower: http://127.0.0.1:...?demo=1` address from the terminal into the browser |
| The arrow keys do nothing | Click the round handle on the slider first, so it has focus |
| The Inspector stays empty | You're on a CLEAR or a takeoff event. Keep pressing **→** until the label says HOLD |
| The graph looks squashed | Click the **Tower** tab again; it re-fits the graph |
| You stumbled over a line | Pause two seconds, then say the line again. Cut the bad take when you edit |
| `Address already in use` | An old demo is still running. Press Ctrl-C in its terminal, or run `clearance down` |
| You want the same picture without re-running the agents | `clearance replay demo/session.rl`, then add `?demo=1` to the end of the address for large type |

## 5. After recording

1. **Trim** the start and the end. Cut fumbles at the pauses between scenes. Any editor
   works: iMovie, Clipchamp, CapCut, or the trim tool in QuickTime or the Photos app.
2. **Check the length:** under 2:00.
3. **Watch it once** with the sound on. Check that the text is readable on a laptop
   screen, and that no personal path, email or notification shows.
4. **Upload to YouTube or Vimeo** as *Public*, so judges can play it without logging in.
   A title such as *"Clearance: air traffic control for coding agents (Relate hackathon)"*
   works.
5. **Paste the link** into the Devpost form, and replace the video TODO in
   [devpost.md](devpost.md).

---

## 6. One-page cue card

Print this, or keep it on a second screen while you record.

| # | Time | Do | Key words |
| --- | --- | --- | --- |
| 1 | 0:00 | Terminal: `grep -n "refresh_token" ...` | Bug no lock can catch. Different files, clean merge, broken build |
| 2 | 0:15 | Terminal: the `Indexed 13 files` line | Air traffic control. Relate graph: files, imports, co-change |
| 3 | 0:27 | Browser: slider, Home, → ×2, then → ×4 | Scripted but real hook events. Agent one: token module. Agent three: login form. Both clear |
| 4 | 0:40 | → ×4: **HOLD** | `session.py` imports the token module. Held. Who, what, path. What the agent reads |
| 5 | 1:00 | **Query** tab, scroll | One Cypher query. Reason from the same rows |
| 6 | 1:12 | **Why** tab, → ×1: **ADVISORY**, → ×1 | `routes.py`. No import, six shared commits. Retry to acknowledge |
| 7 | 1:26 | **Evidence** tab | Four repos, 35–82%. File lock: none |
| 8 | 1:40 | Ctrl-C, `python demo/show_hold.py` | One Relate file. No server, account, or key. Conflicts don't respect file boundaries |
