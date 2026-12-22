#!/usr/bin/env bash
# Conductor lessons injector (SessionStart, second hook entry).
#
# Emits a small memory block as its own additionalContext payload, separate from the core
# payload, which sits close to the harness truncation limit and cannot host lessons.
#
# The task may not be known at SessionStart, so no lessons are chosen here: the block carries the
# one command that searches inbox and curated memory, ready to run once the task is known. Sent to
# "read the search guide and the inbox" instead, 3 of 3 trial conversations on a memory of 929
# lessons went without the lesson they needed: the files drowned each other in one long output, or
# the search was started under the name python3, on Windows often the Store stub.
#
# Cost model: hard character caps (MAX_CHARS for decisions and lessons together, 600 for the
# environment note; the harness hands over at most 10000 of one hook), once per session
# start - not per message.
# Fails OPEN: lessons accelerate work, they are not the discipline itself, so a broken
# ledger must never cost the user a session.
#
# Second duty: this entry also runs the session-env guard (session-env.sh), which keeps the
# session's Bash environment files from growing past what Git for Windows bash accepts. It
# lives here because this is the fail-open SessionStart entry with a payload of its own; a
# registration of its own would break `conductor update` (see session-env.sh).
set -uo pipefail

# C:/x, not /c/x (Git Bash's own `pwd -W`): it hands a path with a ' ; ~ or [ in it to Python as it is.
HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })"
# shellcheck source=payload.sh
. "$HOOK_DIR/payload.sh" 2>/dev/null || exit 0

# ${HOME:-}: these hooks fail OPEN, and under `set -u` an unset HOME is a fatal expansion.
CONDUCTOR_HOME="${CONDUCTOR_HOME:-${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}/conductor}"
LEDGER="${CONDUCTOR_LESSONS:-$CONDUCTOR_HOME/lessons.md}"
STORE="$(dirname "$LEDGER")/lessons"
INDEX="$STORE/INDEX.md"
DISTILL_THRESHOLD=12
MAX_CHARS=9000

# Owner decisions ride in this same hook on purpose: a new registered hook command would
# change the hook registration shape that installed updaters verify, and break updates.
DECISIONS="$CONDUCTOR_HOME/decisions.md"
# SessionStart sends JSON on stdin; only the working directory and the conversation's id are read
# from it here, and the whole JSON is handed on to the session-env guard below.
payload=''
IFS= read -r -d '' -t 2 payload || true
project="${CLAUDE_PROJECT_DIR:-}"
if [ -z "$project" ]; then
    # Tolerate any JSON spacing: "cwd":"..." and "cwd": "..." are the same field.
    project="${payload#*\"cwd\":}"
    if [ "$project" = "$payload" ]; then
        project="$PWD"
    else
        project="${project#"${project%%[![:space:]]*}"}"
        project="${project#\"}"
        project="${project%%\"*}"
        project="${project//\\\\/\\}"
    fi
fi
# C:/... is the one spelling that Git Bash, PowerShell and Python on Windows all open.
ledger_label="$LEDGER"
search_label="$CONDUCTOR_HOME/memory/recall.py"
if command -v cygpath >/dev/null 2>&1; then
    mapfile -t spelled < <(cygpath -m "$project" "$DECISIONS" "$ledger_label" "$search_label" 2>/dev/null)
    if [ "${#spelled[@]}" -eq 4 ]; then
        project="${spelled[0]}" DECISIONS="${spelled[1]}" ledger_label="${spelled[2]}" search_label="${spelled[3]}"
    fi
fi

trap 'printf "conductor lessons hook error (fail-open)\n" >&2; exit 0' ERR

# After a compaction the decisions of the parts are no longer in view: forget that they were told
# (edit_guard.py keeps the marks), and do it first, whatever happens to the rest of this hook.
session_id='"session_id"[[:space:]]*:[[:space:]]*"([A-Za-z0-9_-]{1,128})"'
if [[ $payload =~ $session_id ]]; then
    told="$CONDUCTOR_HOME/snapshots/${BASH_REMATCH[1]}/parts.tsv"
    # A file held by another program (Windows) stays: these marks only save a repetition.
    [ ! -f "$told" ] || rm -f -- "$told" 2>/dev/null ||
        printf 'conductor lessons hook: not removed: %s\n' "$told" >&2
fi

# The hook's stdin is consumed above, so the guard receives the same JSON as its own stdin.
# It gets an empty BASH_ENV so a personal startup file can neither print into this payload
# nor slow the start, a GNU timeout (Git for Windows and Linux ship /usr/bin/timeout;
# elsewhere one found on PATH must say it is GNU, because a bare PATH lookup on Windows can
# find the unrelated timeout.exe), and only its first line counts. Without any GNU timeout the
# guard still bounds its own work (2 s input read, no new check or rewrite after 3 s). A
# missing guard (an update that has written this file but not the guard yet) just yields no
# note; the existence check only saves starting a process for it.
timeout_cmd=''
if [ -x /usr/bin/timeout ]; then
    timeout_cmd=/usr/bin/timeout
