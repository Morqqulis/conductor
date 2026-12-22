# Scheduling Playbook

Load trigger: a plan or spec with 3+ provable steps, or 2+ runnable at once. A dispatched executor
follows its dispatch, not this file. Dispatching at all -> orchestration.md first: its WHEN and
SIZE FLOOR decide whether, its HOW writes the prompt.

## Absolute
No turn ends on "waiting" while the WAIT LADDER has a rung left.

## STEPS (before the first edit or dispatch)
One todo row per step, named so that the owner understands it; its state lives there and nowhere
else: no plan file, no copies. Write down once per step, in the row's description where the tool
has one, else as one short block in the conversation: area | needs | proof | weight.
- area: the paths the step may WRITE (a directory covers all under it) and any live service,
  database or config it changes. From graphify-out/ when the project has it, else imports and
  callers; untraced -> `assumed`.
- needs: ids whose result this step uses, or `-`.
- proof: the narrow command or live walk that proves this step alone. weight: light | heavy.
Overlapping areas are NOT independent: order them through `needs`, or move the shared file into a
contract step both need (types, interface, schema). A boundary between two areas or sessions is a
contract step and goes FIRST; then neither side waits.
ready = every need accepted AND the area disjoint from every running step.
accepted = the proof passed on the current tree; for a helper's step, after you read the
load-bearing part of its diff and its proof output yourself.
New work mid-plan -> a new row. The plan lacks what a row needs -> derive it, mark it `assumed`; ask
the owner only what changes the result, as ONE block.

## WAIT LADDER (whenever you would wait: for an agent, a check, a reviewer, the owner)
1. A ready step -> start or dispatch it; the longest first.
2. A returned step -> accept it, or send it back with the finding.
3. Prepare the next step: read its code, draft its contract, its cases and its dispatch prompt.
   Write files only where no running check or step reads them.
4. Nothing left -> a blocking wait; end the turn only where the harness re-invokes you. Name what
   you wait for and which rows it unblocks.
A question for the owner never empties the ladder. Reversible decision -> take it (ask the adviser
where the harness offers a stronger model), note `decided: <what> because <why>` beside the step and
list these in the report. Irreversible -> collect into ONE block; the rest continues.

## SEVERAL WRITERS (helpers or other sessions change the same repository)
orchestration.md PARALLEL MUTATION applies, and:
- Uncommitted work in the main checkout -> the owner commits it first: a worktree does not see it.
- One writer per area, each in its own worktree on a short-lived branch. The main checkout never
  switches branch. The user forbade branches -> one writer at a time, no commits unless asked.
- An executor proves its step with the row's proof, makes ONE commit, reports its sha and stops; a
  later commit voids any verdict on it.
- You accept: the changed files lie inside the area (else back to the executor); your own look; ONE
  reviewer on that sha at once, in parallel with running steps, when skeptic.md calls for one. Then
  merge the sha into one integration branch in a worktree of its own; remove the step's worktree
  (leftovers -> inspect first) and branch.
- Sent back twice -> rethink the step before a third dispatch.
- EARLY START, one level deep: a step may begin on a base that is handed in but not yet accepted when
  it uses the base only through a contract step and shares no live resource with it. It is accepted
  after its base. The base's contract changed -> redo the step; else rebase, rerun its proof.
- The integrated result reaches the working branch after its own check of changed interactions and
  the owner's yes, asked ONCE after the last row (nobody to ask -> keep the branch, name it in the
  report).
- A row in another session's area -> message its owner, or the user; never edit across. Its session
  ended -> ask the user before taking it over.

## HEAVY CHECKS (the scarce resource, not agents)
light = reading, planning, editing, review: run wide. heavy = a full build, a whole suite, a first
build in a fresh worktree, anything that locks a shared build directory: ONE at a time.
Two at once only after memory was sampled while one the plan needs anyway ran alone (Linux
MemAvailable in /proc/meminfo, macOS `memory_pressure`, Windows
`(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory`) and never fell below two thirds of
its start; a build that uses every core, or a shared artifact directory -> one. Swapping or a killed
process -> back to one. Never run a heavy check just to measure.
With several writers the heavy proofs are yours: each dispatch asks for the light proof only.
