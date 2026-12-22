#!/usr/bin/env bash
# Conductor lint: budgets, wiring, placeholders, and model-fit rules.
#
# Budgets are not style preferences. The SessionStart payload is truncated by the harness
# at 10000 characters WITHOUT a warning, so an oversized core does not fail - it silently
# ships a core missing its last rules. Every budget here guards a comparable silent edge.
#
# Exit 0 = PASS, 1 = at least one FAIL, 2 = the linter itself could not run.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME="$ROOT/runtime"
ADAPTERS="$ROOT/adapters"
# shellcheck source=../runtime/hooks/payload.sh
. "$RUNTIME/hooks/payload.sh" || { echo "lint: cannot source payload.sh" >&2; exit 2; }

fails=()
check() { [ "$1" = "0" ] || fails+=("$2"); }
# Bytes, not wc -m: wc -m flips between chars and bytes with the locale, which made the
# same file pass on one machine and fail on another. Bytes are the larger count, so a
# budget that passes in bytes passes under any truncation semantics.
chars() { LC_ALL=C wc -c < "$1" | tr -d '[:space:]'; }

# --- core: the payload the harness actually receives, measured by the shipping code ----
CORE="$RUNTIME/core.md"
[ -f "$CORE" ] || { echo "lint: core.md missing" >&2; exit 2; }
# The deployed core is RENDERED (module base substituted for the placeholder), and a real
# path is longer than the placeholder - so the budget is measured on the rendered form.
grep -q '__CONDUCTOR_DIR__' "$CORE" || \
    check 1 "core.md module-base placeholder missing (a literal machine path breaks playbook loading on every other machine)"
grep -rqE '[A-Za-z]:[\\/]Users[\\/]' "$RUNTIME" && \
    check 1 "literal Windows user path inside runtime/ - machine-specific state in shipped rules: $(grep -rlE '[A-Za-z]:[\\/]Users[\\/]' "$RUNTIME" | head -1)"
RENDER_BASE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/conductor"
command -v cygpath >/dev/null 2>&1 && RENDER_BASE="$(cygpath -m "$RENDER_BASE")"
core_payload=$(payload_length SessionStart "$(sed "s|__CONDUCTOR_DIR__|$RENDER_BASE|g" "$CORE")")
[ "$core_payload" -le 9500 ] && check 0 '' || \
    check 1 "core.md escaped payload over budget: $core_payload/9500 bytes (harness truncates at 10000)"
grep -q 'CONDUCTOR-CORE-v1-7f3a' "$CORE" || check 1 "core.md missing sentinel"

CONTRACT="$RUNTIME/subagent-contract.md"
contract_chars=$(chars "$CONTRACT")
# 3000 pairs with SOFT_CAP in hooks/subagent-start.sh — raise or lower the two together.
[ "$contract_chars" -le 3000 ] && check 0 '' || \
    check 1 "subagent-contract.md over budget: $contract_chars/3000"
grep -q 'CONDUCTOR-SUB-v1' "$CONTRACT" || check 1 "subagent-contract.md missing sentinel"

# --- playbooks: budget + wiring -------------------------------------------------------
# "Wired" = reachable from a surface that actually gets injected: core.md (always in
# context), a hook payload (distill.md arrives via the DISTILL DUE line), or a peer
# playbook (methods.md is reached from implementing/investigating). Playbooks load
# transitively, so a file referenced by any of the three is live; one referenced by none
# is dead weight that no session will ever read.
declare -A BUDGETS=(
    [debugging.md]=7000 [implementing.md]=7700 [investigating.md]=6000
    [orchestration.md]=7400 [skeptic.md]=5000 [distill.md]=3900 [methods.md]=6000
    [verification.md]=5600 [scheduling.md]=5000 [project-rules.md]=3500
)
hook_texts="$(cat "$RUNTIME"/hooks/*.sh 2>/dev/null)"
core_text="$(cat "$CORE")"
for name in "${!BUDGETS[@]}"; do
    p="$RUNTIME/playbooks/$name"
    if [ ! -f "$p" ]; then check 1 "missing playbook $name"; continue; fi
    n=$(chars "$p")
    [ "$n" -le "${BUDGETS[$name]}" ] || check 1 "$name over budget: $n/${BUDGETS[$name]}"
    peer_texts="$(find "$RUNTIME/playbooks" -name '*.md' -not -name "$name" -exec cat {} +)"
    # grep WITHOUT -q on purpose: -q exits at the first match and the abandoned printf
    # takes an EPIPE, which under pipefail fails the whole pipeline on fast readers
    # (ubuntu CI) while passing on buffered ones (Git Bash) - a false "dead wiring" FAIL
    # for every playbook. Plain grep consumes all input; EPIPE cannot happen.
    if ! printf '%s%s%s' "$core_text" "$hook_texts" "$peer_texts" | grep -F "$name" >/dev/null; then
        check 1 "dead wiring: $name not referenced from core.md, any hook, or a peer playbook"
    fi
