---
name: start
description: Set up and open the workspace: asks your name, creates your branch, turns on the merge queue, and opens the app and the queue. Use for /start or /setup, or when no queue name is set.
---

# Set up this clone for the team

Each teammate runs this once, in their own clone, before starting work.

## 1. Check what's already done

Run:
- `git config hackathon.name`
- `git config core.hooksPath`
- `git rev-parse --abbrev-ref HEAD`

Also check the queue display (step 6): `.claude/settings.local.json` has a `statusLine` running `queue.sh statusline` (terminal), or `enabledPlugins` has `merge-queue-panel@team-tools` (desktop app).

If a name is set, the hooks path is `merge-queue/githooks`, the current branch isn't `main` and the display is set up, setup is already complete. Tell the user their name and branch, then go to step 7 to open the queue and the app. If only some of it is done, do only the missing steps.

## 2. Ask for their name

Ask the user what name their teammates know them by, for example "Ana" or "Ben K". It appears in the queue and in notices to teammates. **Wait for their answer.** Don't guess it from git config or the system.

Then check the name isn't already taken by a teammate. Run `git fetch origin`, then:
- `git branch -r` for existing teammate branches
- `merge-queue/queue.sh status` for names in the queue

If someone already uses that name, ask for a different one, for example with a last initial.

## 3. Make sure git can commit

If `git config user.name` or `git config user.email` is empty, ask the user which name and email their commits should use. Mention that GitHub's private no-reply address works. Set them for this repo only with `git config user.name ...` and `git config user.email ...`. Don't make up an email.

## 4. Turn on the queue

Run `merge-queue/queue.sh setup "<name>"`. It saves their queue name and turns on the guard that blocks pushes to `main` unless it's their turn.

## 5. Create their branch

The branch name is the name in lowercase with spaces as hyphens and no other punctuation, e.g. "Ben K" becomes `ben-k`.

1. `git switch main && git pull --ff-only origin main`.
   - If they have uncommitted changes, stop and ask what to do with them first.
   - If they already have a branch, ask whether to keep it instead.
2. `git switch -c <branch>`.
3. `git push -u origin <branch>`. This makes the branch name visible to teammates and gives them a backup.

## 6. Set up the queue display

Check which app this session runs in: `echo "$CLAUDE_CODE_ENTRYPOINT"`.

**`claude-desktop` (the Claude desktop app): install the side panel.** From the repo root, run:

```bash
"${CLAUDE_CODE_EXECPATH:-claude}" plugin install merge-queue-panel --marketplace ./merge-queue/panel --scope local --json
```

- The panel shows who has the turn, who's waiting with their summaries, the total in line and recent commits on `main`. It refreshes every 30 seconds.
- If the install fails because a marketplace named `team-tools` already exists (e.g. from another clone), run `"${CLAUDE_CODE_EXECPATH:-claude}" plugin marketplace remove team-tools` and try once more.
- `--scope local` turns the panel on for this folder only.
- A newly installed panel loads after the user types `/reload-plugins` (you can't run it for them), or in their next session. It then opens by itself; `/merge-queue` reopens it if they close it.

**`cli` (the terminal): add the status line.** Edit `.claude/settings.local.json`, creating it if needed and keeping any keys already there, so it contains:

```json
{
  "statusLine": {
    "type": "command",
    "command": "bash '<absolute path of the repo root>/merge-queue/queue.sh' statusline",
    "refreshInterval": 30
  }
}
```

- Use the real absolute path from `git rev-parse --show-toplevel`.
- If a `statusLine` is already set to something else, ask before replacing it.
- The line shows the total in line and the first 3 entries with their summaries, for example: `Merge queue (5): ▶ Ana 6m "add CSV export" · 2. Ben K "fix axis labels" · 3. Carol · +2 more`.
- It refreshes every 30 seconds. If it doesn't appear right away, restarting `claude` in this folder shows it.

**Anything else (e.g. an IDE extension):** set up the status line as for `cli`, and tell the user it may not show in their app. The chat notices still tell them when it's their turn.

`.claude/settings.local.json` is personal and stays out of git.

## 7. Open the queue and the app

Open both, each in its own tab or panel, so the user sees them side by side.

1. **Start the app** in the background from the repo root, the way `CLAUDE.md` says under "How to run" (normally `python3 app/server.py`). Wait for its "Serving on" line. If the port is taken, use `PORT=8001` (and that URL below).
2. **Open the app:**
   - Desktop app: open http://localhost:8000 in the built-in browser.
   - Terminal CLI: `open http://localhost:8000` (macOS) or `xdg-open http://localhost:8000` (Linux), which opens a tab in their browser.
3. **Open the queue:**
   - Desktop app: if the panel was already installed, it's open as its own panel (`/merge-queue` reopens it). If you installed it just now, ask the user to type `/reload-plugins`; the queue panel then opens next to the app.
   - Terminal CLI: the queue is the status line at the bottom of the terminal. For a fuller view they can run `merge-queue/queue.sh status` in another terminal tab.

The app server stops when this session ends; ask Claude to start it again in a new session.

## 8. Confirm and show what's available

Tell the user, in a few lines:
- their queue name and branch
- that the app and the queue are open (and, in the desktop app, whether they still need to type `/reload-plugins`)
- that pushes to `main` now only work during their turn

If Claude Code asked whether to trust this folder or allow its hooks, remind them to allow it. The hook is what tells them in the chat when it's their turn.

End with this overview, as is:

> **How sharing work works**
>
> 1. **`/commit`**: commits your work and puts you in the queue. Keep working while you wait.
> 2. **`/land`**: on your turn (I'll tell you), I bring in teammates' work and open the app for you to test. Once you say it looks good, I push to `main`.
>
> Keep turns short (about 15 minutes) and commit often.
