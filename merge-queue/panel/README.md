# merge-queue-panel

A side panel for the Claude desktop app's Code tab. It shows the team's merge queue: who has the turn and for how long, who is waiting with their summaries, the total in line, and recent commits on `main`. It refreshes every 30 seconds by running `merge-queue/queue.sh json` in the team repo, and only opens in a repo that has that script.

The `/start` skill installs it for desktop-app users. To install it by hand, from the team repo's root:

```bash
claude plugin install merge-queue-panel --marketplace ./merge-queue/panel --scope local
```

Reopen the panel with `/merge-queue`. Terminal users get a status line instead; `/start` sets that up.
