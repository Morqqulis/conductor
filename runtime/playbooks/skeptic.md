# Skeptic Playbook — the independent reviewer

Load trigger: a reviewer is due (below), a report must be trusted, or a review is asked for and
there is no /code-review skill.

## When, and how many
ONE reviewer, ONCE per finished piece of work, after your own gate and before "done" and the main
branch, when the piece
- is large: 300 or more changed lines of code (tests, docs, lockfiles, generated files aside);
- touches danger: sign-in, permissions, money, keys, stored data or its migration, a release;
- was done by somebody you did not watch (a helper, a hand-in): the gap between a REPORT and the
  artifact is the one place your own gate cannot reach;
- or is outward text with facts about the system (a letter, a guide): the reviewer gets only that
  text and the code, never your conclusions.
A reviewer policy the owner recorded replaces this list; several reviewers only at their request.
Anything smaller and safe: your own gate is the proof, a reviewer would only re-derive it.
Before dispatching, go through the case list of implementing.md Step 3 against the final diff and
repair what you find: a reviewer's round is for what you cannot see, not for what you skipped.
The tree under review stands still during the round; a commit in a worktree of its own lets other
work go on elsewhere. The round comes before the push; a change that went out without it gets it
now, and the owner hears that.

## Dispatch
Helper type `conductor-reviewer`: shell and files only, and the review protocol is its own text, so
it starts with a fraction of a general helper's context. The prompt is verbatim, fill the <> slots;
<report-file> lies OUTSIDE the repo tree:
```
The owner asked, word for word: <every message that shapes this task, quoted>
Changed: <diff command or paths>. How to run it: <command, test data>. The author claims: <lines>.
Cases and places the author listed: <the list>.
Leave alone: <limits, recorded decisions that bear on it>.
Report file: <report-file>
Conductor preset: review|<tier>
```
The proof needs a browser or a connected service, or there is no such type -> a general helper with
the same prompt, opening with "First read <module base>/snippets/reviewer.md and work by it."

## After the report (the author's side)
- Check each finding against the artifact yourself; a refuted one is answered with the fact. The
  report file fills during the round: start on what it holds, repair after it.
- Repair everything confirmed in ONE go, SMALL included. For each: search for the same defect
  elsewhere, and run Step 3's list on the repair itself — most of what second rounds find is a
  trace of the first repair.
- There before your change -> not yours to repair unasked, and not to be kept quiet: the owner
  hears of EVERY old one about money, access or data, in plain words with your advice, however
  small the reviewer rated it; the other old ones in one line.
- "Could not verify" -> run the named check yourself; impossible -> that claim is not DONE.
- A second round ONLY when a repair touched danger or rebuilt a part: a fresh reviewer gets the
  repair and its neighbours, not the whole work. No DANGER left -> the rounds are over; SMALL
  findings never start one, leftovers are named to the owner.
- DANGER again in round two -> stop patching: the approach is wrong; rethink it (methods.md)
  before the next edit. Again in round three -> BLOCKED, both lists go to the owner.
- A confirmed DANGER is a lesson: one line to ~/.claude/conductor/lessons.md
  (date | trigger | rule).

## Inline mode (no subagents, or a review with no /code-review skill)
Your own work: in a SEPARATE message from the one that wrote it; another's diff: at once. Follow
the four steps and the output form of snippets/reviewer.md, then the rules above.

## Assumptions pass (before the verdict)
"What must be TRUE for this to be correct?" List it, tag each PROVEN (ran or read) or ASSUMED:
every ASSUMED is a candidate finding. "Never", "only", "all", "nobody" are tested against their
most likely counterexample before they stand.

## A guard's own words are a claim
- "catches X" -> one probe per spelling of X; the compiler accepts more than you thought of;
- "is invoked" -> find its name in scripts and CI, rename it, watch "executed 0 of 1";
- "guarantees scope S" -> a gate proves the configuration it COMPILED: platform-gated code sits
  outside every local green;
- "tests rule R" -> the tool must match R (a lint ban is proven by the linter, not a compile).

## A second model (optional)
A model of another family has other blind spots. Only when `~/.claude/conductor/crossmodel.conf`
exists (first line without `#` = the command, `<prompt>` its placeholder): put snippets/reviewer.md
and the prompt into a temp file, pass it as `"$(cat <file>)"`; at T3 probe with "Reply with
exactly: pong" under an OUTER `timeout 25`, then dispatch under `timeout 300`. Its verdict is a
report, never evidence. Unavailable -> the usual reviewer, and the report says so.
