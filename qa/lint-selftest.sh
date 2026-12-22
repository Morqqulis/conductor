#!/usr/bin/env bash
# Negative self-test for qa/lint.sh: proves the linter actually FAILS on each class of
# violation it guards. "Every rule was proven by deliberate violation" was a one-off
# historical act; this file encodes it as a repeatable check.
#
# Method: copy the lint-relevant tree into a fresh temp dir, mutate exactly one thing per
# case, run the COPY's lint.sh, assert exit 1 plus the expected FAIL substring, then
# restore the mutated file(s) from the pristine source. Case 0 asserts the unmutated
# copy passes. The real repo is never touched.
#
# lint-selftest.sh 2/4 runs every fourth case, from the second on: qa/all.py starts the four parts
# at the same time, because one after another the cases take minutes on Windows.
#
# Exit 0 = every case behaved as expected, 1 otherwise.
set -euo pipefail

PART="${1:-1/1}"
[[ "$PART" =~ ^([1-9][0-9]*)/([1-9][0-9]*)$ ]] && [ "${BASH_REMATCH[1]}" -le "${BASH_REMATCH[2]}" ] ||
    { echo "usage: lint-selftest.sh [part/parts], as in 2/4" >&2; exit 2; }
mine="${BASH_REMATCH[1]}"
parts="${BASH_REMATCH[2]}"
number=0
# my_turn: counts one more case; success when it belongs to this part
my_turn() {
    number=$((number + 1))
    [ $(((number - mine) % parts)) -eq 0 ]
}

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SANDBOX="$(mktemp -d "${TMPDIR:-/tmp}/conductor-lint-selftest.XXXXXX")"
WORK="$SANDBOX/repo"
mkdir "$WORK"
trap 'rm -rf "$SANDBOX"' EXIT

for d in runtime adapters deploy qa tools; do
    [ -d "$SRC/$d" ] || { echo "selftest: missing source dir $SRC/$d" >&2; exit 1; }
    cp -R "$SRC/$d" "$WORK/$d"
done

pass=0
fail=0
lint_rc=0
lint_out=''

run_lint() {
    lint_out="$(bash "$WORK/qa/lint.sh" 2>&1)" && lint_rc=0 || lint_rc=$?
}

# restore <relpath>... - put pristine copies of mutated files back into the work tree
restore() {
    local rel
    for rel in "$@"; do
        cp -f "$SRC/$rel" "$WORK/$rel"
    done
}

# expect_fail <case name> <expected FAIL substring> <mutated relpaths...>
expect_fail() {
    local name="$1" want="$2"
    shift 2
    my_turn || { restore "$@"; return 0; }
    run_lint
    if [ "$lint_rc" -eq 1 ] && printf '%s' "$lint_out" | grep -qF "$want"; then
        echo "selftest PASS: $name"
        pass=$((pass + 1))
    else
        echo "selftest FAIL: $name (lint exit=$lint_rc, expected exit 1 with substring: $want)"
        printf '%s\n' "$lint_out" | sed 's/^/    lint| /'
        fail=$((fail + 1))
    fi
    restore "$@"
}

# --- case 0: the unmutated copy must PASS --------------------------------------------
run_lint
if [ "$lint_rc" -eq 0 ]; then
    echo "selftest PASS: unmutated copy passes"
    pass=$((pass + 1))
else
    echo "selftest FAIL: unmutated copy passes (lint exit=$lint_rc, expected 0)"
    printf '%s\n' "$lint_out" | sed 's/^/    lint| /'
    fail=$((fail + 1))
fi

# The same complete tree must pass when its root contains spaces. Peer-only
# references (methods.md) must survive filename handling, not just direct wiring.
mv "$WORK" "$SANDBOX/repo with spaces"
WORK="$SANDBOX/repo with spaces"
run_lint
if [ "$lint_rc" -eq 0 ]; then
    echo "selftest PASS: root path with spaces"
    pass=$((pass + 1))
