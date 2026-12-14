---
name: land
description: On your queue turn: merge the latest main, test the app with the user, then push to main. Use when it's the user's turn or they ask to land.
---

# Land your branch on main

Only one teammate lands at a time. The pre-push guard refuses a push to `main` unless the user holds the turn, so never work around it (no `QUEUE_OVERRIDE`, no `--no-verify`).

## 1. Check the turn

Run `merge-queue/queue.sh turn`. If it prints `no`, run `merge-queue/queue.sh status`, tell the user who is ahead of them, offer `/commit` if they're not in the queue, and stop.

## 2. Save the user's work

Commit everything on their branch (`git status` must be clean). If they're on `main`, stop and move their work to a branch first.

## 3. Bring in teammates' work

```bash
git fetch origin
git merge origin/main
```

Use **merge, not rebase**, so the branch never needs a force-push.

Before resolving anything, understand what teammates changed and why. Run `git log --no-merges --format='%h %an: %s' HEAD..origin/main`, read `git diff $(git merge-base HEAD origin/main) origin/main`, and look at the commit messages.

Then:
- **Resolve conflicts** keeping both sides' intent, not just one side's text. If you can't tell what a teammate meant, ask the user instead of guessing.
- **Adapt the user's code to teammates' changes even where git saw no conflict**: renamed functions, changed signatures, moved files, new config keys. Search for every use.
- Commit the merge.

**Tell the user** in a few lines what teammates changed, and what you changed in their code to fit.

## 4. Fix obvious issues, then test by hand

1. **Check it runs before showing the user.** Start the app the way `CLAUDE.md` says under "How to run". If it's already running from before the merge, restart it, so it runs the merged code. Fix obvious problems yourself first: the server crashes, a page fails to load, errors in the browser console or the server output, a feature from either side that the merge broke. Commit the fixes.
2. **Open the interface for the user**, or reload it if it's already open: the built-in browser in the desktop app, `open <url>` in the CLI.
3. **Give a short checklist** of what to click through or look at. Cover:
   - their own changes
   - teammates' new changes
   - anything where the two meet

Then **wait**. The user tests and gives feedback. Fix what they report, commit, restart or reload the app, and say what to look at again. Repeat until the user gives a clear green light ("works", "looks good", "merge it"). Don't push before that.

If the turn is running long (`merge-queue/queue.sh status` shows the minutes), say so. If the work can't be finished soon, offer to give up the turn (`merge-queue/queue.sh leave`) and rejoin later. Their merged branch is kept.

## 5. Push to main

1. Run `git fetch origin` again. If `origin/main` has moved (it shouldn't while they hold the turn), go back to step 3 for the new commits and tell the user why.
2. Run `git push origin HEAD:main`.
3. Push their branch too (`git push origin HEAD`) if it's on the remote.

## 6. Pass the turn on

Run `merge-queue/queue.sh done`. It prints who's next. Tell the user their work is on `main` and who goes next.

If anything fails partway, don't leave the turn held silently. Tell the user, and either fix it or run `merge-queue/queue.sh leave`.