done

# probes.md holds recognition DATA (manifest -> test command, and similar tables), not injected
# prose: it is loaded by reference from a playbook, and no harness truncates it. The cap is a
# context-cost guard, so it grows when the data has to cover more ecosystems - unlike core.md,
# whose number is fixed by a hard truncation limit and is never raised to fit content.
PROBES="$RUNTIME/snippets/probes.md"
probes_chars=$(chars "$PROBES")
[ "$probes_chars" -le 3600 ] || check 1 "probes.md over budget: $probes_chars/3600"
# The light reviewer: skeptic.md starts it by the name its file gives it, and a name that no longer
# matches makes every review fall back to a helper of twice the price, without a word. The reminder at
# a push knows a review by the same name.
REVIEWER="$RUNTIME/snippets/reviewer.md"
reviewer_chars=$(chars "$REVIEWER")
[ "$reviewer_chars" -le 2100 ] || check 1 "reviewer.md over budget: $reviewer_chars/2100"
reviewer_name="$(sed -n 's/^name: //p' "$REVIEWER" | head -1)"
[ -n "$reviewer_name" ] && grep -qF "\`$reviewer_name\`" "$RUNTIME/playbooks/skeptic.md" || \
    check 1 "the reviewer's name in runtime/snippets/reviewer.md ('$reviewer_name') is not the one runtime/playbooks/skeptic.md starts"
grep -qF "== '$reviewer_name'" "$RUNTIME/hooks/review_reminder.py" || \
    check 1 "the reviewer's name in runtime/snippets/reviewer.md ('$reviewer_name') is not the one runtime/hooks/review_reminder.py counts as a review"

# --- adapter digests: Antigravity truncates silently past its per-rule-file budget -----
# Both digests are generated from adapters/core-body.md; a hand-edited target would be
# silently overwritten by the next build, so staleness is a lint failure, not a warning.
for digest in "$ADAPTERS/cursor/conductor-core.mdc" "$ADAPTERS/antigravity/conductor-core.md"; do
    [ -f "$digest" ] || continue
    n=$(chars "$digest")
    [ "$n" -le 12000 ] || check 1 "digest over Antigravity cap: $(basename "$digest") $n/12000"
done
build_check="$(bash "$ROOT/tools/build-digests.sh" --check 2>&1)" || check 1 "$build_check"