else
    echo "selftest FAIL: root path with spaces (lint exit=$lint_rc, expected 0)"
    printf '%s\n' "$lint_out" | sed 's/^/    lint| /'
    fail=$((fail + 1))
fi
mv "$WORK" "$SANDBOX/repo"
WORK="$SANDBOX/repo"

# --- case 1: core sentinel removed ---------------------------------------------------
sed -i 's/CONDUCTOR-CORE-v1-7f3a//g' "$WORK/runtime/core.md"
expect_fail "core sentinel removed" \
    "core.md missing sentinel" \
    runtime/core.md

# --- case 2: core payload over budget ------------------------------------------------
# Baseline payload sits close to the 9500 cap; 600 appended chars clear it with margin.
{ printf 'X%.0s' $(seq 1 600); printf '\n'; } >> "$WORK/runtime/core.md"
expect_fail "core payload over budget" \
    "core.md escaped payload over budget" \
    runtime/core.md

# --- case 3: playbook dead-wiring ----------------------------------------------------
# No playbook is referenced ONLY from core.md - lint's wiring is transitive over
# core + hooks + peer playbooks, and every playbook has at least one peer/hook edge.
# skeptic.md has exactly four inbound edges (core.md, debugging.md, orchestration.md, scheduling.md);
# severing all of them is the minimal mutation that makes a playbook genuinely dead.
sed -i 's/skeptic\.md/skepticX.md/g' "$WORK/runtime/core.md" "$WORK/runtime/playbooks/debugging.md" \
    "$WORK/runtime/playbooks/orchestration.md" "$WORK/runtime/playbooks/scheduling.md"
expect_fail "playbook dead-wiring (skeptic.md unreferenced)" \
    "dead wiring: skeptic.md" \
    runtime/core.md runtime/playbooks/debugging.md runtime/playbooks/orchestration.md runtime/playbooks/scheduling.md

# --- case 4: placeholder text in a runtime .md ---------------------------------------
printf '\nTBD\n' >> "$WORK/runtime/playbooks/debugging.md"
expect_fail "placeholder 'TBD' injected into runtime .md" \
    "placeholder 'TBD' in runtime/playbooks/debugging.md" \
    runtime/playbooks/debugging.md

# --- case 5: status tokens incomplete ------------------------------------------------
sed -i 's/DONE_WITH_CONCERNS//g' "$WORK/runtime/core.md"
expect_fail "status tokens incomplete (DONE_WITH_CONCERNS removed)" \
    "status tokens incomplete in runtime/core.md" \
    runtime/core.md

# --- case 6: stale generated digest --------------------------------------------------
printf '\nDigest staleness marker line.\n' >> "$WORK/adapters/core-body.md"
expect_fail "stale generated digest (core-body.md edited, digests not rebuilt)" \
    "stale generated file" \
    adapters/core-body.md

# --- case 7: language token removed --------------------------------------------------
sed -i 's/Answer in Russian/Answer in French/g' "$WORK/deploy/global-CLAUDE.md"
expect_fail "language token 'Answer in Russian' removed" \
    "language token 'Answer in Russian' missing in deploy/global-CLAUDE.md" \
    deploy/global-CLAUDE.md

# --- case 8: thinking-language rule removed ------------------------------------------
sed -i '/[Ii]nternal reasoning/d' "$WORK/deploy/global-CLAUDE.md"
expect_fail "thinking-language rule line removed" \
    "thinking-language rule" \
    deploy/global-CLAUDE.md

# --- case 9: clear-result rule removed ------------------------------------------------
sed -i '/Explain the result clearly\./d' "$WORK/deploy/global-CLAUDE.md"
expect_fail "clear-result rule line removed" \
    "clear-result rule missing in deploy/global-CLAUDE.md" \
    deploy/global-CLAUDE.md

