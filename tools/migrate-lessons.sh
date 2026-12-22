#!/usr/bin/env bash
# Migrates the flat lessons ledger into the curated store: one file per lesson plus an index.
#
# Why the split. The ledger was a single append-only file and the session hook could only
# afford to inject its top ~10 lines. Past that line the lessons were still on disk and
# still growing, but no session ever saw them again - memory that silently stops being
# memory. The store keeps them reachable: memory/recall.py finds the ones a task needs, and
# each lesson's own file holds the detail.
#
#   lessons.md          INBOX - agents append one line, "date | trigger | rule". Cheap to
#                       write, which is why it stays: a capture step that costs effort is
#                       a capture step that gets skipped.
#   lessons/INDEX.md    CURATED - one line per lesson, newest first. Rebuilt from the store
#                       on every run, so a re-run or a hand-added lesson file never makes
#                       an older entry vanish from the index.
#   lessons/<file>.md   the lesson itself.
#
# Distillation moves inbox lines into the store and generalizes them. This script performs
# the mechanical half: nothing is summarized, nothing is dropped. The inbox is ROTATED
# before reading (mv, then a fresh inbox is recreated), so a lesson appended by a parallel
# session lands in the fresh inbox instead of being read-then-truncated away. Unparseable
# lines go back into the fresh inbox for a human; the processed batch is kept as a
# timestamped backup under the store, with whatever notes the inbox held: only its heading
# goes back. Notes that stay are read by every session and never leave (one inbox had grown
# to 311 lines of them around 2 lessons).
# A run that is cut short (an agent's command is stopped after two minutes) leaves its batch
# beside the inbox, NAME.processing-<process>-...; the next run takes it up. A lesson that is
# filed already, word for word, is not filed again. Without an inbox the run rebuilds the index.
# At the end it names the filed lessons that repeat earlier ones (memory/repeats.py), so that
# nobody has to read the whole index to notice a cause that keeps coming back.
#
#   tools/migrate-lessons.sh --dry-run
#   tools/migrate-lessons.sh [--ledger PATH] [--store PATH]
set -euo pipefail

LEDGER="${CONDUCTOR_LESSONS:-${CLAUDE_CONFIG_DIR:-$HOME/.claude}/conductor/lessons.md}"
STORE=''
DRY_RUN=0
STAMP="$(date +%Y%m%d-%H%M%S)"

while [ $# -gt 0 ]; do
    case "$1" in
        -n|--dry-run) DRY_RUN=1; shift ;;
        --ledger)     [ $# -ge 2 ] || { echo '--ledger needs a value' >&2; exit 2; }
                      LEDGER="$2"; shift 2 ;;
        --store)      [ $# -ge 2 ] || { echo '--store needs a value' >&2; exit 2; }
                      STORE="$2"; shift 2 ;;
        -h|--help)    sed -n '2,/^set /p' "$0" | sed '$d'; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
[ -n "$STORE" ] || STORE="$(dirname "$LEDGER")/lessons"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
: > "$work/began"

# --- what there is to do --------------------------------------------------------------
unfinished=()
for left in "$LEDGER".processing-*; do
    [ -f "$left" ] || continue
    number="${left#"$LEDGER".processing-}"
    number="${number%%-*}"
    if [ "$number" != "$$" ] && kill -0 "$number" 2>/dev/null; then
        echo "left alone, process $number is still filing it: $left" >&2
    else
        unfinished+=("$left")
    fi
done
has_lessons() {
    local f
    for f in "$STORE"/*.md; do
        [ ! -f "$f" ] || [ "${f##*/}" = INDEX.md ] || return 0
    done
    return 1
}
if [ ! -f "$LEDGER" ] && [ "${#unfinished[@]}" -eq 0 ] && ! has_lessons; then
    echo "migrate-lessons: nothing to file: no inbox at $LEDGER, no lessons in $STORE" >&2
    exit 1
fi

# A UTF-8 locale keeps non-Latin letters (the shipped rules mandate Russian replies, so most
# triggers are Cyrillic): under a C locale `[:alnum:]` is ASCII-only and a Russian trigger
# slugged to an empty string, so every such lesson was filed as `DATE-lesson-N.md` and the
# index showed `[lesson-N]` instead of the trigger. The locale is probed once, never assumed.
SLUG_LOCALE=''
for candidate in C.UTF-8 C.utf8 en_US.UTF-8 en_US.utf8; do
    if [ "$(printf 'й' | LC_ALL="$candidate" sed -e 's/[^[:alnum:]]/-/g' 2>/dev/null)" = 'й' ]; then
        SLUG_LOCALE="$candidate"; break
    fi
