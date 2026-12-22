# Distillation Procedure (inbox -> curated memory -> candidate rules)

Trigger: "DISTILL DUE", or the user asks. One command and a look at what it prints, before new
feature work; then go on with the user's task in the same turn. Named undo: the kept batch.

## File the lessons — works without the source checkout

The installed conductor home is the parent of this file's `playbooks` directory (normally
`$CLAUDE_CONFIG_DIR/conductor`, default `~/.claude/conductor`). The inbox is `lessons.md`;
the curated store is `lessons/` with `INDEX.md`. Respect a configured lesson-path override.

1. Run the INSTALLED `memory/migrate-lessons.sh` through bash by its absolute path, `--ledger`
   with the inbox path when it is overridden (`--dry-run` only counts). In a source checkout the
   same utility is `tools/migrate-lessons.sh`. It files every lesson as its own file, returns a
   line it cannot parse to the inbox, keeps the whole batch as a backup, rebuilds the index and
   names the filed lessons that repeat earlier ones.
2. Filed + already filed + left in the inbox = the inbox count. Lines that arrived meanwhile stay
   for next time. A line left for review: put it in the form `date | trigger | rule` and run the
   utility again, else DISTILL DUE never ends. Cut short or failed -> run it again: it takes up
   the `.processing-*` batch by itself. Never delete that batch, never put an older copy over a
   newer inbox, don't claim the inbox processed; what a second run cannot finish, report.
3. Look at the repeats it names; don't read the whole index to find more. A pair that says the
   same: put `SUPERSEDED by <file>: ` after the `# ` of the older one's first line, keep its detail
   (copy a filed lesson aside before you edit it), run the utility again. The same CAUSE for the
   third time: a candidate for a rule, below.
4. Report filed/left counts and the backup in one line. Notes about a filing never go into the
   inbox: every session would read them.

## Graduate a rule — from THIS session, in the Conductor source checkout

Capture and filing never wait for anybody: every session appends its own lessons and files
them as above, with neither a source checkout nor a commit/push. Never send the owner to
another session to have lessons recorded or sorted.
Recurring lessons are CANDIDATES, not automatic additions to every session's rules; they
stay filed whatever happens to the candidate.

Find the checkout before calling it absent: `$CONDUCTOR_SOURCE`, else the one line in
`<conductor home>/source-checkout`. Neither -> ask the owner ONCE where the Conductor
source lives on this machine and write the answer there (`none` when it does not).
- Present -> graduate now, as its own unit IN that directory (its CLAUDE.md and decisions
  apply; a guard a program can enforce beats one more line of text). First read
  `<conductor home>/rule-candidates.md` and take what waits there too.
- Absent (`none`, a cloud session, somebody else's install) -> append the candidate to
  `<conductor home>/rule-candidates.md` as a brief that stands alone: the incidents with
  dates, the proposed rule or guard, where it belongs. Report it once, as filed - not as an
  errand for the owner. A graduated or declined candidate is removed from that file.

In the checkout, apply the control-group method (methods.md, first row) to the candidate.
Measure current limits with `bash qa/lint.sh` before editing. Change `runtime/` or
`adapters/core-body.md` sources, never a live installed rule. Build affected digests with
`bash tools/build-digests.sh`; run applicable checks and lint, then deploy and compare
the installed files with their rendered sources. Commit/push follows the user's authority.
Never invent missing `qa/`, `tools/` or installer paths inside the runtime.