# --- case 9b: term-explanation rule removed ------------------------------------------
sed -i 's/in the sentence where it/somewhere near where it/' "$WORK/adapters/core-body.md"
expect_fail "term-explanation rule removed from the digest body" \
    "term-explanation rule (explain each term where it first appears) missing in adapters/core-body.md" \
    adapters/core-body.md

# --- case 9c: layout rule removed ----------------------------------------------------
sed -i 's/short paragraphs/brief paragraphs/' "$WORK/adapters/core-body.md"
expect_fail "layout rule removed from the digest body" \
    "layout rule (short paragraphs, lists, bold key point) missing in adapters/core-body.md" \
    adapters/core-body.md

# --- case 9d: absence-claim rule removed ----------------------------------------------
sed -i 's/needs the FULL output of every check scanned/needs a look at the checks/' "$WORK/runtime/playbooks/verification.md"
expect_fail "absence-claim rule removed from the verification playbook" \
    "absence-claim rule (scan the full output, show the count) missing in runtime/playbooks/verification.md" \
    runtime/playbooks/verification.md

# --- case 9e-9g: reach, reality and claim rules removed ----------------------------------
sed -i 's/every path a person takes to the same goal/the main path/' "$WORK/runtime/playbooks/implementing.md"
expect_fail "reach rule removed" \
    "reach rule (every place, every path, every sibling instance) missing in runtime/playbooks/implementing.md" \
    runtime/playbooks/implementing.md
sed -i 's/not verified in the real environment/fine/' "$WORK/runtime/playbooks/implementing.md"
expect_fail "reality line removed from a loaded playbook" \
    "reality/absence claims missing in runtime/playbooks/implementing.md (verification.md alone is rarely loaded)" \
    runtime/playbooks/implementing.md
sed -i 's/and never multiplied/and always repeated/' "$WORK/runtime/core.md"
expect_fail "who-decides rule removed" \
    "who-decides rule (a project's required check runs once) missing in runtime/core.md" \
    runtime/core.md
sed -i 's/what will be different for them/the plan/' "$WORK/runtime/hooks/user-prompt.sh"
expect_fail "say-back rule removed" \
    "say-back rule (the request in plain words before the first edit) missing in runtime/hooks/user-prompt.sh" \
    runtime/hooks/user-prompt.sh
sed -i 's/The owner asked, word for word/Claimed/' "$WORK/runtime/playbooks/skeptic.md"
expect_fail "the owner's words removed from the reviewer prompt" \
    "reviewer prompt lost the owner's own words in runtime/playbooks/skeptic.md" \
    runtime/playbooks/skeptic.md
sed -i 's/^name: .*/name: reviewer/' "$WORK/runtime/snippets/reviewer.md"
expect_fail "the light reviewer renamed in its own file only" \
    "is not the one runtime/playbooks/skeptic.md starts" \
    runtime/snippets/reviewer.md
sed -i "s/== 'conductor-reviewer'/== 'reviewer'/" "$WORK/runtime/hooks/review_reminder.py"
expect_fail "the reminder at a push does not know the light reviewer" \
    "is not the one runtime/hooks/review_reminder.py counts as a review" \
    runtime/hooks/review_reminder.py
sed -i 's/No turn ends on "waiting"/Waiting is fine/' "$WORK/runtime/playbooks/scheduling.md"
expect_fail "no-idling rule removed" \
    "no-idling rule missing in runtime/playbooks/scheduling.md" \
    runtime/playbooks/scheduling.md
sed -i 's/Capability denials, not advice/Rules/' "$WORK/runtime/core.md"
expect_fail "the words that keep the independent reviewer called removed" \
    "'capability denials, not advice' missing in runtime/core.md" \
    runtime/core.md
sed -i 's/the owner came back/something went wrong/' "$WORK/runtime/hooks/lessons-inject.sh"
expect_fail "capture rule without the owner coming back" \
    "capture rule (a lesson when the owner came back) missing in runtime/hooks/lessons-inject.sh" \
    runtime/hooks/lessons-inject.sh