done
# Lower-casing non-Latin letters is best effort: GNU sed's \L does it, mawk/BSD awk keep
# such letters as they are. Neither tool ever corrupts bytes, so the slug stays readable.
SLUG_LOWER='awk'
if [ -n "$SLUG_LOCALE" ] && [ "$(printf 'Й' | LC_ALL="$SLUG_LOCALE" sed -e 's/.*/\L&/' 2>/dev/null)" = 'й' ]; then
    SLUG_LOWER='sed'
fi
slug_lower() {
    if [ "$SLUG_LOWER" = 'sed' ]; then
        LC_ALL="$SLUG_LOCALE" sed -e 's/.*/\L&/'
    else
        LC_ALL="${SLUG_LOCALE:-C}" awk '{ print tolower($0) }'
    fi
}
# slugs COUNT: the part of the file name for each trigger, one per line in, one per line out. One
# pipeline for all of them: with a few processes for each, 600 lessons took two minutes on Windows.
# grep picks the words out: what is no letter in the locale, a smiley or a damaged byte, stays behind.
slugs() {
    if [ -n "$SLUG_LOCALE" ]; then
        { LC_ALL="$SLUG_LOCALE" grep -aonE '[[:alnum:]]+' || true; } | LC_ALL=C awk -v count="$1" '
            {
                word = $0
                if (split($0, part, ":") == 2) { line = part[1]; word = part[2] }
                slug[line] = slug[line] (slug[line] == "" ? "" : "-") word
            }
            END { for (line = 1; line <= count; line++) print slug[line] }' | slug_lower \
            | LC_ALL="$SLUG_LOCALE" sed -e 's/^\(.\{52\}\).*/\1/' -e 's/-$//'   # GNU cut would count bytes
    else
        LC_ALL=C tr '[:upper:]' '[:lower:]' \
            | LC_ALL=C sed -e 's/[^a-z0-9]\{1,\}/-/g' -e 's/^-//' -e 's/^\(.\{52\}\).*/\1/' -e 's/-$//'
    fi
}

# Rebuild INDEX.md from what is actually IN the store. The previous design wrote the index
# from the current batch only, so every run erased the entries of every earlier run - the
# lesson file survived on disk, but the only entry point (the index) forgot it: exactly the
# "memory that silently stops being memory" failure this tool exists to prevent.
# One awk reads all the files: a few processes per file took fifty seconds on 940 lessons.
# It works on bytes (LC_ALL=C): a damaged one in an old lesson is no reason to complain.
rebuild_index() {
    local f
    {
        printf '# Lessons index\n\n'
        printf 'One line per lesson, newest first, to look through by hand. The lessons a task needs are\n'
        printf 'found by ../memory/recall.py, not by reading this file: it grows to hundreds of lines.\n'
        printf 'New lessons arrive in ../lessons.md (the inbox) and are filed here.\n\n'
        for f in "$STORE"/*.md; do
            [ -f "$f" ] || continue
            case "$f" in */INDEX.md) continue ;; esac
            printf '%s\n' "${f##*/}"
        done | STORE="$STORE" LC_ALL=C awk '
            BEGIN { store = ENVIRON["STORE"] }
            {
                base = $0; path = store "/" base; rule = ""; day = ""; number = 0
                while ((getline line < path) > 0) {
                    number++
                    if (number == 1 && substr(line, 1, 2) == "# ") rule = substr(line, 3)
                    if (day == "" && substr(line, 1, 8) == "- date: ") day = substr(line, 9)
                    if (number > 1 && day != "") break
                }
                close(path)
                if (day == "") day = "undated"
                slug = substr(base, 1, length(base) - 3)
                if (index(slug, day "-") == 1) slug = substr(slug, length(day) + 2)
                printf "- %s [%s](%s) — %s\n", day, slug, base, rule
            }' | LC_ALL=C sort -r | LC_ALL=C awk '/^- undated / { later = later $0 "\n"; next } { print } END { printf "%s", later }'
    } > "$STORE/INDEX.md"
}

# --- pick the batches to process ------------------------------------------------------
# Dry run files into a throwaway folder. A real run rotates the inbox first: after the mv, a
# parallel append recreates a fresh (headerless) inbox instead of writing into the file being
# consumed. Every batch is read where it lies, those of unfinished runs, too: a copy that a full
# disk cut off would be one more batch, with half a lesson at its end.
TARGET="$STORE"
batches=()
if [ "$DRY_RUN" -eq 1 ]; then
    TARGET="$work/store"
    [ ! -f "$LEDGER" ] || batches+=("$LEDGER")
else
    rotated="$(mktemp "$LEDGER.processing-$$-XXXXXX")"
    if [ -f "$LEDGER" ] && ! mv -f "$LEDGER" "$rotated" 2>"$work/refused" && [ -f "$LEDGER" ]; then
        cat "$work/refused" >&2   # gone would mean that a run beside this one has just taken it
        rm -f "$rotated"
        exit 1
    fi
    batches+=("$rotated")