# --- reply-language wiring: the installers switch language by ONE token substitution ---
# The rule corpus is English by design (a Russian corpus pulled the model's visible
# reasoning into Russian whatever the reply line said). Two invariants keep that fix alive:
# the literal token the installers substitute, and the explicit thinking-language rule.
DEPLOY_MD="$ROOT/deploy/global-CLAUDE.md"
# The Cyrillic check is byte-level on purpose: 0xD0-0xD3 are the UTF-8 lead bytes of the
# Cyrillic block and occur in no other UTF-8 sequence (continuation bytes are 0x80-0xBF).
# A [А-Я] character class degrades to a byte range under a C/POSIX locale and
# false-matches em dashes.
cyr_bytes="$(printf '[\320-\323]')"
for f in "$DEPLOY_MD" "$ADAPTERS/core-body.md"; do
    grep -qF 'Answer in Russian' "$f" || \
        check 1 "language token 'Answer in Russian' missing in ${f#$ROOT/} (the installers' substitution would silently no-op)"
    grep -qF 'Explain the result clearly.' "$f" || \
        check 1 "clear-result rule missing in ${f#$ROOT/}"
    tr '\n' ' ' < "$f" | grep -qF 'in the sentence where it first appears' || \
        check 1 "term-explanation rule (explain each term where it first appears) missing in ${f#$ROOT/}"
    tr '\n' ' ' < "$f" | grep -qiF 'short paragraphs' || \
        check 1 "layout rule (short paragraphs, lists, bold key point) missing in ${f#$ROOT/}"
    tr '\n' ' ' < "$f" | grep -iE 'internal reasoning[^.]{0,80}reply language' >/dev/null || \
        check 1 "thinking-language rule (internal reasoning in the reply language) missing in ${f#$ROOT/}"
    if LC_ALL=C grep -q "$cyr_bytes" "$f"; then
        check 1 "Cyrillic text in ${f#$ROOT/} (first hit: line $(LC_ALL=C grep -n "$cyr_bytes" "$f" | head -1 | cut -d: -f1)) - the corpus must stay English so reasoning follows the instructions' language"
    fi
done

# --- absence claims: "no warnings" proven from summary lines let a CI warning ship ------
tr '\n' ' ' < "$RUNTIME/playbooks/verification.md" | grep -qF 'needs the FULL output of every check scanned' || \
    check 1 "absence-claim rule (scan the full output, show the count) missing in runtime/playbooks/verification.md"

# --- reach / reality / claim: errors came from places nobody looked at ---------------
tr '\n' ' ' < "$RUNTIME/playbooks/implementing.md" | grep -qF 'every path a person takes to the same goal' || \
    check 1 "reach rule (every place, every path, every sibling instance) missing in runtime/playbooks/implementing.md"
tr '\n' ' ' < "$RUNTIME/playbooks/debugging.md" | grep -qF 'other instances of the same defect' || \
    check 1 "reach rule for fixes (other instances of the same defect) missing in runtime/playbooks/debugging.md"
tr '\n' ' ' < "$RUNTIME/playbooks/debugging.md" | grep -qF 'conductor/evidence/falsify.py' || \
    check 1 "falsification command (evidence/falsify.py) missing in runtime/playbooks/debugging.md"
# --- the rules that keep rework down: losing one of them silently costs the owner most ---
tr '\n' ' ' < "$CORE" | grep -qF 'never skipped and never multiplied' || \
    check 1 "who-decides rule (a project's required check runs once) missing in runtime/core.md"
grep -qF 'what will be different for them' "$RUNTIME/hooks/user-prompt.sh" || \
    check 1 "say-back rule (the request in plain words before the first edit) missing in runtime/hooks/user-prompt.sh"
tr '\n' ' ' < "$RUNTIME/playbooks/skeptic.md" | grep -qF 'The owner asked, word for word' || \
    check 1 "reviewer prompt lost the owner's own words in runtime/playbooks/skeptic.md"
tr '\n' ' ' < "$RUNTIME/playbooks/scheduling.md" | grep -qF 'No turn ends on "waiting"' || \
    check 1 "no-idling rule missing in runtime/playbooks/scheduling.md"
# Measured 2026-12-22 on a repair that touched money: without these words 0 agents of 3 called the
# independent reviewer; with them put back and nothing else changed, 3 of 3
# (qa/reports/owner-came-back-2026-12-22.md).
for f in "$CORE" "$ADAPTERS/core-body.md"; do
    grep -qF 'apability denials, not advice' "$f" || \
        check 1 "'capability denials, not advice' missing in ${f#$ROOT/} (agents then skip the independent reviewer)"
done
# Playbooks send the agent to "the Capture rule" by name, so the session-start block carries that name.
# A tool that gets neither block nor playbooks has the same rule in its digest.
for f in "$RUNTIME/hooks/lessons-inject.sh" "$ADAPTERS/core-body.md"; do
    tr '\n' ' ' < "$f" | grep -qE 'Capture rule: .*the owner came back' || \
        check 1 "capture rule (a lesson when the owner came back) missing in ${f#$ROOT/}"
