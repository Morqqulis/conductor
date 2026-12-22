#!/usr/bin/env bash
# Conductor per-prompt reminder (UserPromptSubmit). One short line, deliberately: this
# fires on every user message, so it re-anchors Step 0 and the gates without re-paying
# for the core, which the session-start hook already placed in context.
#
# It also escalates DISTILL DUE: the session-start mention fires once and reliably loses
# to the user's actual task, so an overdue inbox is repeated here until someone distills.
#
# Fails OPEN: a reminder is never worth blocking a prompt over.
set -uo pipefail

# The hook payload (JSON with the user's message) arrives on stdin; a builtin read keeps
# the common path free of extra processes.
payload=''
IFS= read -r -d '' -t 2 payload || true

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=payload.sh
. "$HOOK_DIR/payload.sh" 2>/dev/null || exit 0

# ${HOME:-}: these hooks fail OPEN, and under `set -u` an unset HOME is a fatal expansion.
CONDUCTOR_HOME="${CONDUCTOR_HOME:-${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}/conductor}"
LEDGER="${CONDUCTOR_LESSONS:-$CONDUCTOR_HOME/lessons.md}"
DISTILL_THRESHOLD=12   # keep in sync with lessons-inject.sh

# The reply-language rule rides on every message: it is the rule users notice first when it
# slips. The saved installer choice names the language. Without a usable saved value the
# reminder must not guess: "the user's language" made a model answer an English task prompt
# in English against an explicit "Answer in Russian" rule (measured on the bench).
reply='the language your rules set'
if [ -f "$CONDUCTOR_HOME/reply-language" ]; then
    saved="$(head -n 1 "$CONDUCTOR_HOME/reply-language" 2>/dev/null | tr -d '\r')"
    case "$saved" in
        [rR][uU]) reply=Russian ;;   # installers before 2026-09-28 saved it as typed
        [eE][nN]) reply=English ;;
        [aA][zZ]) reply=Azerbaijani ;;
        [A-Za-z]*) case "$saved" in *[!A-Za-z\ -]*) ;; *) reply="$saved" ;; esac ;;
    esac
fi

# Claude Code runs this hook for its own notices too: a background command has finished, a helper
# hands in its report. One long conversation held 54 of them beside 17 messages of the owner. They
# ask for no change, and every reminder stays in the context: a notice gets the reply language and
# the one rule that concerns it. A message that goes on after the closing mark is the owner's: they
# have pasted a notice and say what they want.
notice='"prompt"[[:space:]]*:[[:space:]]*"(<task-notification>|<agent-message [^>]*>[^[]{0,8}\[Subagent hand-back\])'
notice_end='</(task-notification|agent-message)>(\\[nrt]|[[:space:]])*"[[:space:]]*[,}]'
if [[ $payload =~ $notice && $payload =~ $notice_end ]]; then
    emit_payload UserPromptSubmit "[Conductor active] An automatic notice, not the owner's words. Its report is a claim: inspect the result itself before you rely on it, then go on with the work. Whatever you write to the owner: in $reply (unless an owner decision names another language), in plain everyday words, each sentence on its own line." || exit 0
    exit 0
fi

# The request said back in plain words is here because a rule read once at the start is
# forgotten by the tenth message, and a misread request costs more than any other mistake. It
# is asked for as the OPENING of the reply on purpose: "before the first edit" was kept in none
# of 8 trial conversations, not even with a reminder at that edit; as the opening, in 6 of 6.
line='[Conductor active] Step 0 first; gates and counters in force; state lives in the todo list. A message that asks for a change: OPEN your reply, before any tool call, with one or two plain sentences to the owner on what will be different for them when it is done and what stays untouched; two readings with different results -> ask ONE question instead.'
line="$line Reply in $reply (unless an owner decision names another language), in plain everyday words: explain every term a non-programmer may not know (English or programming words, abbreviations, commands, file or tool names, Conductor labels) in the sentence where it first appears. Lay it out for scanning: each sentence on its own line, short paragraphs, a list for parallel items or steps, the key point in bold, no wall of text; a few emoji only as status or attention markers."
if [ -f "$LEDGER" ]; then
    n="$(grep -cvE '^[[:space:]]*(#|$)' "$LEDGER" 2>/dev/null || true)"
    case "$n" in ''|*[!0-9]*) n=0 ;; esac
    if [ "$n" -gt "$DISTILL_THRESHOLD" ]; then
        # At most once an hour per session: repeated on every message it arrived mid-task and
        # was tuned out. The session start still announces it.
        sid=''
        if [[ "$payload" =~ \"session_id\"[[:space:]]*:[[:space:]]*\"([A-Za-z0-9_-]{1,128})\" ]]; then
            sid="${BASH_REMATCH[1]}"
        fi
        stamp="$CONDUCTOR_HOME/.distill-reminded-${sid:-unknown}"
        if [ -z "$(find "$stamp" -mmin -60 2>/dev/null)" ]; then
            line="$line DISTILL DUE: $n lessons in the inbox - run playbooks/distill.md before new feature work."
            : > "$stamp" 2>/dev/null || true
            find "$CONDUCTOR_HOME" -maxdepth 1 -name '.distill-reminded-*' -mmin +1440 -delete 2>/dev/null || true
        fi
    fi
fi
emit_payload UserPromptSubmit "$line" || exit 0
exit 0
