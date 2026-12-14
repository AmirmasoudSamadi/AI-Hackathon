# AI hackathon team template

A starter repo for teams of about three, each working in their own Claude Code session on their own branch. Teammates merge into `main` one at a time through a merge queue that Claude helps run.

## Quick start

**One person per team** makes the team's repo:

1. On this repo's GitHub page, click **Use this template → Create a new repository**. Pick an owner and a name (e.g. `hackathon-team-1`); private is fine.
2. In the new repo, go to **Settings → Collaborators** and add your teammates with **Write** access. They accept the email invite.

**Then everyone:**

1. Clone the team's repo:

   ```bash
   git clone <your team's repo URL>
   ```

2. **Open the folder in Claude Code** (desktop app or `claude` in a terminal). If it asks whether to trust the folder, allow it.
3. **Type `/start`.** Claude asks your name, creates your branch, opens the app and the queue side by side, and explains how `/commit` and `/land` work.

You need git, bash, Python 3 and Claude Code running on your own machine. Cloud sessions aren't supported, because testing by hand needs the app on your laptop.

## How it works

- **Work** on your own branch with Claude. Start the app with `python3 app/server.py` and open http://localhost:8000, or ask Claude to.
- **`/commit`** when you have something to share: Claude commits your work and puts you in the queue.
- **`/land`** when Claude says it's your turn: Claude brings in teammates' work, fixes obvious breakage and opens the app for you to test. When you give the green light, it pushes to `main` and passes the turn on.

Never push to `main` yourself: a git pre-push guard refuses it without the turn. Keep turns short (about 15 minutes) and merge often.

| Folder | What it is |
|---|---|
| `app/` | The starter app: a web page that asks for a PDB ID and shows the structure in 3D. Teams build on this. |
| `merge-queue/` | The merge queue: script, push guard, desktop panel and tests. See [merge-queue/README.md](merge-queue/README.md). |
| `.claude/` | The Claude Code skills (`/start`, `/commit`, `/land`) and settings that drive the queue. |
| `challenge-tasks/` | The tasks for this hackathon. The only hackathon-specific folder: replace it for another event. |

## `challenge-tasks/`

The tasks for this hackathon: setting up protein and protein-ligand systems (CDK2 with new ligands, PFKFB3, Spruce preparation and docking) for MD simulations. Tell Claude which one your team is working on, or note it under "The task" in `CLAUDE.md`.