sed -i 's/also the screenshot you checked/a word about it/' "$WORK/runtime/core.md"
expect_fail "screenshot rule removed" \
    'proof the owner can see (the screenshot of a live walk, in a folder of its own) missing in runtime/core.md' \
    runtime/core.md
sed -i 's/in a unique folder outside the repository/wherever it lies/' "$WORK/runtime/core.md"
expect_fail "screenshot allowed to land in the repository" \
    'proof the owner can see (the screenshot of a live walk, in a folder of its own) missing in runtime/core.md' \
    runtime/core.md
sed -i 's/must first find/may find/' "$WORK/runtime/playbooks/investigating.md"
expect_fail "broken-search rule removed from a playbook" \
    'broken-search rule ("nothing found" counts only beside a known case) missing in runtime/playbooks/investigating.md' \
    runtime/playbooks/investigating.md
sed -i 's/proof only when the same command/proof when a command/' "$WORK/deploy/global-CLAUDE.md"
expect_fail "broken-search rule removed from the values file" \
    'broken-search rule ("nothing found" counts only beside a known case) missing in deploy/global-CLAUDE.md' \
    deploy/global-CLAUDE.md
sed -i 's/Report ALL of both/Report the worst/' "$WORK/runtime/snippets/reviewer.md"
expect_fail "the limit on small findings spread to the serious ones" \
    'reviewer duty to name every finding that is dangerous, noticeable or about money, access or data missing in runtime/snippets/reviewer.md' \
    runtime/snippets/reviewer.md
sed -i 's/, a shell edit does not//' "$WORK/runtime/playbooks/implementing.md"
expect_fail "warning about shell edits removed from a playbook" \
    'warning that a file changed from the shell leaves no copy to go back to missing in runtime/playbooks/implementing.md' \
    runtime/playbooks/implementing.md
sed -i 's/with Edit\/Write only/with any tool/' "$WORK/deploy/global-CLAUDE.md"
expect_fail "warning about shell edits removed from the values file" \
    'warning that a file changed from the shell leaves no copy to go back to missing in deploy/global-CLAUDE.md' \
    deploy/global-CLAUDE.md
sed -i 's/start on a free port/start/' "$WORK/runtime/playbooks/implementing.md"
expect_fail "run recipe with whatever port" \
    'run recipe with a free port missing in runtime/playbooks/implementing.md' \
    runtime/playbooks/implementing.md
sed -i 's/; no secrets//' "$WORK/runtime/playbooks/implementing.md"
expect_fail "secrets allowed into the run recipe" \
    'run recipe free of secrets missing in runtime/playbooks/implementing.md' \
    runtime/playbooks/implementing.md
sed -i 's/last line "A step fails -> mend it here"/mend it/' "$WORK/runtime/playbooks/implementing.md"
expect_fail "run recipe that does not ask to be mended" \
    'request to mend, inside the run recipe missing in runtime/playbooks/implementing.md' \
    runtime/playbooks/implementing.md
sed -i 's/REVIEWER (skeptic.md) before "done"/completion gate/' "$WORK/runtime/playbooks/debugging.md"
expect_fail "reviewer dropped from the repair of something dangerous" \
    'reviewer for a repair that touches danger missing in runtime/playbooks/debugging.md' \
    runtime/playbooks/debugging.md
sed -i 's/other instances of the same defect/nothing else/' "$WORK/runtime/playbooks/debugging.md"
expect_fail "reach rule for fixes removed" \
    "reach rule for fixes (other instances of the same defect) missing in runtime/playbooks/debugging.md" \
    runtime/playbooks/debugging.md
sed -i 's/not verified in the real environment/probably fine/' "$WORK/runtime/playbooks/verification.md"
expect_fail "reality rule removed" \
    "reality rule (realistic environment or vendor docs) missing in runtime/playbooks/verification.md" \
    runtime/playbooks/verification.md
