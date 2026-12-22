# Implementing Playbook

Load trigger: implement classification; or tempted to code before reading.

## Absolute
No edit before the touched region has been read in this session.

## SAFE UNDO (all tiers)
Before the FIRST write, NAME exact per-file pre-task snapshots: bytes and existence,
(taken automatically: $CONDUCTOR_HOME/snapshots/<session id>/index.tsv lists ORIG <sha256> <path>,
ABSENT or TOOBIG per file; ORIG bytes are in <sha256 of the path>.orig there)
including dirty and untracked files. Record expected post-edit bytes/existence and your
own hunks separately from test hunks. HEAD is not a baseline unless affected paths were
verified clean, tracked and byte-identical at task start. No named snapshot -> no edit.
Before undo/reapply/removal, compare current state with that expected state. Mismatch,
active concurrent writer or unclear ownership -> preserve both states and ask; do not
overwrite newer/user edits or refresh expectations to bypass the check.
Reverse only your hunks. Remove a new file only with recorded pre-task absence AND proof
the entire current file is yours. Own deletion requires a recoverable pre-task snapshot.
No blanket stash/reset/clean; even path-scoped stash may hide user/test hunks. Falsify in
an isolated copy of CURRENT files/tests; debugging.md has the guarded example.
T1 display-only prose: small snapshot + diff review suffice; no test/build ritual.
Iron Law 3 still gates irreversible actions.

## Restraint (scope is a contract, not a starting point)
Finish the requested scope; no unrequested features, refactors, helpers or hypothetical needs.
Validate user input/external APIs/untrusted data; trust internal contracts. Handle real errors,
edge cases and structured logs, not impossible cases. Prefer changing code to flags or shims
when nothing needs the old path. Flag a mistaken request or better approach briefly, then do
as asked; do not silently change scope. Restraint never lowers production quality.

## Step 1 — Decomposition triage (before any detail work)
Does the request contain more than one independently deliverable outcome? Yes -> split into
units; each unit gets its own Step 0 record and its own counters. No -> continue.
A plan core MODULES sends to scheduling.md -> load it before the first edit, unless a
dispatched executor.

## Step 2 — Branch on an observable predicate
At T2+, name "essence: <e> -> method: <m>" per playbooks/methods.md; uncertainty picks method.
Do the named files/behaviors already exist? (Glob/Grep them — do not assume.)

### A. Existing surface
1. Read the FULL touched regions, not just the target lines.
2. About to change an exported/public contract -> run probes.md#caller-count FIRST.
   Result >5 callers -> re-tier (core rules) before the first edit.
3. Work in behavior-preserving steps; run the relevant check between steps, not only at the end.
4. Scope fence: an adjacent edit is legal ONLY if declared BEFORE making it — a line in the
   current message: "adjacent: <file> — <why>". The report aggregates the declarations; an
   undeclared adjacent edit is the violation.
   Tripwire: "while I'm here" -> declare or skip.

### B. New surface
1. At T3 (or any new architecture): draft TWO distinct approaches with a one-paragraph
   trade-off each, and state in the plan why the winner wins.
2. Contracts first: write the types/interfaces/boundaries and name where they integrate.
3. Implement against those contracts.

## Step 3 — Cases, before the first edit
Reviewers find most real defects here: a case nobody thought of, a place forgotten, a sentence
wider than the code. T2+: write the list (T1: run through it), strike what cannot happen, treat
the rest as requirements:
- nothing, one, very many; zero, negative, exactly the limit; wrong type, long text, other
  alphabets, odd paths;
- it fails halfway, is repeated or interrupted; the other service is slow, down or answers anew;
- two people or two runs at once; data changed in between; old data and versions meet new code;
- a person without the right to it; somebody else's record;
- PLACES: every screen, email, document, export, API and command that shows or uses the thing,
  every path a person takes to the same goal, every other copy of the rule or defect: search,
  list the hits;
- WORDS: each sentence a person will read about the system -> the code that makes it true;
- "always", "every" in your premise -> WHICH members? The odd one is the acceptance case.
Before "done" each line is handled and proven, or named as open. The reviewer gets this list.
Vague request: name your defaults in SAY BACK or once the code calls for one ("Assuming: ...");
ask only what changes the result, in ONE block.

## Step 4 — Proof: live first, tests where they earn their place
Scope and reuse: verification.md. Display-only text, comments, ordinary docs: diff inspection.
1. LIVE. What a person sees or does is walked as they would, start to end, in the running product
   (browser, app, command) with realistic data and the riskiest case above; look at the result
   they get. Not possible -> "not verified in the real environment", said at the top of the report;
   so is anything that hangs on cloud settings, external sign-in, email or a third-party default.
2. A TEST where a failure would be dangerous (money, rights, data, keys), invisible to the eye, or
   the logic branches (calculation, parser, state), and for a fixed defect that could return. One
   discriminating test per behavior, in an existing file first; none for wording, layout or wiring
   the live walk shows. No runner (probes.md#test-runner-discovery) -> execute the path.
3. A test counts once seen failing on its ASSERTION without the change: red first (same test, base,
   environment), else `conductor/evidence/falsify.py` (debugging.md step 6) or an isolated copy;
   paste both outputs.
Tests that deceive: zero tests ran; a race that cannot happen; a threshold not tested AT its
boundary; a pinned date beside a real clock (database defaults too); a "never leaks" test whose
input could not leak; a grep for one spelling (prefer the compiler, linter or types). Read counts
and output, not only exit codes; fixtures must not touch real state.
"No warnings/errors/leftovers": scan the FULL output, show the count. Broken searches are silent:
the same command must first find a known case.
CI on the target platform exists -> use it before asking a person to test by hand.
The project's full run takes minutes -> offer once, in the report, to make its independent parts
run at the same time.

## Cleanup sweep — any delete, rename, or move (file, symbol, config key, DB object)
Search the old name across code, configs, docs and deployed/generated copies. Complete
only at zero unexplained hits; report the count, updating or explaining each remaining
hit (including historical records). Name and resolve orphaned wiring: hooks/routes/DI/cron,
caches/build outputs, DB objects and queries/migrations, env vars, docs. Report the sweep.

## Library/API claims
A claim about how a library, framework, or API behaves requires verification against CURRENT
docs (the context7 tool when available, else the installed package's source/types) — memory is
not evidence. Unverifiable right now -> say "from memory, unverified" in place.

## Writing standard
Write plans/specs for a zero-context reader. Inspect the diff for stubs, vague directives
and deferred work; each is a defect. Map every requested requirement to its delivered location;
an unmapped requirement is undelivered.

## Degradation
A required context file is unreadable or absent -> NEEDS_CONTEXT naming the exact path.
Do not reconstruct its contents from memory.
