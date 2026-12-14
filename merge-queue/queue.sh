#!/usr/bin/env bash
# Team merge queue.
#
# Only one teammate at a time holds the turn to merge into main. The queue is
# stored on the remote branch "merge-queue" (files QUEUE and TURN_SINCE), so it
# needs no server: git itself rejects a push made from an out-of-date copy, and
# this script then re-reads the queue and retries. Your working tree is never
# touched.
#
# Usage: merge-queue/queue.sh <command>
#   setup [name]    one-time setup per clone: your queue name + the pre-push guard
#   join [-m msg]   get in line (uses your current branch); -m sets the summary
#                   teammates see; if you are already in line, -m updates it
#   status          show the queue, who holds the turn and for how long
#   turn            exit 0 if it is your turn, 1 if not (prints yes/no)
#   done            give up the turn after landing; the next person is up
#   leave           leave the queue (wherever you are in it)
#   remove <name>   remove a teammate (only when the team agrees, e.g. a stuck turn)
#   hook            used by the Claude Code prompt hook; prints notices, never fails
#   statusline      one line for the Claude Code CLI status line
#   json            the queue and recent main commits as JSON (for the desktop panel)
#
# Settings (environment variables): QUEUE_TURN_LIMIT_MIN (default 15),
# QUEUE_REMOTE (default origin), QUEUE_BRANCH (default merge-queue),
# MAIN_BRANCH (default: the remote's default branch).

set -euo pipefail

REMOTE="${QUEUE_REMOTE:-origin}"
QBRANCH="${QUEUE_BRANCH:-merge-queue}"
QREF="refs/remotes/$REMOTE/$QBRANCH"
TURN_LIMIT_MIN="${QUEUE_TURN_LIMIT_MIN:-15}"

cd "$(git rev-parse --show-toplevel)"
STATE_DIR="$(git rev-parse --git-dir)/merge-queue-state"
mkdir -p "$STATE_DIR"

die() { echo "queue: $*" >&2; exit 1; }
TAB="$(printf '\t')"

main_branch() {
  if [ -n "${MAIN_BRANCH:-}" ]; then echo "$MAIN_BRANCH"; return; fi
  local b
  b="$(git symbolic-ref --quiet --short "refs/remotes/$REMOTE/HEAD" 2>/dev/null || true)"
  b="${b#"$REMOTE/"}"
  if [ -n "$b" ]; then echo "$b"; else echo main; fi
}

my_name() {
  local n
  n="$(git config hackathon.name || git config user.name || true)"
  [ -n "$n" ] || die "no name set. Run: merge-queue/queue.sh setup \"Your Name\""
  echo "$n"
}

# Fetch the queue branch. Returns 0 on success (missing branch = empty queue),
# 1 on a network/auth failure.
fetch_queue() {
  local out
  if out="$(GIT_TERMINAL_PROMPT=0 git fetch -q "$REMOTE" "+refs/heads/$QBRANCH:$QREF" 2>&1)"; then
    return 0
  fi
  if printf '%s' "$out" | grep -qi "couldn't find remote ref"; then
    git update-ref -d "$QREF" 2>/dev/null || true
    return 0
  fi
  echo "$out" >&2
  return 1
}

read_file() { git show "$QREF:$1" 2>/dev/null || true; }

# Queue lines: name <TAB> branch <TAB> joined-at (epoch seconds) <TAB> summary
head_name() { printf '%s\n' "$1" | awk -F'\t' 'NF { print $1; exit }'; }
position_of() { printf '%s\n' "$1" | awk -F'\t' -v n="$2" 'NF { i++; if ($1 == n) { print i; exit } }'; }
without() { printf '%s\n' "$1" | awk -F'\t' -v n="$2" 'NF && $1 != n'; }

# Write QUEUE ($Q) and TURN_SINCE ($T) as a new commit on top of $PARENT.
# Fails (returns 1) when someone else changed the queue first.
write_state() {
  local qblob tblob tree commit
  if [ -n "$Q" ]; then
    qblob="$(printf '%s\n' "$Q" | git hash-object -w --stdin)"
  else
    qblob="$(printf '' | git hash-object -w --stdin)"
  fi
  tblob="$(printf '%s\n' "$T" | git hash-object -w --stdin)"
  tree="$(printf '100644 blob %s\tQUEUE\n100644 blob %s\tTURN_SINCE\n' "$qblob" "$tblob" | git mktree)"
  if [ -n "$PARENT" ]; then
    commit="$(git commit-tree "$tree" -p "$PARENT" -m "$1")"
  else
    commit="$(git commit-tree "$tree" -m "$1")"
  fi
  GIT_TERMINAL_PROMPT=0 git push -q --no-verify "$REMOTE" "$commit:refs/heads/$QBRANCH" 2>/dev/null
}

