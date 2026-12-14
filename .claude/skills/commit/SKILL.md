---
name: commit
description: Commit your work and join the merge queue to get it into main. Use when the user wants to share, merge or push work, or asks about the queue.
---

# Join the merge queue

The team merges into `main` one person at a time. This skill gets the user in line. The merge itself happens later with `/land`, when it's their turn.

1. **Check setup.** Run `git config core.hooksPath` and `git config hackathon.name`. If the hooks path isn't `merge-queue/githooks` or no name is set, follow the `/start` skill first, then continue here.

2. **Make sure they're on their own branch.** If the current branch is `main`, create one first (`git switch -c <their-name>`), carrying their changes along. Never commit on `main`.

3. **Commit their work, writing the message yourself.** Don't ask the user for one. If `git status` shows changes:
   - Read the diff (`git diff` and `git diff --cached`, plus any new files), and check nothing secret or junk (keys, `.env`, large generated files) is about to be committed.
   - Stage the changes and commit with a message you write. The first line is under 72 characters, in the imperative mood, and says what changed for a teammate ("Add CSV export to the results table", not "updates"). Add a short body if the change has several parts.
   - Show the user the message in your reply.

4. **Write the queue summary.** This is one line, under 70 characters, saying what the whole branch brings to `main` (not just the last commit). Base it on `git log --oneline origin/main..HEAD` and `git diff --stat origin/main...HEAD`. Teammates see it in the queue panel and the status line.

5. **Push the branch** as a backup and so teammates can look: `git push -u origin HEAD`.

6. **Join with the summary:** `merge-queue/queue.sh join -m "<summary>"`. It prints the queue. If they're already in line, this only updates their summary and their place stays the same.

7. **Tell the user**, in two or three lines: the commit message, their position and who has the turn now. Then:
   - If it's already their turn, offer to start `/land` now.
   - Otherwise, say they can keep working, and that you'll tell them when their turn comes. They can also watch the queue panel or status line.

If there's nothing new to commit and they're already in line, `merge-queue/queue.sh status` shows the queue; that's the way to check it.

To leave the queue: `merge-queue/queue.sh leave`.