fi
batches+=(${unfinished[@]+"${unfinished[@]}"})
mkdir -p "$TARGET"

# ink: a character that shows. A byte order mark is what Windows PowerShell puts in front of a file.
ink=$'[! \t\r]'
mark=$'\xef\xbb\xbf'
trimmed=''
trim() {
    trimmed="${1#"${1%%$ink*}"}"
    trimmed="${trimmed%"${trimmed##*$ink}"}"
}
# /dev/null: with nothing to file sed would wait for the keyboard.
heading="$(LC_ALL=C sed -n -e "1s/^$mark//" -e '/[^[:space:]]/{' -e '/^[[:space:]]*#/p' -e 'q' -e '}' \
    /dev/null ${batches[@]+"${batches[@]}"})"
trim "$heading"
heading="$trimmed"
if [ "$DRY_RUN" -eq 0 ]; then
    # Append-only on purpose: >> creates the file when absent and never truncates, so a
    # lesson appended by a parallel session in this exact window is preserved whichever
    # side wins. Worst case the heading lands below that lesson - cosmetic, every reader
    # filters header lines by pattern, not position.
    printf '%s' "${heading:+$heading
}" >> "$LEDGER"
fi

# --- read the batches: builtins only, a process for each line is what took the minutes ---
skipped=0
notes=0
days=() triggers=() rules=()

