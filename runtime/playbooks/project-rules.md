# Project Rules Playbook — a project's rules short, true and at peace with Conductor

Load trigger: the owner said yes to repairing this project's rules or decisions, or asked for it.
Not asked yet -> OFFER it once, after the task at hand, in plain words: one real example of what is
wrong, what it costs them, what will be different, that nothing is lost. A no is recorded as a
decision of this project and closes the subject.

## Absolute
No edit before the owner's yes. Nothing disappears: a line that leaves the rules is moved or
archived, and the owner sees the list BEFORE it happens. A fact is checked against the code.

## Sequence
1. COPY the rule files and the decisions to a folder outside the repository. Count the characters
   every conversation loads: CLAUDE.md, .claude/CLAUDE.md, CLAUDE.local.md (AGENTS.md where there
   is no CLAUDE.md), their @imports, .claude/rules/*.md without `paths:`. Aim: under 200 lines.
2. SORT every line, none skipped:

| The line is | It goes |
|---|---|
| a fact or command most tasks need | stays: one line, true today |
| a fact about one part | `.claude/rules/<part>.md` opening with `paths:`; it loads when work touches that part |
| danger: live systems, data, money, secrets, people | stays, together, near the top; never softened |
| a check the project requires | stays as WHICH and WHEN, once ("before a release: `make test`") |
| how often to repeat checks, who re-checks, the report's form, "this file outranks all others" | leaves: Conductor decides it (core, WHO DECIDES WHAT) |
| history, reports, finished plans | the project's docs archive, with its date |
| against another line, or against the code | facts: the code settles; wishes: the owner does |
| about a thing that is gone | leaves, with the search that showed it gone |

3. DECISIONS (.conductor/decisions.md): open with `[always]` what every task must obey, with the
   folder, as in `[apps/shop]`, what holds for one part; no mark = general, the newest are shown.
   A line a later one replaced, an order about a finished task, a report ->
   `decisions-archive.md` beside it. Never reword what a decision says; two that clash -> ask.
4. SHOW the owner before writing: size before and after, what leaves (grouped, with examples), your
   questions in ONE block with the recommended answer first. Wait for the yes.
5. WRITE. Another tool reads the same rules (AGENTS.md, a generated copy) -> one source, the other
   imports it or is rebuilt by the project's own script; a second hand-kept copy drifts.
6. PROVE:
   - count: lines before = stayed + moved + archived + removed, no unexplained remainder;
   - ONE fresh helper gets the old copy and the new files, without your conclusions, and lists each
     binding requirement the new rules lost, softened or widened: restore it, or point to the
     owner's yes;
   - ask a NEW conversation in the project for a fact that stayed, a fact that moved (after it
     opens a file of that part) and one danger rule.
7. REPORT: size before and after, where things live now, how to bring a line back.