done
# says <file> <phrase> <rule>: the phrase stands in the file, wherever its lines are broken
says() { tr -s '\n ' ' ' < "$ROOT/$1" | grep -qF "$2" || check 1 "$3 missing in $1"; }
# In a unique folder: of three trial conversations at the same time two named the same picture, and the
# later one had overwritten it by the time the owner would have opened the first answer.
shown='proof the owner can see (the screenshot of a live walk, in a folder of its own)'
says runtime/core.md 'also the screenshot you checked' "$shown"
says runtime/core.md 'in a unique folder outside the repository' "$shown"
says adapters/core-body.md 'a screen walk with its screenshot' "$shown"
says adapters/core-body.md 'in a unique folder outside the repository' "$shown"
# Each kind of work loads its own text, so the rule stands in every one of them.
known='broken-search rule ("nothing found" counts only beside a known case)'
says runtime/playbooks/investigating.md 'must first find something you know is there' "$known"
says runtime/playbooks/implementing.md 'must first find a known case' "$known"
says runtime/playbooks/debugging.md 'by a search that first finds a known case' "$known"
says adapters/core-body.md 'the same command finds a known case' "$known"
says deploy/global-CLAUDE.md 'the same command finds something you know is there' "$known"
# The reviewer names at most five small findings; that limit must never reach the ones that matter.
serious='reviewer duty to name every finding that is dangerous, noticeable or about money, access or data'
says runtime/snippets/reviewer.md 'or a slip with money, access or data. Report ALL of both.' "$serious"
# Copies are made before Edit and Write only (runtime/hooks/pre-edit-snapshot.sh).
copied='warning that a file changed from the shell leaves no copy to go back to'
says runtime/playbooks/implementing.md 'Edit/Write take them for you, a shell edit does not' "$copied"
says deploy/global-CLAUDE.md 'is changed with Edit/Write only' "$copied"
# The recipe lands in the project's repository, so it may be published with it. A fixed port: on Windows
# two local servers may share one, and a conversation then looks at the site of another.
says runtime/playbooks/implementing.md 'start on a free port' 'run recipe with a free port'
says runtime/playbooks/implementing.md 'stop; no secrets' 'run recipe free of secrets'
# The request to mend stands in the recipe itself: on a small task implementing.md stays closed.
says runtime/playbooks/implementing.md 'last line "A step fails -> mend it here"' 'request to mend, inside the run recipe'
# With Superpowers switched on a repair opens with the skill of that plugin. While this step was missing,
# 0 agents of 5 called the reviewer for a repair that touched money (qa/reports/run-recipe-2026-12-22.md).
says runtime/playbooks/debugging.md 'call the REVIEWER (skeptic.md) before "done"' 'reviewer for a repair that touches danger'
for loaded in debugging implementing; do
    tr '\n' ' ' < "$RUNTIME/playbooks/$loaded.md" | grep -qF 'not verified in the real environment' || \
        check 1 "reality/absence claims missing in runtime/playbooks/$loaded.md (verification.md alone is rarely loaded)"
done
tr '\n' ' ' < "$RUNTIME/playbooks/verification.md" | grep -qF 'not verified in the real environment' || \
    check 1 "reality rule (realistic environment or vendor docs) missing in runtime/playbooks/verification.md"
tr '\n' ' ' < "$RUNTIME/playbooks/skeptic.md" | grep -qF 'most likely counterexample' || \
    check 1 "claim rule (universal words, independent review of outward text) missing in runtime/playbooks/skeptic.md"

# --- placeholders: a rule that says "TBD" is a rule the agent will improvise around ----
while IFS= read -r f; do
    for bad in 'TBD' 'TODO' 'add appropriate' 'fill in' 'similar to'; do
        grep -qF "$bad" "$f" && check 1 "placeholder '$bad' in ${f#$ROOT/}"
    done
done < <(find "$RUNTIME" -name '*.md')

for f in "$CORE" "$CONTRACT"; do
    grep -q 'DONE_WITH_CONCERNS' "$f" && grep -q 'NEEDS_CONTEXT' "$f" || \
        check 1 "status tokens incomplete in ${f#$ROOT/}"