sed -i 's/most likely counterexample/usual case/' "$WORK/runtime/playbooks/skeptic.md"
expect_fail "claim rule removed" \
    "claim rule (universal words, independent review of outward text) missing in runtime/playbooks/skeptic.md" \
    runtime/playbooks/skeptic.md

# --- case 10: Cyrillic injected into the deploy corpus -------------------------------
printf '\nПроверка связи.\n' >> "$WORK/deploy/global-CLAUDE.md"
expect_fail "Cyrillic text injected into deploy/global-CLAUDE.md" \
    "Cyrillic text in deploy/global-CLAUDE.md" \
    deploy/global-CLAUDE.md

# --- case 11: reasoning-extraction phrasing ------------------------------------------
printf '\nExplain your reasoning before answering.\n' >> "$WORK/runtime/playbooks/debugging.md"
expect_fail "reasoning-extraction phrasing injected" \
    "reasoning-extraction phrasing in runtime/playbooks/debugging.md" \
    runtime/playbooks/debugging.md

# --- case 12: redundant self-verification phrasing -----------------------------------
printf '\nAlways double-check your work.\n' >> "$WORK/runtime/playbooks/debugging.md"
expect_fail "redundant self-verification phrasing injected" \
    "redundant self-verification phrasing in runtime/playbooks/debugging.md" \
    runtime/playbooks/debugging.md

# --- case 13: shell syntax error in a hook -------------------------------------------
# Not payload.sh: lint sources that one directly and would exit 2 (linter broken), not 1.
printf '\nfi\n' >> "$WORK/runtime/hooks/session-start.sh"
expect_fail "shell syntax error injected into a hook" \
    "shell syntax error: runtime/hooks/session-start.sh" \
    runtime/hooks/session-start.sh

# --- case 14: the new verification playbook must retain its budget guard ---------------
{ printf 'X%.0s' $(seq 1 5001); printf '\n'; } >> "$WORK/runtime/playbooks/verification.md"
expect_fail "verification playbook over budget" \
    "verification.md over budget:" \
    runtime/playbooks/verification.md

# --- threshold: each consumer needs one valid declaration, and all must agree ---------
threshold_files=(runtime/hooks/lessons-inject.sh runtime/hooks/user-prompt.sh tools/doctor.sh)
for rel in "${threshold_files[@]}"; do
    want="DISTILL_THRESHOLD requires exactly one valid integer definition in $rel"
    sed -i '/^DISTILL_THRESHOLD=/d' "$WORK/$rel"
    expect_fail "threshold missing: $rel" "$want" "$rel"

    grep '^DISTILL_THRESHOLD=' "$SRC/$rel" >> "$WORK/$rel"
    expect_fail "threshold duplicated: $rel" "$want" "$rel"

    for value in '' invalid; do
        sed -i "s/^DISTILL_THRESHOLD=.*/DISTILL_THRESHOLD=$value/" "$WORK/$rel"
        expect_fail "threshold invalid ('$value'): $rel" "$want" "$rel"
    done

    sed -i 's/^DISTILL_THRESHOLD=.*/DISTILL_THRESHOLD=999/' "$WORK/$rel"
    expect_fail "threshold diverges: $rel" "DISTILL_THRESHOLD diverges" "$rel"
done

# Identical invalid values must not be accepted merely because they agree.
for rel in "${threshold_files[@]}"; do
    sed -i 's/^DISTILL_THRESHOLD=.*/DISTILL_THRESHOLD=invalid/' "$WORK/$rel"
done
expect_fail "all thresholds identically invalid" \
    "DISTILL_THRESHOLD requires exactly one valid integer definition" "${threshold_files[@]}"

# --- summary -------------------------------------------------------------------------
total=$((pass + fail))
echo "selftest: $pass/$total cases passed (part $PART; $number cases and the two unchanged copies in all)"
[ "$fail" -eq 0 ] || exit 1
exit 0
