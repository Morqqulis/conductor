#!/usr/bin/env bash
# Conductor commit guard (PreToolUse on Bash and PowerShell): hands the hook payload to
# commit_guard.py, which refuses a `git commit` / `git push` that would run even though a step
# before it in the same command failed (";", a pipe into tail, "|| true" ...) and a commit in the
# name of an AI, and adds one line about the independent reviewer to a large push to the main
# branch. See that file.
#
# Cost model. This fires before every command in either shell, so the first thing it does is a plain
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
    *[Gg][Ii][Tt]*commit*|*[Gg][Ii][Tt]*push*) ;;  # Windows runs `Git` too
    *) exit 0 ;;
esac
# C:/x, not /c/x (Git Bash's own `pwd -W`): it hands a path with a ' ; ~ or [ in it to Python as it is.
GUARD="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })/commit_guard.py"
[ -f "$GUARD" ] || exit 0
# python3 first; on Windows python3 is often the Store stub, which exits non-zero untried, and a
# Python installed without "Add to PATH" answers to `py` alone. The setting keeps the newer `py`
# and `python` from downloading a Python of their own where there is none.
export PYTHON_MANAGER_AUTOMATIC_INSTALL=false
for c in python3 python 'py -3'; do
    command -v "${c%% *}" >/dev/null 2>&1 || continue
    # shellcheck disable=SC2086 # `py -3` is two words
    printf '%s' "$payload" | $c -B "$GUARD" 2>/dev/null && exit 0
done
exit 0
