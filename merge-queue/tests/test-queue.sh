#!/usr/bin/env bash
# Simulates three teammates (alice, bob, carol) sharing a local bare repo and
# exercises merge-queue/queue.sh, the pre-push guard and the hook.
set -uo pipefail

KIT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/queue-test.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
export QUEUE_FETCH_INTERVAL=0 GIT_CONFIG_NOSYSTEM=1

pass=0; fail=0
ok()   { pass=$((pass + 1)); echo "  ok   $1"; }
bad()  { fail=$((fail + 1)); echo "  FAIL $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

g() { git -c init.defaultBranch=main "$@"; }

# Remote + organizer seed commit
g init -q --bare "$WORK/remote.git"
g clone -q "$WORK/remote.git" "$WORK/org" 2>/dev/null
rsync -a --exclude .git --exclude .DS_Store --exclude .claude/settings.local.json "$KIT/" "$WORK/org/"
(cd "$WORK/org" && git config user.name Org && git config user.email org@example.com \
  && git add -A && git commit -qm "seed" && git push -q origin main)
git -C "$WORK/remote.git" symbolic-ref HEAD refs/heads/main

for p in alice bob carol dave; do
  g clone -q "$WORK/remote.git" "$WORK/$p"
  (cd "$WORK/$p" && git config user.name "$p" && git config user.email "$p@example.com" \
    && merge-queue/queue.sh setup "$p" >/dev/null && git switch -q -c "$p-branch")
done
q() { (cd "$WORK/$1" && shift && merge-queue/queue.sh "$@"); }

echo "Empty queue"
check "status works with no queue branch" '[[ "$(q alice status)" == *"queue is empty"* ]]'
check "turn says no when empty" '! q alice turn >/dev/null'

echo "Simultaneous joins"
q alice join >/dev/null
q bob join >/dev/null & q carol join >/dev/null & wait
st="$(q alice status)"
check "all three are in the queue" '[[ "$st" == *alice* && "$st" == *bob* && "$st" == *carol* ]]'
check "alice is first" '[[ "$st" == *"1. alice"* ]]'
check "nobody listed twice" '[ "$(git -C "$WORK/remote.git" show merge-queue:QUEUE | wc -l | tr -d " ")" = 3 ]'
check "joining again changes nothing" '[ "$(q alice join | grep -c alice)" -ge 1 ] && [ "$(git -C "$WORK/remote.git" show merge-queue:QUEUE | wc -l | tr -d " ")" = 3 ]'
# bob and carol raced, so their order is random; fix it to alice, bob, carol.
q bob leave >/dev/null; q carol leave >/dev/null
q bob join >/dev/null; q carol join >/dev/null
check "order is alice, bob, carol" '[ "$(git -C "$WORK/remote.git" show merge-queue:QUEUE | cut -f1 | tr "\n" " ")" = "alice bob carol " ]'

echo "Hook notices"
check "alice is told it is her turn" '[[ "$(q alice hook)" == *"now alice'"'"'s turn"* ]]'
check "the turn notice is only shown once" '[ -z "$(q alice hook)" ]'
check "bob gets no turn notice" '[[ "$(q bob hook)" != *"turn"* ]]'
q carol hook >/dev/null   # carol records the current main

echo "Push guard"
(cd "$WORK/bob" && echo bob > bob.txt && git add bob.txt && git commit -qm "bob work")
check "bob cannot push to main" '! (cd "$WORK/bob" && git push -q origin HEAD:main 2>/dev/null)'
check "bob can push his own branch" '(cd "$WORK/bob" && git push -q origin HEAD 2>/dev/null)'
check "bob cannot finish a turn he does not hold" '! q bob done 2>/dev/null'

echo "Alice lands"
(cd "$WORK/alice" && echo alice > alice.txt && git add alice.txt && git commit -qm "alice feature" \
  && git fetch -q origin && git merge -q origin/main)
check "alice can push to main" '(cd "$WORK/alice" && git push -q origin HEAD:main 2>/dev/null)'
check "done hands the turn to bob" '[[ "$(q alice done)" == *"Next up: bob"* ]]'
check "bob is told it is his turn" '[[ "$(q bob hook)" == *"now bob'"'"'s turn"* ]]'
carol_note="$(q carol hook)"
check "carol is told main moved" '[[ "$carol_note" == *"landed new work"* && "$carol_note" == *"alice feature"* ]]'
check "carol is not told again" '[ -z "$(q carol hook)" ]'

echo "Bob lands with a merge"
(cd "$WORK/bob" && git fetch -q origin && git merge -q --no-edit origin/main)
check "bob can push to main on his turn" '(cd "$WORK/bob" && git push -q origin HEAD:main 2>/dev/null)'
check "main has both features" '[ "$(git -C "$WORK/remote.git" ls-tree --name-only main | grep -c -e alice.txt -e bob.txt)" = 2 ]'
q bob done >/dev/null

echo "Leave and remove"
q alice join >/dev/null
check "carol has the turn" 'q carol turn >/dev/null'
q carol leave >/dev/null
check "after carol leaves, alice has the turn" 'q alice turn >/dev/null'
q bob join >/dev/null
q bob remove alice >/dev/null
check "remove passes the turn to bob" 'q bob turn >/dev/null'
q bob leave >/dev/null
check "queue is empty at the end" '[[ "$(q bob status)" == *"queue is empty"* ]]'
check "override lets an organizer push" '(cd "$WORK/carol" && git commit -q --allow-empty -m hotfix && git fetch -q && git merge -q --no-edit origin/main && QUEUE_OVERRIDE=1 git push -q origin HEAD:main 2>/dev/null)'
check "join from main is refused" '! (cd "$WORK/org" && merge-queue/queue.sh setup org >/dev/null && merge-queue/queue.sh join 2>/dev/null)'

echo "Summaries, status line and JSON"
check "status line before setup asks for /start" '[[ "$(cd "$WORK/remote.git/.." && git clone -q remote.git fresh 2>/dev/null; cd fresh && merge-queue/queue.sh statusline </dev/null)" == *"run /start"* ]]'
check "status works before setup (for the name check in /start)" '[[ "$(cd "$WORK/fresh" && merge-queue/queue.sh status 2>&1)" == *"run /start"* ]]'
check "status line shows an empty queue" '[[ "$(q alice statusline </dev/null)" == *"empty"* ]]'
q alice join -m 'add CSV export, "quoted" and a backslash \ here' >/dev/null
q bob join -m "fix axis labels on the energy plot" >/dev/null
q carol join >/dev/null
q dave join -m "dave stuff" >/dev/null
check "summary is stored with the entry" '[ "$(git -C "$WORK/remote.git" show merge-queue:QUEUE | head -1 | cut -f4)" = "add CSV export, \"quoted\" and a backslash \\ here" ]'
q carol join -m "load ligands from SDF" >/dev/null
check "join -m updates an existing summary" '[ "$(git -C "$WORK/remote.git" show merge-queue:QUEUE | grep ^carol | cut -f4)" = "load ligands from SDF" ]'
check "joining again keeps one entry each" '[ "$(git -C "$WORK/remote.git" show merge-queue:QUEUE | wc -l | tr -d " ")" = 4 ]'
sl="$(q bob statusline </dev/null)"
check "status line shows the total" '[[ "$sl" == "Merge queue (4):"* ]]'
check "status line shows the first 3 and +1 more" '[[ "$sl" == *alice* && "$sl" == *"bob (you)"* && "$sl" == *carol* && "$sl" != *dave* && "$sl" == *"+1 more"* ]]'
check "status line shortens long summaries" '[[ "$sl" == *"fix axis labels on the ener…"* ]]'
check "status output shows summaries" '[[ "$(q bob status)" == *"fix axis labels on the energy plot"* ]]'
js="$(q bob json)"
check "json parses" 'printf "%s" "$js" | python3 -I -c "import json,sys; json.load(sys.stdin)"'
check "json has queue, total and log" 'printf "%s" "$js" | python3 -I -c "import json,sys; d=json.load(sys.stdin); assert d[\"total\"]==4 and d[\"me\"]==\"bob\" and d[\"queue\"][0][\"name\"]==\"alice\" and d[\"queue\"][0][\"message\"].endswith(\"here\") and len(d[\"log\"])>=3"'
for p in alice bob carol dave; do q $p leave >/dev/null; done

echo
echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
