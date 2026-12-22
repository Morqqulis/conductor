#!/usr/bin/env bash
# Conductor edit ritual: hands the hook payload to runtime/hooks/edit_guard.py, which keeps the
# file as it was before the session's first edit and passes on the owner's decisions for the
# part being edited. Fails OPEN: no Python, a slow disk or a broken payload never blocks an edit.
set -uo pipefail
payload=''
IFS= read -r -d '' -t 2 payload || true
[ -n "$payload" ] || exit 0
GUARD="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/edit_guard.py"
[ -f "$GUARD" ] || exit 0
# python3 first; on Windows python3 is often the Store stub, which exits non-zero untried.
for c in python3 python; do
    command -v "$c" >/dev/null 2>&1 || continue
    if reply="$(printf '%s' "$payload" | "$c" -B "$GUARD" 2>/dev/null)"; then
        printf '%s' "$reply"
        exit 0
    fi
done
exit 0
