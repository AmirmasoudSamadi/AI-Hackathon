# Merge queue

Lets a team merge into `main` one person at a time, with no server and no GitHub Actions. The queue is a file on a `merge-queue` git branch. `queue.sh` updates it with plain git pushes; when two people write at once, git rejects the stale push and the script retries.

The Claude Code side lives in `.claude/` at the repo root: the `/start`, `/commit` and `/land` skills, and a prompt hook in `.claude/settings.json` that tells you when it's your turn.

| Path | Purpose |
|---|---|
| `queue.sh` | The queue commands (below) |
| `githooks/pre-push` | Refuses pushes to `main` unless you hold the turn. `queue.sh setup` turns it on per clone. Organizers can bypass it with `QUEUE_OVERRIDE=1 git push ...` |
| `panel/` | Side panel plugin for the Claude desktop app. `/start` installs it; `/merge-queue` reopens it |
| `tests/test-queue.sh` | Simulated teammates against a local bare repo |

## Commands

Run from anywhere in the repo:

| Command | What it does |
|---|---|
| `merge-queue/queue.sh setup "Name"` | One-time setup per clone: your queue name and the push guard (what `/start` runs) |
| `merge-queue/queue.sh status` | Who's in line, who has the turn and for how long |
| `merge-queue/queue.sh join [-m "summary"]` | Get in line from your branch (what `/commit` does) |
| `merge-queue/queue.sh leave` | Leave the line |
| `merge-queue/queue.sh done` | End your turn after landing (`/land` does this) |
| `merge-queue/queue.sh remove "Name"` | Remove a teammate, e.g. a stuck turn, when the team agrees |

`hook`, `statusline` and `json` feed the prompt hook, the CLI status line and the desktop panel.

Settings, as environment variables: `QUEUE_TURN_LIMIT_MIN` (default 15), `QUEUE_REMOTE` (default `origin`), `QUEUE_BRANCH` (default `merge-queue`), `MAIN_BRANCH` (default: the remote's default branch).

## Testing

`tests/test-queue.sh` simulates four teammates against a local bare repo. It checks joining, races, turn order, the push guard, landing, the hook notices, the status line and the panel's JSON.

```bash
merge-queue/tests/test-queue.sh
```