done

# --- model-fit rules (current reasoning-model generation) -------------------------------
# 1. Reasoning-extraction: instructions telling the model to restate, transcribe, or
#    explain its internal reasoning as response text can trigger the frontier model's
#    refusal classifier, which falls back to an older model. Cheap to forbid, expensive to debug.
reasoning_re='(explain|describe|restate|transcribe|reproduce|show|share|walk through)[^.]{0,40}(your |its )?(internal )?(reasoning|thinking|thought process|chain of thought)'
while IFS= read -r f; do
    if grep -qEi "$reasoning_re" "$f"; then
        check 1 "reasoning-extraction phrasing in ${f#$ROOT/} (refusal-classifier risk): $(grep -oEi "$reasoning_re" "$f" | head -1)"
    fi
done < <(find "$RUNTIME" "$ADAPTERS" "$ROOT/deploy" -name '*.md' -o -name '*.mdc' 2>/dev/null)

# 2. Redundant self-verification: current models already re-check their own work, and
#    Anthropic's current-generation guidance is explicit that instructing it again inflates cost
#    without improving results. The gate keeps the CLAIM discipline; it must not ask for
#    an extra pass. Evidence-table rows describing what a claim requires are exempt.
selfcheck_re='(double-check|check (it |your work )?again|verify (it )?(again|twice)|re-verify your)'
while IFS= read -r f; do
    hits="$(grep -nEi "$selfcheck_re" "$f" | grep -viE '\| *(bug fixed|tests pass|feature works|agent completed)' || true)"
    [ -n "$hits" ] && check 1 "redundant self-verification phrasing in ${f#$ROOT/}: $(printf '%s' "$hits" | head -1)"
done < <(find "$RUNTIME" "$ADAPTERS" "$ROOT/deploy" -name '*.md' -o -name '*.mdc' 2>/dev/null)

# --- keep-in-sync conventions ----------------------------------------------------------
# DISTILL_THRESHOLD lives in three files that only a comment kept aligned; a silent
# divergence would make the per-message reminder and the session-start banner disagree.
threshold_files=("$RUNTIME/hooks/lessons-inject.sh" "$RUNTIME/hooks/user-prompt.sh" "$ROOT/tools/doctor.sh")
for f in "${threshold_files[@]}"; do
    definitions="$(grep -E '^[[:space:]]*DISTILL_THRESHOLD=' "$f")"
    if [ "$(printf '%s\n' "$definitions" | grep -c .)" -ne 1 ] || \
            ! grep -qE '^[[:space:]]*DISTILL_THRESHOLD=[0-9]+([[:space:]]+#.*)?[[:space:]]*$' <<< "$definitions"; then
        check 1 "DISTILL_THRESHOLD requires exactly one valid integer definition in ${f#$ROOT/} (non-negative decimal, optional trailing comment)"
    fi
done
thr_variants="$(grep -hE '^[[:space:]]*DISTILL_THRESHOLD=' "${threshold_files[@]}" \
    | sed 's/[[:space:]]*#.*$//;s/^[[:space:]]*//;s/[[:space:]]*$//' | sort -u)"
[ "$(printf '%s\n' "$thr_variants" | wc -l | tr -d '[:space:]')" = "1" ] || \
    check 1 "DISTILL_THRESHOLD diverges across lessons-inject.sh / user-prompt.sh / doctor.sh: $(printf '%s' "$thr_variants" | tr '\n' ' ')"

# --- shell layer: a hook that cannot parse takes the whole discipline down -------------
while IFS= read -r s; do
    bash -n "$s" 2>/dev/null || check 1 "shell syntax error: ${s#$ROOT/}"
done < <(find "$RUNTIME/hooks" "$ROOT/tools" "$ROOT/qa" -name '*.sh' 2>/dev/null; ls "$ROOT"/*.sh 2>/dev/null)

if [ ${#fails[@]} -gt 0 ]; then
    printf 'FAIL: %s\n' "${fails[@]}"
    exit 1
fi
printf 'lint: PASS (core payload %s/9500, contract %s/3000)\n' "$core_payload" "$contract_chars"
exit 0