# take_in: the lines of one batch, on standard input.
# `|| [ -n "$line" ]`: a final line with no trailing newline still gets processed -
# read returns non-zero at EOF but has filled $line; without the guard that lesson would
# vanish into the batch backup with no SKIP, no count, no trace.
take_in() {
    local line day trigger rule
    while IFS= read -r line || [ -n "$line" ]; do
        trim "${line#"$mark"}"
        line="$trimmed"
        case "$line" in
            '') continue ;;
            '#'*) [ "$line" = "$heading" ] || notes=$((notes + 1)); continue ;;
        esac

        # A line without all three fields is data we do not understand well enough to file.
        # Losing it silently would be worse than leaving it in the inbox for a human to look at.
        # The date is validated STRICTLY because it becomes part of a file path: anything but
        # a plain ISO date (a slash, a '..') would send the redirect outside the store or into
        # a directory that does not exist - and under set -e that kills the run mid-batch.
        trim "${line%%|*}"
        day="$trimmed" trigger='' rule=''
        case "$day$line" in
            [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"$line")
                case "$line" in *'|'*'|'*)
                    line="${line#*|}"
                    trim "${line%%|*}"
                    trigger="$trimmed"
                    trim "${line#*|}"
                    rule="$trimmed"
                    line="$day | $line" ;;
                esac ;;
        esac
        if [ -z "$trigger" ] || [ -z "$rule" ]; then
            skipped=$((skipped + 1))
            echo "  SKIP (not date|trigger|rule): $line" >&2
            printf '%s\n' "$line" >> "$work/skipped"
            continue
        fi
        days+=("$day") triggers+=("$trigger") rules+=("$rule")
    done
}
worth=() empty=()   # batches to keep, and those with nothing but blank lines and the heading
for batch in ${batches[@]+"${batches[@]}"}; do
    before=$((${#days[@]} + skipped + notes))
    take_in < "$batch"
    if [ $((${#days[@]} + skipped + notes)) -gt "$before" ]; then worth+=("$batch"); else empty+=("$batch"); fi
done
if [ "$skipped" -gt 0 ]; then
    # Once each: a run cut short after giving them back left them in the inbox and in its batch.
    LC_ALL=C awk '!seen[$0]++' "$work/skipped" > "$work/odd"
    skipped="$(wc -l < "$work/odd" | tr -d '[:space:]')"
fi

# --- file the lessons ---------------------------------------------------------------------
names=()
if [ "${#days[@]}" -gt 0 ]; then
    while IFS= read -r slug; do
        names+=("$slug")
    done < <(printf '%s\n' "${triggers[@]}" | slugs "${#days[@]}")
fi
count=0
known=0
filed=()
for ((i = 0; i < ${#days[@]}; i++)); do
    slug="${names[i]:-lesson}"
    lesson="# ${rules[i]}

- date: ${days[i]}
- trigger: ${triggers[i]}
"
    # Two lessons can share a date and a trigger phrasing; never let one overwrite the other.
    file="${days[i]}-$slug.md"
    n=2
    while :; do
        taken=''
        for folder in "$STORE" "$TARGET"; do
            [ ! -e "$folder/$file" ] || taken="$folder/$file"
        done
        if [ -z "$taken" ]; then
            set -C   # refuses a file that a run beside this one has made since that look
            { printf '' > "$TARGET/$file"; } 2>/dev/null || taken="$TARGET/$file"
            set +C
            [ -n "$taken" ] || break
            [ ! -e "$taken" ] || continue
            printf '' > "$taken"   # not there, and no way to make it: this says why, and the run ends
            taken=''
            break
        fi
        there=''
        IFS= read -r -d '' there 2>/dev/null < "$taken" || true   # a folder, or closed to us: not ours
        [ "$there" != "$lesson" ] || break
        # Its beginning and nothing more: the unfinished run was cut short while writing this very lesson.
        # What is not older than this run is being written by one beside it.
        if [ "${#unfinished[@]}" -gt 0 ] && [ -f "$taken" ] && [ "$taken" -ot "$work/began" ]; then
            case "$lesson" in "$there"*)
                if [ "$(wc -c < "$taken")" = "$(printf '%s' "$there" | wc -c)" ]; then
                    taken=''
                    break
                fi ;;
            esac
        fi
        file="${days[i]}-$slug-$n.md"
        n=$((n + 1))
    done
    filed+=("$file")
    if [ -n "$taken" ]; then
        known=$((known + 1))
    else
        printf '%s' "$lesson" > "$TARGET/$file"
        count=$((count + 1))
    fi
done

if [ "$DRY_RUN" -eq 1 ]; then
    echo "dry run: $count lessons would be filed into $STORE ($skipped unparseable, left in the inbox)"
    [ "$known" -eq 0 ] || echo "already filed word for word: $known"
    [ "${#unfinished[@]}" -eq 0 ] || echo "counted in: ${#unfinished[@]} batch(es) of a run that was cut short"
    exit 0
fi

# Unparseable lines really do go back into the inbox - "left for review" must be literal.
if [ "$skipped" -gt 0 ]; then
    # A last line without its end would swallow the first of them.
    [ ! -s "$LEDGER" ] || [ -z "$(tail -c 1 "$LEDGER")" ] || printf '\n' >> "$LEDGER"
    cat "$work/odd" >> "$LEDGER"
fi

rebuild_index

# A processed batch is cheap insurance: the ledger itself is not versioned anywhere.
kept=''
for batch in ${worth[@]+"${worth[@]}"}; do
    backup="$(mktemp "$STORE/.filed-$STAMP-XXXXXX.inbox")"
    mv -f "$batch" "$backup"
    kept="$kept${kept:+, }$backup"
done
for batch in ${empty[@]+"${empty[@]}"}; do
    rm -f "$batch"
done

printf 'filed %s lessons -> %s%s\n' "$count" "$STORE" "${kept:+ (batch kept: $kept)}"
[ "${#unfinished[@]}" -eq 0 ] || printf 'taken up: %s batch(es) of a run that was cut short\n' "${#unfinished[@]}"
[ "$known" -eq 0 ] || printf 'already filed word for word, not filed again: %s\n' "$known"
[ "$skipped" -eq 0 ] || printf 'left in the inbox for review: %s line(s)\n' "$skipped"
[ "$notes" -eq 0 ] || printf '%s line(s) starting with # are now only in the batch\n' "$notes"
printf 'index: %s (%s bytes, %s entries)\n' "$STORE/INDEX.md" \
    "$(wc -c < "$STORE/INDEX.md" | tr -d '[:space:]')" \
    "$(LC_ALL=C grep -c '^- ' "$STORE/INDEX.md" || true)"

if [ "${#filed[@]}" -gt 0 ]; then
    # C:/x, not /c/x (Git Bash's own `pwd -W`): it hands a path with a ' ; ~ or [ in it to Python as it is.
    spelled() { (cd "$1" && { pwd -W 2>/dev/null || pwd; }); }
    here="$(spelled "$(dirname "${BASH_SOURCE[0]}")")"
    repeats="$here/repeats.py"                      # installed: beside this file
    [ -f "$repeats" ] || repeats="$here/../runtime/memory/repeats.py"   # a source checkout
    compared=0
    export PYTHON_MANAGER_AUTOMATIC_INSTALL=false  # the newer `py` and `python` would download a Python
    for python in python3 python 'py -3'; do
        # On Windows python3 is often the Store stub, which exits non-zero untried.
        command -v "${python%% *}" >/dev/null 2>&1 || continue
        # shellcheck disable=SC2086 # `py -3` is two words
        if listing="$(printf '%s\n' "${filed[@]}" | $python -B "$repeats" "$(spelled "$STORE")" 2>/dev/null)"; then
            printf '%s\n' "$listing"
            compared=1
            break
        fi
    done
    [ "$compared" -eq 1 ] || echo 'repeats not compared: Python 3 gave no answer; search the store for the rare words of each new lesson'
fi
exit 0
