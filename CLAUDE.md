# Team project

## The task

<!-- Organizers: describe the hackathon task here, or point to a file in challenge-tasks/. -->

## Repo layout

- `app/`: the app the team builds. This is where the work happens.
- `merge-queue/`: the team's merge-queue tooling. Don't change it during the hackathon.
- `.claude/`: skills (`/start`, `/commit`, `/land`) and settings for the queue.
- `challenge-tasks/`: task descriptions and inputs.

## The app

A small web app, Python standard library only (no installs):
- `app/server.py` serves the page and a JSON API. `GET /api/structure/<PDB ID>` downloads the structure from the RCSB. Add processing there or as new `/api/` routes.
- `app/static/` holds the page (`index.html`, `app.js`, `style.css`). It draws structures with 3Dmol.js from a CDN.
- The prep tools (PROPKA, PDB2PQR, ProMod3, OpenEye, RDKit) run in the app's own environment, `app/.runtime/env`, built from `app/environment.yml` by `app/runtime.py` the first time the server starts (a few minutes; the page shows a notice meanwhile). Nobody creates conda envs by hand: add a tool to `environment.yml` and the next start rebuilds it.

## How to run

From the repo root, start the server in the background, so the session stays free:

```bash
python3 app/server.py
```

Then open http://localhost:8000. In the desktop app, use the built-in browser: `.claude/launch.json` defines it as `app`. If that server exits with "Operation not permitted" (macOS folder privacy, e.g. a repo in `~/Documents`), start the server with a background shell command instead and open the URL in the built-in browser. In the CLI, run `open http://localhost:8000`. `?id=1UBQ` in the URL loads a structure straight away.

The server doesn't reload code by itself. After changing `server.py`, stop and restart it. After changing `app/static/`, reload the page. If port 8000 is taken, set `PORT=8001`.

## How to check it by hand

- Enter a PDB ID (try `1UBQ`, and `6HVI` for a ligand). The protein shows as a rainbow cartoon and ligands as green sticks. Rotate it with the mouse.
- The status line shows the entry's title.
- A bad ID (`ZZZZ`) gives a red error message, not a blank page.
- Whatever new features the merged code adds.

## Team workflow (merge queue)

Three people work on this repo at once, each with their own Claude Code session on their own branch.

- **First time in a clone** (no `git config hackathon.name`): run `/start` before anything else.
- **Never commit or push to `main` directly.** Work on your own branch.
- **To share work:** use `/commit` to join the merge queue. When it's your turn, a prompt hook will say so; then run `/land`.
- **`/land`** merges the latest `main` into your branch and adapts your code to teammates' changes. You test by hand, then it pushes to `main` and passes the turn on.
- **Only one person lands at a time.** A git pre-push guard refuses pushes to `main` from anyone without the turn. Never bypass it.
- **Queue display:** desktop-app users get the `merge-queue-panel` side panel (`/merge-queue` reopens it); terminal users get a status line. Both come from `/start`.
- **Don't edit the `merge-queue` branch** by hand. Use `merge-queue/queue.sh` (`status`, `join`, `leave`, `done`).
- **Notices from the prompt hook start with "MERGE QUEUE:".** Pass them on to the user briefly. When teammates land work, don't merge it mid-task unless the user asks; it comes in at the next `/land`.
- **Keep turns short (about 15 minutes) and merge often.** Small merges are much easier to reconcile.