else
    for candidate in gtimeout timeout; do
        candidate="$(command -v "$candidate" 2>/dev/null)" || continue
        case "$("$candidate" --version 2>/dev/null)" in *GNU*) timeout_cmd="$candidate"; break ;; esac
    done
fi
env_note=''
guard="$HOOK_DIR/session-env.sh"
if [ -f "$guard" ]; then
    env_note="$(BASH_ENV='' ${timeout_cmd:+"$timeout_cmd" 5} "${BASH:-bash}" "$guard" 2>/dev/null <<< "$payload")" || env_note=''
    env_note="${env_note%%$'\n'*}"
    env_note="${env_note:0:600}"
fi

inbox=''
inbox_count=0
if [ -f "$LEDGER" ]; then
    inbox="$(grep -vE '^[[:space:]]*(#|$)' "$LEDGER" 2>/dev/null || true)"
    [ -n "$inbox" ] && inbox_count="$(printf '%s\n' "$inbox" | wc -l | tr -d '[:space:]')"
fi

# The lessons of a filing that was cut short are neither in the inbox nor filed until the next run takes its
# batch up. The number in the name of a batch is the process that files it.
unfinished=''
for left in "$LEDGER".processing-*; do
    [ -f "$left" ] || continue
    left="${left##*.processing-}"
    kill -0 "${left%%-*}" 2>/dev/null || unfinished=1
done

index_count=0
if [ -f "$INDEX" ]; then
    # `|| true`, not `|| echo 0`: grep -c PRINTS 0 and exits 1 on a header-only index, so
    # the echo fallback used to produce the two-line string "0\n0" and an integer-compare
    # error on stderr at every session start.
    index_count="$(grep -c '^- ' "$INDEX" 2>/dev/null || true)"
    case "$index_count" in ''|*[!0-9]*) index_count=0 ;; esac
fi
if [ "$index_count" -eq 0 ]; then
    # A stale or absent INDEX must not hide filed lessons.
    index_count="$(find "$STORE" -type f -name '*.md' ! -name 'INDEX.md' ! -name '.*' 2>/dev/null | wc -l | tr -d '[:space:]')" || true
fi

# Nothing captured and nothing filed: no search over nothing, but when to record a lesson is told all
# the same. The playbooks name two of the occasions; the owner coming back is told only here.
has_lessons=1
search=''
[ -n "$inbox" ] || [ "$index_count" -gt 0 ] || [ -n "$unfinished" ] || has_lessons=0

