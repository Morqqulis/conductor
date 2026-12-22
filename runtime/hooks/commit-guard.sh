#!/usr/bin/env bash
# Conductor commit guard (PreToolUse on Bash): hands the hook payload to commit_guard.py,
# which refuses a `git commit` / `git push` that would run even though a step before it in
# the same command failed (";", a pipe into tail, "|| true" ...), and adds one line about the
# independent reviewer to a large push to the main branch. See that file.
#
# Cost model. This fires before every Bash tool call, so the first thing it does is a plain
# string test on the raw payload: a command that names no commit and no push leaves here
# with no process started.
#
# Fails OPEN: no Python, a slow disk or a payload it cannot read never blocks a command.
# Turn it off with CONDUCTOR_COMMIT_GUARD=0.
set -uo pipefail
[ "${CONDUCTOR_COMMIT_GUARD:-1}" != 0 ] || exit 0
payload=''
IFS= read -r -d '' -t 2 payload || true
case "$payload" in
    *git*commit*|*git*push*) ;;
    *) exit 0 ;;
esac
GUARD="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/commit_guard.py"
[ -f "$GUARD" ] || exit 0
# python3 first; on Windows python3 is often the Store stub, which exits non-zero untried.
for c in python3 python; do
    command -v "$c" >/dev/null 2>&1 || continue
    printf '%s' "$payload" | "$c" -B "$GUARD" 2>/dev/null && exit 0
done
exit 0