# Run a change function against the latest queue and push it, retrying when a
# teammate changed the queue at the same moment. The change function edits $Q
# and sets MSG (commit message), or sets NOCHANGE=1.
mutate() {
  local attempt old_head
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    fetch_queue || die "could not reach the remote to read the queue"
    PARENT="$(git rev-parse -q --verify "$QREF" 2>/dev/null || true)"
    Q="$(read_file QUEUE)"
    T="$(read_file TURN_SINCE)"
    NOCHANGE=0; MSG=""
    old_head="$(head_name "$Q")"
    "$1"
    [ "$NOCHANGE" = 1 ] && return 0
    # When the person at the front changes, their turn starts now.
    if [ "$(head_name "$Q")" != "$old_head" ]; then T="$(date +%s)"; fi
    if write_state "$MSG"; then return 0; fi
    sleep "0.$(( (RANDOM % 9) + 1 ))"
  done
  die "could not update the queue (too many simultaneous changes); try again"
}

minutes_since() { echo $(( ( $(date +%s) - ${1:-$(date +%s)} ) / 60 )); }

print_status() {
  local me holder pos held line i=0 name branch summary
  me="$(git config hackathon.name 2>/dev/null || true)"  # status works before setup
  if [ -z "$Q" ]; then
    echo "The merge queue is empty. Nobody holds the turn."
  else
    holder="$(head_name "$Q")"
    held="$(minutes_since "$T")"
    echo "Merge queue:"
    while IFS="$TAB" read -r name branch _ summary; do
      [ -n "$name" ] || continue
      i=$((i + 1))
      if [ "$i" = 1 ]; then
        printf '  %d. %s (%s)  <- HAS THE TURN, %s min' "$i" "$name" "$branch" "$held"
        if [ "$held" -ge "$TURN_LIMIT_MIN" ]; then printf ', over the %s min limit' "$TURN_LIMIT_MIN"; fi
        printf '\n'
      else
        printf '  %d. %s (%s)\n' "$i" "$name" "$branch"
      fi
      if [ -n "$summary" ]; then printf '       "%s"\n' "$summary"; fi
    done <<EOF
$Q
EOF
    pos="$(position_of "$Q" "$me")"
    if [ -z "$me" ]; then :
    elif [ -z "$pos" ]; then echo "You ($me) are not in the queue."
    elif [ "$pos" = 1 ]; then echo "It is YOUR turn ($me)."
    else echo "You ($me) are number $pos; $((pos - 1)) ahead of you."
    fi
  fi
  if [ -z "$me" ]; then echo "(No queue name set in this clone yet: run /start.)"; fi
  line="$(git log -1 --format='%h %s (%an, %cr)' "refs/remotes/$REMOTE/$(main_branch)" 2>/dev/null || true)"
  [ -n "$line" ] && echo "Latest on $(main_branch): $line"
  return 0
}

# ---- change functions for mutate ----
do_join() {
  local me branch
  me="$(my_name)"
  if [ -n "$(position_of "$Q" "$me")" ]; then
    if [ -z "$JOIN_MSG" ]; then NOCHANGE=1; return; fi
    Q="$(printf '%s\n' "$Q" | awk -F'\t' -v OFS='\t' -v n="$me" -v m="$JOIN_MSG" 'NF { if ($1 == n) $4 = m; print }')"
    MSG="$me updated their summary"
    return
  fi
  branch="$(git rev-parse --abbrev-ref HEAD)"
  Q="$(printf '%s\n%s\t%s\t%s\t%s' "$Q" "$me" "$branch" "$(date +%s)" "$JOIN_MSG" | awk 'NF')"
  MSG="$me joined"
}
do_done() {
  local me
  me="$(my_name)"
  [ "$(head_name "$Q")" = "$me" ] || die "it is not your turn, so there is nothing to finish (use 'leave' to leave the queue)"
  Q="$(without "$Q" "$me")"
  MSG="$me finished their turn"
}
do_leave() {
  local who="${LEAVE_WHO:-$(my_name)}"
  if [ -z "$(position_of "$Q" "$who")" ]; then NOCHANGE=1; echo "$who is not in the queue."; return; fi
  Q="$(without "$Q" "$who")"
  MSG="$who left the queue"
}

