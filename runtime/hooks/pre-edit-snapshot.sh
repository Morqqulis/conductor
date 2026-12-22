#!/usr/bin/env bash
# Conductor edit ritual: hands the hook payload to runtime/hooks/edit_guard.py, which keeps the
# file as it was before the session's first edit and passes on the owner's decisions for the
# part being edited. Fails OPEN: no Python, a slow disk or a broken payload never blocks an edit.
set -uo pipefail
payload=''
IFS= read -r -d '' -t 2 payload || true
[ -n "$payload" ] || exit 0
# C:/x, not /c/x (Git Bash's own `pwd -W`): it hands a path with a ' ; ~ or [ in it to Python as it is.
GUARD="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })/edit_guard.py"
[ -f "$GUARD" ] || exit 0
# python3 first; on Windows python3 is often the Store stub, which exits non-zero untried, and a
# Python installed without "Add to PATH" answers to `py` alone. The setting keeps the newer `py`
# and `python` from downloading a Python of their own where there is none.
export PYTHON_MANAGER_AUTOMATIC_INSTALL=false
for c in python3 python 'py -3'; do
    command -v "${c%% *}" >/dev/null 2>&1 || continue
    # shellcheck disable=SC2086 # `py -3` is two words
    if reply="$(printf '%s' "$payload" | $c -B "$GUARD" 2>/dev/null)"; then
        printf '%s' "$reply"
        exit 0
    fi
done
exit 0