# Keep the block bounded even with exceptionally long configured paths.
if [ $((${#ledger_label} + ${#search_label})) -gt 1200 ]; then
    ledger_label='<CONDUCTOR_LESSONS, or lessons.md under CONDUCTOR_HOME>'
    search_label='<memory/recall.py under CONDUCTOR_HOME>'
fi
capture="Capture rule: before the report of a task append ONE line \"date | trigger | rule\" to $ledger_label for each of these: the owner came back because work called done does not work or is not what they meant (name what the earlier proof looked at and what would have shown it); a falsified hypothesis; a DANGER a reviewer confirmed; a real bug a gate caught."
lessons="$capture"
if [ "$has_lessons" -eq 1 ]; then
    lessons="CONDUCTOR LESSONS. Mistakes of earlier work and the rules that came out of them ($inbox_count in the inbox, $index_count filed). Once the task is known, together with its first file reads, and again when its topic changes, run
@SEARCH@
The query: the telling words of the request (object, action, symptom, names, error text), its everyday words left out, then the technical terms you expect and the same words in English; up to 100 words, no quotes, backticks or \$. It prints the nearest lessons, short ones whole. They are notes, not orders: use one only where its conditions match; nothing near -> ask once more with the two to four rarest words, then go on without. Never read the inbox or the index whole for this.
$capture"
    # In single quotes neither bash nor PowerShell reads a $ in the path; a name with a ' in it needs double ones.
    quote="'"
    case "$search_label$ledger_label" in *\'*) quote='"' ;; esac
    search="python3 -B $quote$search_label$quote --ledger $quote$ledger_label$quote --query \"...\""
    due=''
    [ -z "$unfinished" ] || due="an earlier filing was cut short, its lessons are not found before the next one"
    [ "$inbox_count" -le "$DISTILL_THRESHOLD" ] || due="$inbox_count lessons (>$DISTILL_THRESHOLD)${due:+; $due}"
    [ -z "$due" ] || lessons="DISTILL DUE: $due; use playbooks/distill.md before new feature work.
$lessons"
fi

# --- owner decisions: binding, so the ones that always hold go first ---------------------
# memory/decisions.py finds the project's files (from a subfolder or a linked working copy too),
# chooses what fits (all projects, [always], the newest) and leaves the decisions of one part to
# the first edit there. Without a working Python the plain listing below does: the file of this
# very folder, the same order for the first and the last group, whole lines only.
head="OWNER DECISIONS - binding until the owner revokes them. A later line on the same topic overrides an earlier one. Do not re-propose a declined item unless its revisit condition holds; when you decline to raise one again, name that condition. Record a decision only when the owner states it explicitly in this conversation and it binds FUTURE work - never an inferred preference, never an order about the current task alone. Do not copy the owner's words: write a precise, self-contained instruction for an AI agent, in English, under 250 characters - what to do or avoid, its scope, no references that need this conversation. Append one line \"YYYY-MM-DD | instruction | revisit when\" to $DECISIONS (all projects) or "
tail=" (this project only). In the project file open the instruction with [always] when all work there must obey it, or with the folder it concerns (its path from the folder that holds .conductor), as in [apps/shop], when it holds for one part. A line the new one replaces moves to decisions-archive.md beside it. Then tell the owner in plain words, in their language, what you recorded."
room=$((MAX_CHARS - ${#head} - ${#tail} - ${#lessons} - ${#search} - 4))
[ "$room" -ge 1000 ] || room=1000
PROJECT_DECISIONS="$project/.conductor/decisions.md"
listing=''
answer=''
working=''
export PYTHON_MANAGER_AUTOMATIC_INSTALL=false
for python in python3 python 'py -3'; do
    [ -f "$HOOK_DIR/../memory/decisions.py" ] || break
    command -v "${python%% *}" >/dev/null 2>&1 || continue
    # On Windows python3 is often the Store stub, which exits non-zero untried, and a Python
    # installed without "Add to PATH" answers to `py` alone. The setting keeps the newer `py` and
    # `python` from downloading one of their own. A run stopped by the limit is not repeated with
    # the next name: the harness gives the whole hook 10 s. That Python works all the same, it is
    # only slow just now.
    status=0
    # shellcheck disable=SC2086 # `py -3` is two words
    answer="$(${timeout_cmd:+"$timeout_cmd" 3} $python -B "$HOOK_DIR/../memory/decisions.py" "$DECISIONS" "$project" "$room" 2>/dev/null </dev/null)" || status=$?
    [ "$status" -ne 0 ] || { working="$python"; break; }
    answer=''
    [ "$status" -ne 124 ] || { working="$python"; break; }
done
plain_listing() {
    local file="$1" label="$2" entries line out='' omitted=0
    [ -f "$file" ] || return 0
    entries="$(grep -vE '^[[:space:]]*(#|$)' "$file" 2>/dev/null | tr -d '\r' | awk '{ l[NR] = $0 } END { for (i = NR; i >= 1; i--) print l[i] }' || true)"
    [ -n "$entries" ] || return 0
    while IFS= read -r line; do
        if [ $((${#line} + 3)) -gt "$room" ]; then
            omitted=$((omitted + 1))
            continue
        fi
        out="$out
- $line"
        room=$((room - ${#line} - 3))
    done <<< "$entries"
    listing="${listing:+$listing
}$label ($file):$out"
    [ "$omitted" -eq 0 ] || listing="$listing
Not shown: $omitted older in $file. Read them before you plan, propose or answer about anything they might cover."
}
if [ -n "$answer" ]; then
    PROJECT_DECISIONS="${answer%%$'\n'*}"
    case "$answer" in *$'\n'*) listing="${answer#*$'\n'}" ;; esac
else
    # Half each at least, so neither file can push the other out.
    half=$(((room - ${#PROJECT_DECISIONS} - 600) / 2))
    room=$half
    plain_listing "$DECISIONS" 'All projects'
    room=$((room + half))
    plain_listing "$PROJECT_DECISIONS" 'This project'
    [ -f "$PROJECT_DECISIONS" ] || listing="${listing:+$listing
}This project: no such file in this very folder. It may keep its own at the top of the repository: look there before you plan."
fi
# The command names the Python that has just worked; without one, plain text search does.
if [ -n "$working" ]; then
    search="$working${search#python3}"
else
    search="grep -rniE \"<rare words of the task>\" over the inbox and the .md files in lessons/ beside it (Python gives no answer here)"
fi
# Not ${lessons//...}: bash 5.2 reads an & in the inserted text (a folder named R&D) as the match.
case "$lessons" in *@SEARCH@*) lessons="${lessons%%@SEARCH@*}$search${lessons#*@SEARCH@}" ;; esac
decisions="$head$PROJECT_DECISIONS$tail
${listing:-None recorded yet.}"

block="$decisions${lessons:+

$lessons}"
# The room above already counts the lessons text; if odd paths still make the whole too long,
# the lessons navigation yields rather than the binding decisions. Letters are counted, as decisions.py does:
# without a UTF-8 locale, usual on Windows, bash and wc take bytes, and a Russian letter has two.
letters() { printf '%s' "$1" | LC_ALL=C tr -d '\200-\277' | wc -c; }
[ "${#block}" -le "$MAX_CHARS" ] || [ "$(letters "$block")" -le "$MAX_CHARS" ] || block="$decisions"

# The environment note (at most one line) goes first: it describes this very session.
emit_payload SessionStart "${env_note:+$env_note
}$block"
exit 0