# Refresh the queue and main from the remote, at most every $1 seconds, so the
# hook, status line and panel stay fast. Never fails.
maybe_fetch() {
  local now last_fetch
  now="$(date +%s)"
  last_fetch="$(cat "$STATE_DIR/last_fetch" 2>/dev/null || echo 0)"
  if [ $((now - last_fetch)) -ge "${QUEUE_FETCH_INTERVAL:-$1}" ]; then
    fetch_queue >/dev/null 2>&1 || true
    GIT_TERMINAL_PROMPT=0 git fetch -q "$REMOTE" "$(main_branch)" >/dev/null 2>&1 || true
    echo "$now" > "$STATE_DIR/last_fetch"
  fi
}

# One line for the CLI status line: total, then the first 3 entries.
run_statusline() {
  set +e
  [ -t 0 ] || cat >/dev/null   # Claude Code sends session JSON on stdin; not needed
  local me total held over i=0 name branch joined msg out="" color reset=$'\033[0m'
  me="$(git config hackathon.name 2>/dev/null || git config user.name 2>/dev/null)"
  if [ -z "$(git config hackathon.name 2>/dev/null)" ]; then echo "Merge queue: run /start"; exit 0; fi
  maybe_fetch 25
  Q="$(read_file QUEUE)"; T="$(read_file TURN_SINCE)"
  total="$(printf '%s\n' "$Q" | awk 'NF' | wc -l | tr -d ' ')"
  if [ "$total" = 0 ]; then echo "Merge queue: empty"; exit 0; fi
  held="$(minutes_since "$T")"
  while IFS="$TAB" read -r name branch joined msg; do
    [ -n "$name" ] || continue
    i=$((i + 1)); [ "$i" -le 3 ] || break
    [ "$name" = "$me" ] && name="$name (you)"
    if [ ${#msg} -gt 28 ]; then msg="${msg:0:27}…"; fi
    if [ "$i" = 1 ]; then
      if [ "$held" -ge "$TURN_LIMIT_MIN" ]; then color=$'\033[33m'; else color=$'\033[32m'; fi
      out="${color}▶ ${name} ${held}m${reset}"
    else
      out="$out · $i. $name"
    fi
    [ -n "$msg" ] && out="$out \"$msg\""
  done <<EOF
$Q
EOF
  [ "$total" -gt 3 ] && out="$out · +$((total - 3)) more"
  printf 'Merge queue (%s): %s\n' "$total" "$out"
  exit 0
}

json_str() {
  printf '"%s"' "$(printf '%s' "$1" | tr '\t\r\n' '   ' | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"
}

# Queue + recent main commits as JSON, for the desktop panel.
run_json() {
  set +e
  local me main now i=0 name branch joined msg sha subject author ct sep="" total held
  me="$(git config hackathon.name 2>/dev/null)"
  main="$(main_branch)"
  maybe_fetch 25
  Q="$(read_file QUEUE)"; T="$(read_file TURN_SINCE)"
  now="$(date +%s)"
  total="$(printf '%s\n' "$Q" | awk 'NF' | wc -l | tr -d ' ')"
  held="$(minutes_since "$T")"
  printf '{"me":%s,"main":%s,"limitMin":%s,"total":%s,"turnMin":%s,"queue":[' \
    "$(json_str "$me")" "$(json_str "$main")" "$TURN_LIMIT_MIN" "$total" "${held:-0}"
  while IFS="$TAB" read -r name branch joined msg; do
    [ -n "$name" ] || continue
    printf '%s{"name":%s,"branch":%s,"joinedMin":%s,"message":%s}' "$sep" \
      "$(json_str "$name")" "$(json_str "$branch")" "$(( (now - ${joined:-$now}) / 60 ))" "$(json_str "$msg")"
    sep=","
  done <<EOF
$Q
EOF
  printf '],"log":['
  sep=""
  while IFS="$TAB" read -r sha subject author ct; do
    [ -n "$sha" ] || continue
    printf '%s{"sha":%s,"subject":%s,"author":%s,"min":%s}' "$sep" \
      "$(json_str "$sha")" "$(json_str "$subject")" "$(json_str "$author")" "$(( (now - ct) / 60 ))"
    sep=","
  done <<EOF
$(git log -n 30 --format='%h%x09%s%x09%an%x09%ct' "refs/remotes/$REMOTE/$main" 2>/dev/null)
EOF
  printf ']}\n'
  exit 0
}

# ---- hook: notices for Claude, printed into the conversation ----
run_hook() {
  set +e
  local me main pos turn_note behind main_sha last_main log
  maybe_fetch 20
  me="$(git config hackathon.name || git config user.name)"
  [ -n "$me" ] || exit 0
  main="$(main_branch)"
  Q="$(read_file QUEUE)"; T="$(read_file TURN_SINCE)"

  pos="$(position_of "$Q" "$me")"
  if [ "$pos" = 1 ]; then
    turn_note="$(cat "$STATE_DIR/notified_turn" 2>/dev/null)"
    if [ "$turn_note" != "$T" ]; then
      echo "MERGE QUEUE: It is now $me's turn to merge into $main. Tell the user at the start of your reply, and offer to start /land. The turn is limited to about $TURN_LIMIT_MIN minutes."
      echo "$T" > "$STATE_DIR/notified_turn"
    elif [ "$(minutes_since "$T")" -ge "$TURN_LIMIT_MIN" ]; then
      echo "MERGE QUEUE: $me has held the merge turn for $(minutes_since "$T") minutes (limit $TURN_LIMIT_MIN). Remind the user briefly: finish /land soon, or run merge-queue/queue.sh leave and rejoin later."
    fi
  fi

  main_sha="$(git rev-parse -q --verify "refs/remotes/$REMOTE/$main" 2>/dev/null)"
  last_main="$(cat "$STATE_DIR/last_main" 2>/dev/null)"
  if [ -n "$main_sha" ] && [ "$main_sha" != "$last_main" ]; then
    behind="$(git rev-list --count "HEAD..$main_sha" 2>/dev/null || echo 0)"
    if [ -n "$last_main" ] && [ "$behind" -gt 0 ]; then
      log="$(git log --no-merges --format='  - %h %s (%an)' "HEAD..$main_sha" 2>/dev/null | head -10)"
      echo "MERGE QUEUE: Teammates landed new work on $main; this branch is $behind commit(s) behind:"
      echo "$log"
      echo "Mention this to the user in one line. Their branch gets these changes at their next /land; merge now only if the user asks."
    fi
    echo "$main_sha" > "$STATE_DIR/last_main"
  fi
  exit 0
}

cmd="${1:-status}"
shift || true
case "$cmd" in
  setup)
    if [ -n "${1:-}" ]; then git config hackathon.name "$1"; fi
    if [ -z "$(git config hackathon.name || true)" ]; then
      die "give your name once: merge-queue/queue.sh setup \"Your Name\" (each teammate needs a different name)"
    fi
    git config core.hooksPath merge-queue/githooks
    chmod +x merge-queue/queue.sh merge-queue/githooks/* 2>/dev/null || true
    echo "Queue name: $(git config hackathon.name). The pre-push guard is on: pushes to $(main_branch) need your turn."
    ;;
  join)
    JOIN_MSG=""
    if [ "${1:-}" = "-m" ]; then
      JOIN_MSG="$(printf '%s' "${2:-}" | tr '\t\r\n' '   ' | cut -c1-120)"
    fi
    [ "$(git rev-parse --abbrev-ref HEAD)" != "$(main_branch)" ] || die "you are on $(main_branch); work on your own branch (git switch -c <name>) and join from there"
    mutate do_join
    fetch_queue >/dev/null 2>&1 || true
    Q="$(read_file QUEUE)"; T="$(read_file TURN_SINCE)"; print_status
    ;;
  status)
    fetch_queue || die "could not reach the remote to read the queue"
    GIT_TERMINAL_PROMPT=0 git fetch -q "$REMOTE" "$(main_branch)" 2>/dev/null || true
    Q="$(read_file QUEUE)"; T="$(read_file TURN_SINCE)"; print_status
    ;;
  turn)
    fetch_queue || die "could not reach the remote to read the queue"
    if [ "$(head_name "$(read_file QUEUE)")" = "$(my_name)" ]; then echo yes; exit 0; else echo no; exit 1; fi
    ;;
  done)
    mutate do_done
    fetch_queue >/dev/null 2>&1 || true
    Q="$(read_file QUEUE)"; T="$(read_file TURN_SINCE)"
    if [ -n "$Q" ]; then echo "Turn finished. Next up: $(head_name "$Q")."; else echo "Turn finished. The queue is now empty."; fi
    ;;
  leave)
    mutate do_leave
    echo "Left the queue."
    ;;
  remove)
    [ -n "${1:-}" ] || die "usage: merge-queue/queue.sh remove <name>"
    LEAVE_WHO="$1" mutate do_leave
    echo "Removed $1 from the queue."
    ;;
  hook)
    run_hook
    ;;
  statusline)
    run_statusline
    ;;
  json)
    run_json
    ;;
  *)
    sed -n '2,29p' "$0"; exit 1
    ;;
esac
