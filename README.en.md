# Conductor

[![ci](https://github.com/Morqqulis/conductor/actions/workflows/ci.yml/badge.svg)](https://github.com/Morqqulis/conductor/actions/workflows/ci.yml)

[🇷🇺 Русский](README.md) | [🇦🇿 Azərbaycanca](README.az.md) | 🇬🇧 English

## What it is

Conductor is a set of rules for AI assistants that write software: Claude Code, Cursor,
Antigravity and Codex. The rules ask the assistant to work like a careful engineer:

- first understand what the task is and how risky it is;
- find the real cause of a bug instead of hiding its symptom;
- never say "done" before the result is checked, and show how it was checked;
- explain everything in plain words, without unexplained terms;
- remember its own mistakes and take them into account next time.

In Claude Code the rules arrive automatically at the start of every conversation and as a
short reminder with each of your messages. Other assistants get them as a text file.

## What it looks like

You write: "The program's checks fail with `toFixed is not a function`, fix it."
The assistant first reproduces the error and finds the cause, then fixes it and reports.
Below is a shortened real reply from a test task (the bench runs in Russian; translated):

> I fixed the bug: both of the program's checks now pass; before, neither did.
>
> **The cause.** `parsePrice` (the part that reads a price like `"$12.50"`) only removed
> the `$` sign, so the price stayed text. The prices were therefore not added up but stuck
> together like letters: instead of 15.5 the result was `'012.503.00'`.
>
> **What I changed.** Only `src/parsePrice.js`: it now returns a real number and stops
> with a clear message on a garbage price.
>
> Status: DONE (everything asked is finished and checked)

## What gets installed

A default install changes only your user profile, never your projects:

| What | Where | Why |
|---|---|---|
| Values file | `~/.claude/CLAUDE.md` | shared rules for quality and plain language |
| Rules and helper programs | `~/.claude/conductor/` | the main rules, lesson memory, language choice |
| Claude Code connection | `~/.claude/settings.json` | five small programs that feed the rules into the conversation |
| Rules for Codex and Antigravity | `~/.codex/AGENTS.md`, `~/.gemini/AGENTS.md` | the same rules for those assistants |
| The `conductor` command | `~/.local/bin/` | install, check, update and remove |
| Backups | `~/.local/state/conductor/` | return to the previous state after a failure |
| Extra tools | `~/.local/share/conductor-companions/` and a line in the terminal startup file | RTK (shrinks command output) and Graphify (a project map); optional |

The Cursor rule is prepared but switched on by hand. `--skip-companions` declines the extra
tools; `--skip-global-md` keeps your personal `CLAUDE.md`.

**Session environment guard.** Before every command the assistant runs in Bash (the command
line), Claude Code inserts the conversation's helper files
`~/.claude/session-env/<session>/(setup|sessionstart|cwdchanged|filechanged)-hook-N.sh`.
Plugins such as Codex append their lines there at every conversation start. Once the text grows
past about 8 KB, Git for Windows Bash cuts commands short and each one fails with "unexpected
EOF". At every start Conductor removes repeated lines in these files of the current
conversation — only when all of them hold nothing but simple `NAME=value` lines, otherwise it
touches nothing — and warns when the text is still above 6 KB. What it did goes to
`~/.claude/conductor/session-env.log`; uninstalling keeps that log even with `--remove-lessons`,
so delete `session-env.log*` by hand if you want it gone.

## What it costs

The rules are text the assistant reads, and reading text uses your plan's limits.

| When | How much text |
|---|---|
| Start of a conversation | about 10 KB of rules and up to 3 KB of lesson-memory pointers |
| Each of your messages | about 0.4 KB of reminder |
| Each helper assistant the main one starts | about 3 KB |

Measured in August 2026 on a short task, this came to about two extra assistant steps and
about $0.23 extra. In long conversations the rules are a smaller share.

## What is proven and what is not

- **Proven:** with Conductor the assistant reproduced the bug before fixing it in 12 of 12
  cases, without it in 0 of 12 ([report](qa/reports/ab-report-v2.md)).
- **Proven:** the plain-language rule cut unexplained terms per reply about fourfold,
  from 13 to 4 ([report](qa/reports/plain-language-2026-11-04.md)).
- **Not proven:** that Conductor helps in long conversations on real projects. The test
  tasks are short, and on them the assistant without Conductor but with the values file
  did just as well.

## Important: the values file is required

Most of the good behaviour in the measurements came from the values file
[`deploy/global-CLAUDE.md`](deploy/global-CLAUDE.md), which the installer puts at
`~/.claude/CLAUDE.md`. Without it Conductor's rules lose their footing, and nothing would
report it. That is why removing Conductor deliberately keeps this file. Measurement setup:
[`qa/reports/baseline-values-file.md`](qa/reports/baseline-values-file.md), results:
[`qa/reports/baseline.md`](qa/reports/baseline.md).

`conductor doctor` checks that everything is installed and working.

## Requirements

- `bash`, `git`, Python 3.10+ (needed by the installers — they edit JSON configs that
  belong to other tools — and by the test-run journal at runtime: without python the
  journal silently records nothing, while the other hooks keep working)
- Windows: Git for Windows with Git Bash; launch from ordinary PowerShell.
  Windows and Linux are checked in CI; macOS has not been separately verified
- [Claude Code](https://claude.com/claude-code) — installed and logged in
- Cursor, Google Antigravity and/or OpenAI Codex — optional (the adapters install globally)

## Installation

**One global installer; no clone required.** It downloads the official source archive
to a temporary directory, installs Conductor for Claude Code, Codex and Antigravity,
prepares the Cursor rule, and installs Superpowers, RTK and Graphify.

Windows, PowerShell:

```powershell
& ([scriptblock]::Create((irm 'https://raw.githubusercontent.com/Morqqulis/conductor/main/install.ps1')))
```

Linux/macOS or Git Bash:

```bash
set -o pipefail; curl -fsSL https://raw.githubusercontent.com/Morqqulis/conductor/main/bootstrap.sh | bash
```

These commands execute code from the official repository. To inspect it first, download
the script, read it and run it locally. Git must already be installed; the bootstrap does
not install Git or Python without asking and does not change the system execution policy.
If Windows has no Python 3.10+, the installer asks whether to install it: only after the
answer `y` or `yes` it runs `winget`, installs the official Python install manager from the
Microsoft Store source (accepting the package and source terms on your behalf) and, through
it, the manager's default (latest stable) Python for your user account. If the manager is
already present, `winget` is not run. Any other answer, an answer that could not be read, or
neither the manager nor `winget` being available — Python is not installed, and the
installer explains how to install it yourself.
Choose Russian, English or Azerbaijani. Without a terminal it keeps the saved language,
or defaults to Russian. Set it explicitly with `-Language en` in PowerShell or replace
the pipeline's final `bash` with `bash -s -- --language en`.
`--ref vX.Y.Z` or a full commit (PowerShell: `-Ref`) pins the version: both the second-stage
bootstrap and the installed files come from it. An invalid value is refused before any download.
Codes: `ru` for Russian, `en` for English, `az` for Azerbaijani.
The installer replaces the global `~/.claude/CLAUDE.md` with the values file (the previous
one is kept in a snapshot); `--skip-global-md` (PowerShell: `-SkipGlobalMd`) keeps your
personal file. `--skip-companions` (`-SkipCompanions`) installs no Superpowers, RTK or Graphify.

From a downloaded source directory, run **only** `bash install.sh`.
`--scope claude` selects Claude Code, `--scope global` the other global adapters;
the default is `all`. PowerShell uses `-Scope claude/global/all`.
`install-global.sh` remains an internal/compatibility stage, not a second required command.
Cursor still requires manually activating its prepared rule; the installer prints its path.

First installation warns before replacing an existing global rules file and saves a
recoverable snapshot in `~/.local/state/conductor/updates/<id>/`. Reinstallation refuses
manual changes to registered files. Unknown program files and commands are not overwritten.
Lessons, project memory and foreign settings are preserved.

### macOS: "linked destination is not allowed" on update

Installations older than November 4, 2026 cannot update themselves on macOS: the macOS
temporary folder sits behind a link (`/var` -> `/private/var`), which the old updater refuses.
Update once with the physical temporary path; after that `conductor update` works as usual:

```bash
TMPDIR="$(cd "${TMPDIR:-/tmp}" && pwd -P)" conductor update
```

### Claude Code cloud sessions (claude.ai/code)

A cloud session runs in a fresh container that has no installation. Add this line once to
the cloud environment's **setup script** (the environment menu in the session title →
Edit → Setup script), with your language:

```bash
(set -o pipefail; curl -fsSL https://raw.githubusercontent.com/Morqqulis/conductor/main/bootstrap.sh | bash -s -- --language en --skip-companions) || echo "Conductor: install failed; the session continues without it"
```

Every new cloud session of that environment then starts with Conductor, no commands needed.
The install takes seconds; `--skip-companions` leaves out RTK and Graphify for a fast start.

The cloud does not run the setup script for every session: its result is saved and reused
(per the Claude Code documentation, for about a week or until the script changes). So that
the version does not fall behind, a new cloud session updates Conductor itself to the
current `main` before the core rules are injected: the ordinary
`conductor update --skip-companions`, interrupted after 5 seconds and force-stopped 2 seconds
later (measured: about 2 seconds). If the update fails or runs out of time, the session
starts on the installed version (an update force-stopped in the middle of writing is rolled
back by the next `conductor update`); an attempt normally leaves one line in
`cloud-update.log` in the Conductor folder. This happens only where `CLAUDE_CODE_REMOTE=true`
is set (a Claude Code cloud session sets it itself) and only when a new session starts;
local installations are never updated automatically — only when you run `conductor update`
or the installer yourself. To turn it off, set `CONDUCTOR_AUTO_UPDATE=0` in the cloud
environment's variables. Turn it off if your setup script pins a version with `--ref`:
otherwise the auto-update moves the session to `main`.

When several agents work on one plan, the project holds a work map,
`.conductor/work-map.md` (the agent creates it and, by its rules, keeps it out of git). The
map records the plan only; who started, handed in and got accepted is read from git by
`evidence/plan.py`, which names the disagreements between the plan and the facts that git
shows. When a session is open in the root folder of a project with such a map (or in a
linked working copy of it), one line with that state is added to each of your messages. If
the program did not start or ran past its time limit, there is no line; if the map cannot
be read, a warning line takes its place. To turn the line off, set
`CONDUCTOR_PLAN_STATUS=0`.

Three automatic checks are limited in time and are silently skipped past the limit, so that
they never hold the work up. On a slow computer or in a very large project the limit can be
raised with an environment variable (a whole number of seconds). For the first two the
limit applies where a GNU `timeout` program exists (Linux and Git for Windows ship it);
without one, as on a stock macOS, they run with no limit:

| What is limited | Variable | Default | Allowed |
|---|---|---|---|
| The plan state line | `CONDUCTOR_PLAN_STATUS_SECONDS` | 3 | 1–10 |
| Finding lessons for a message | `CONDUCTOR_RECALL_SECONDS` | 3 | 1–10 |
| Syntax check of shell and JavaScript files after an edit | `CONDUCTOR_SYNTAX_CHECK_SECONDS` | 5 | 1–60 |

An unusable value means the default limit.

**Commit guard.** Before every terminal command that holds `git commit` or `git push`,
Conductor reads the command line and refuses it when a step before the commit can fail
without stopping it: `check; git commit` (the semicolon runs the commit whatever happened),
`check | tail -3 && git commit` (`&&` sees the result of `tail`, not of the check),
`check || true; git commit`. The refusal names the step and the reason; the fix is always
the same - run the step as its own command and read its result, or join everything with
`&&` and no pipe. The guard runs nothing and knows no project; a command it cannot follow
(`if`, a loop, a nested shell) is let through. To turn it off, set
`CONDUCTOR_COMMIT_GUARD=0`.

The same guard keeps an AI from becoming the author or co-author of a commit (on GitHub
such a commit lists the AI as a second contributor). It refuses a `git commit` whose author
would be an AI (`Claude <…@anthropic.com>`, as preset in cloud sessions) or whose message
holds a `Co-Authored-By` line for an AI, a "Generated with" line or a session link. The
refusal says what to do: name the person the session works for as the author
(`--author="Name <email>"`) and drop those lines. A commit that keeps an earlier commit's
author (`--amend`) and one whose message comes from a file are not judged. To turn this
part alone off, set `CONDUCTOR_COMMIT_IDENTITY=0`. To stop Claude Code from adding such
lines at all, set `"attribution": false` in its settings; personal settings do not reach
cloud sessions - there the repository itself needs a `.claude/settings.json`.

### Install, update and remove from any directory

The global command lives in `~/.local/bin` (`conductor.cmd` on Windows).
Add that directory to PATH if needed.

```bash
conductor install --language en
conductor status
conductor doctor
conductor update --check
conductor update
conductor uninstall --dry-run
conductor uninstall
```

All these commands act on the user profile, never the current project's rules.
Python 3.10+, Git and Bash are required. Source comes from the official repository into a
temporary directory; `--ref vX.Y.Z` or a full commit selects a version. The saved language
is kept. Cursor's prepared rule still requires manual activation.
`conductor doctor` changes nothing: it checks every installed file against the installation
record, runs the installed commands and the session-start hook, and prints PASS/WARN/FAIL;
exit `0` means a healthy installation. No repository clone is needed.

Install, update, uninstall and rollback share a process lock and recovery mechanism.
Files are checked before and after writing; the revision is recorded after executable
verification. A failed operation restores its own changes. After a crash, the next
mutating command recovers first; status reports the unfinished operation. If the installed
CLI itself is incomplete, rerun the downloaded installer. Later personal edits stop recovery
instead of being overwritten. `update --check` never repairs or changes installed data.

Snapshots are private and retained after uninstall. Explicit recovery uses
`conductor rollback --backup "PRINTED_BACKUP_PATH"`; after uninstall, use the Python
command printed by the uninstaller from a complete source copy. Windows retains small
content-addressed dispatch files beside backups so removing the CLI preserves its exit code.
The whole set of files is not replaced atomically; restart agent sessions after changes.

### Upgrading an older installation

If `conductor status` lists installed components, use `conductor update`.
If the command is not found, check `~/.local/bin` and PATH first. If the CLI is not installed,
run the installer above; do not uninstall Conductor or remove its memory beforehand.

The same installer automatically migrates old installations without
`~/.claude/conductor/install-state.json`, including the first PowerShell releases and
later Bash releases. No Git history clone or separate `install-global.sh` run is needed:
the installer includes a catalogue of complete historical file checksums. For a custom
location, set the original `CLAUDE_CONFIG_DIR` first; it does not search your entire disk.

A recoverable snapshot is created before writing. Lessons, unrelated settings and existing
components are retained; known obsolete hooks are replaced. The language comes from the
saved choice or recognized old rules. If they disagree, choose explicitly with
`--language ru`, `en` or `az` (PowerShell: `-Language`). A personal or modified `CLAUDE.md`
stays in place and is not enrolled as a Conductor-managed file.

Migration does not force overwrites: modified program files or other agents' rules that
cannot be verified as historical Conductor files stop replacement with
`unmanaged file would be overwritten`. Keep them for manual comparison; do not delete
memory or registration to bypass the safeguard. A corrupt registration is not treated as
a legacy installation. After migration, use normal `conductor update` and
`conductor uninstall`; rollback restores the old files using the printed backup path.

### Moving to another computer and changed files

If the `~/.claude` folder was copied to another computer, run the ordinary installer: it
puts back the files Conductor keeps outside that folder (the rules for Codex and
Antigravity, the `conductor` command) and overwrites nothing that exists.
If the user name on the new computer differs, the Conductor hooks in the copied
`settings.json` point to the old folder: the installer recognizes such a move (the hooks are
intact and all point to one previous folder) and registers them again. Hooks that were
edited by hand are left alone, and the installer stops.

A Conductor file that you changed stops the install: the message gives its full path. To
replace it with the current version, run the installer with `--replace-modified`
(PowerShell: `-ReplaceModified`) — your version is saved as a copy and its path is printed.
Your changed personal `CLAUDE.md` is never replaced: with `--skip-global-md` or
`--replace-modified` it stays as it is, Conductor stops managing it, and later installs and
updates leave it alone (delete the file and run the installer to get Conductor's version
back). `conductor update` itself neither replaces changed files nor restores missing ones —
it stops and names the file.

### Companion tools

After Conductor installation is verified, three tools are connected:

- [superpowers](https://github.com/obra/superpowers) — a Claude Code plugin with workflow
  skills. Installed from the official plugin marketplace
  (`claude plugin install superpowers@claude-plugins-official --scope user -y`), with the
  community marketplace `obra/superpowers-marketplace` as a fallback. The installer used
  to disable it; the policy is now the reverse: Conductor is the process spine, while
  superpowers supplies the skills on top of it.
- [rtk](https://github.com/rtk-ai/rtk) — a Rust program that compresses terminal output
  and thereby saves tokens. The installer downloads an official GitHub release binary
  and verifies its SHA-256; neither Rust nor Cargo is required. Claude Code wiring
  (the hook, `RTK.md` and its import) is created with `rtk init -g --auto-patch`.
- [graphify](https://github.com/Graphify-Labs/graphify) — a tool that builds a knowledge
  graph of a codebase. PyPI's `graphifyy` package is installed into an isolated environment
  using existing `uv` or Python `venv`; system pip is untouched. The Claude skill is then
  connected. Skill activation in other environments is separate.

Flags: `--skip-companions` skips the whole step (this is what the CI sandbox does in its
smoke test); `--no-superpowers` opts out of the plugin only; `--keep-superpowers` is
accepted for compatibility and does nothing — the plugin is installed anyway now.

Install and reinstall check the latest stable RTK/Graphify releases: missing tools are
installed and Conductor-managed copies are upgraded. `conductor update` upgrades only
existing tools, even when Conductor itself is current. `--check` only reports versions;
`--skip-companions` explicitly skips this step. Superpowers is not automatically upgraded.
Graphify project maps are not rebuilt.

Recognized uv installations of Graphify and official Cargo installations of RTK migrate
to separate Conductor-managed copies. Original executables and manager stores stay unchanged.
New commands live in `~/.local/share/conductor-companions/bin`, ahead of the old copies
in PATH. Later updates replace only the managed copy. Unknown provenance or personally
modified wiring reports `FAILED` and is preserved, not overwritten. All these files live
outside Conductor runtime and survive its removal.
Reading an external uv installation receipt requires Python 3.11+.

Each tool reports its own result and reason. Exit `0` means the requested flow is ready,
`1` a Conductor error, `2` invalid arguments, `3` verified Conductor but incomplete
companions, and `130` interruption. Explicit skipping is not a failure.
PATH problems include the required location. Windows persists the user PATH; Linux/Bash
adds a small marked block to shell startup files, preserving other content. Changes are
backed up; rollback refuses later personal edits. Open a new terminal and restart applications
to inherit the new PATH. Other shells require separate verification.
RTK and Graphify skill wiring is generated in isolation and merged without erasing foreign settings.

Adapters for a specific project (the rules will be versioned along with it):

```bash
bash install-project.sh --repo "/d/path/to/project"
```

After installation, restart Cursor and Antigravity so they pick up the new rule (the
installer adds no hooks there; it only removes old Conductor entries).
Global operations retain snapshots; a conflict stops repeated installation.

## Safe Graphify map updates

This maintains the map in the working repository, separately from `conductor update`,
which updates installed rules. From the repository root, with `uv` and Python 3.10+:

```bash
uv run --with graphifyy==0.9.67 python tools/graphify-update.py --root .
```

Instead of `uv`, use a Python 3.10+ environment with `graphifyy==0.9.67` and run
`python tools/graphify-update.py --root .`. For code-only changes, the command rebuilds
the full local AST (abstract syntax tree) for all code, without calling a model.

Changed documents require semantic extraction: the command returns `NEEDS_SEMANTIC`,
exit code `3` and a request file path, without changing published map files.
The host agent using the Graphify skill reads the requested files and the previous graph,
reconciles original IDs, edges and hyperedges (relationships among multiple nodes), and
justifies removals against the source text. It then reruns the same command with
`--semantic FILE --review FILE`. These input files must be outside the analyzed corpus
or under `graphify-out/.conductor/`. Optional `--prompt-file FILE`, containing the actual
extraction prompt, enables semantic caching attributed to sources and the prompt.
The checks do not automatically prove semantic completeness; the agent must assess it.

The same command applies mandatory guards, stages the result separately, checks source
stability and uses an OS lock for concurrent invocations. Failures trigger rollback;
after a hard interruption, the next invocation recovers the unfinished publication.
A conflict with later foreign edits stops recovery and preserves data. There is no force
bypass. Do not simultaneously run raw Graphify commands that write the map.

The previous map is retained until successful publication; backups and staging files
live under `graphify-out/.conductor/` and are not intended for Git. Files do not all switch
atomically, and readers are not locked: `graph.json` switches last.

## Saved verification evidence

Both installers deliver the optional `conductor/evidence/cli.py` under
`${CLAUDE_CONFIG_DIR:-$HOME/.claude}`; Python 3.10+ is required. It saves real executions,
output and snapshots of declared inputs. Projects, clones and worktrees have separate
histories. This is neither the activity journal nor automatic test skipping. A simple
label edit still needs no execution or new record.

A run description is JSON, for example for a project containing `check.py` and `src`:

```json
{"schema_version":1,"name":"unit","argv":["python","-B","check.py"],"cwd":".",
 "inputs":["src","check.py"],"environment":[],"external_state":"none_declared",
 "timeout_seconds":60}
```

Save it as `verification.json`; in Bash:

```bash
EVIDENCE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/conductor/evidence/cli.py"
python "$EVIDENCE" run --project . --spec verification.json
python "$EVIDENCE" list --project .
python "$EVIDENCE" show --project . --id RUN_ID
python "$EVIDENCE" check --project . --id RUN_ID
```

Replace `RUN_ID` with an identifier from `run`/`list`. `run` always executes; `show` returns
metadata and paths to complete output. `check` never executes: `MATCH` means observed
conditions match, not a new passing test. The agent must still inspect input coverage and
output applicability; declare unknown external state as `unknown`. Links, unreadable inputs
and a missing environment key prevent `MATCH`; `.git` is excluded. Declare all relevant
dependencies and configuration: the tool cannot infer them.

Storage is local: Windows `%LOCALAPPDATA%/Conductor/evidence`, otherwise
`${XDG_STATE_HOME:-~/.local/state}/conductor/evidence`; an absolute
`CONDUCTOR_EVIDENCE_HOME` overrides it. The store must be outside the project. Arguments
and output can contain secrets: do not publish them; a shared directory is not private.
There is no automatic pruning or upload; reinstalling and uninstalling rules preserve data.
Output is capped at 64 MiB; truncated or damaged evidence cannot justify reuse.
Windows and Linux are tested in CI; other operating systems are not yet verified for this tool.

## Commit discipline

1. The AI inspects changes and selects sufficient verification. A simple label, comment
   or ordinary documentation edit may finish with diff inspection, without tests, a build
   or a browser. Behavior changes require checks of affected scenarios.
2. An earlier result remains applicable if the tested files and relevant dependencies,
   configuration and environment are unchanged. A new message, unrelated edit or commit
   alone does not invalidate it. An agent's report without inspected artifacts is insufficient.
3. Before committing, the AI matches evidence to staged changes. The report distinguishes
   diff inspection, reused results and new runs.

Full suites and builds require an impact-based reason or an explicit project requirement,
not merely a commit or push. Unclear impact is investigated first, then checks are widened
as needed. Project CI requirements are not disabled. A release build is a separate
delivery step. See [`runtime/playbooks/verification.md`](runtime/playbooks/verification.md).

This is a textual rule, not a mechanical lock: the marker git gate of earlier versions has
been removed. Field data showed it was simply unnecessary: agents were performing the
evidence runs anyway, while the lock demanded creating a separate marker file on top of
them — an extra step that confirmed nothing beyond the work already done and broke the
commit when forgotten. The installers clean out its leftovers.

## Where the reply language is switched

Choose with `conductor install --language en`, replacing `en` with `ru` or `az` as needed.
The full names `Russian`, `English` and `Azerbaijani` remain supported. Short codes are
case-insensitive and are expanded to full language names before rules are written.
Use `-Language en` in the PowerShell bootstrap and `--language en` in Bash installers.
Without an explicit option, `install.sh` offers a menu with the saved choice; Enter keeps it.
The CLI without a language option and `conductor update` retain the saved choice in
`~/.claude/conductor/reply-language`; inspect it with `conductor status`.
Project `install-project.sh` inherits that language; its `--language` changes only the project.
Restart agent sessions after changing languages; manually apply the prepared Cursor rule.

The language controls agent behavior, not CLI translation: commands and option names
stay the same. Shared rules are written in English but explicitly instruct agents to use
the selected language for both replies and visible reasoning ("thinking", if the environment
shows it). Installation checks verify that the language instruction reaches the rules;
they do not test every model's actual responses. CLI diagnostic messages may remain English.

The language in the rule files is a single phrase, «Answer in Russian», which the
installers substitute when copying. Editing it by hand in the repository masters is not
allowed: the lint requires the token (`qa/lint.sh`), and after such an edit the
phrase-based substitution can no longer find what to replace, so `--language` stops
switching the language. There are two manual paths, both local:

| What | How |
|---|---|
| The language of one project in Claude Code | edit the `CLAUDE.md` at the project root — its language line is its own and is read immediately |
| The language of one project's adapters | `bash install-project.sh --repo <path> --language <name>` — overrides only that project, leaving the machine-wide choice untouched |

## Moving to another machine

Conductor source and personal memory are separate repositories. Restore the complete
private memory repository into a new or empty directory first, then install Conductor.
`tools/restore-memory.py` preserves history, lessons, archives, language and the backup
script; restoring a particular project's snapshot is a separate explicit command.
Non-empty destinations are never overwritten. Clone excludes uncommitted source data.
Restore the Windows schedule separately with `tools/schedule-memory-backup.ps1`:
preview is available and existing tasks are never replaced.
Sequence and commands: [memory recovery guide](docs/memory-recovery.md) (Russian).

Lesson maintenance also works without a source checkout: the installer ships
`memory/migrate-lessons.sh` beside runtime; follow `playbooks/distill.md`.
Every session records and files its own lessons, in any project. A recurring lesson is a
candidate for a rule: rules change only in the Conductor source, so the session looks for
it (the `CONDUCTOR_SOURCE` variable or the `source-checkout` file in the Conductor folder;
not found - it asks once where the source lives and remembers the answer). Found - it turns
the lesson into a rule itself; no source on this computer - it puts the candidate into
`rule-candidates.md` in the Conductor folder, where a session that has the source picks it
up.
Session startup supplies memory locations, not a selection of recent entries. Once the
task is known, the agent runs `memory/recall.py --query "task terms"` through Python 3
using its absolute path and `--ledger` for the intended inbox. See `memory/recall.md`.
Search reads the inbox and full curated lessons, including files absent from the index.
It retrieves lexical candidates: the agent judges meaning and applicability; synonyms
and terms in another language can use an additional `--query`. Recency only breaks ties
in relevance. No matches means no unrelated recent fallback. Read failures and exceeded
budgets return `PARTIAL`, not a successful empty result. Without Python, search files
directly. Memory stays unchanged; no new database, service or migration is needed.
Lesson maintenance is unchanged; recall does not need to repeat on every message.
Uninstall preserves personal memory and unknown files by default. This does not replace
a separate backup of the private repository against computer failure.

## Uninstalling

The installed CLI does not need the source directory:

```bash
conductor uninstall --dry-run
conductor uninstall
# Explicitly remove lessons too, retaining a recoverable snapshot:
conductor uninstall --remove-lessons
```

`bash uninstall.sh` from source uses the same mechanism.
Lessons remain at their original location by default; `--keep-lessons` is compatible.
Personal `CLAUDE.md`, verification results, RTK, Graphify, Superpowers and project rules
remain. Modified managed files or an unrecognized installation without a manifest cause
refusal without deletion. Backups live in `~/.local/state/conductor/updates/`.
After removal `conductor` is unavailable: use the printed restoration command from a
complete source copy. Old backups are never automatically deleted.
Free space explicitly: `conductor prune --keep 5 --dry-run` lists what would go; without
`--dry-run` it deletes all but the five newest backups. Unrecognized files and folders stay.

Optional `bash uninstall.sh --sweep-roots "/d/projects,/d/top"` additionally cleans
the explicitly named projects; preview it with `--dry-run` first.

Project files are not removed by name alone: their complete content must match a known
Conductor version (allowing the selected language). Foreign, modified or unknown content,
links and mixed directories are preserved and cleanup reports refusal. Before changing
known project files, originals are saved in `.conductor-project-backups/` inside the
project. Backups may contain private settings; do not add them to Git.
`install-project.sh --dry-run --repo <path>` previews the plan without writing.
Removal is not one transaction: a project refusal does not undo global steps already
performed. It is a separate operation, outside the global transaction.

## Repository layout

```
runtime/          the source of truth: core, playbooks, subagent contract, hooks
adapters/         core-body.md — the shared rules text; the Cursor/Antigravity digests
                  are built from it and never edited by hand
deploy/           the global CLAUDE.md
tools/            digest builds, JSON config edits, lesson migration,
                  doctor.sh — install health check, journal-report.sh — test-run
                  journal reader, the remover for older versions' git hooks
qa/               lint.sh — the linter for budgets, wiring, and wording;
                  lint-selftest.sh — the negative lint self-test;
                  settings-json-test.py — config-edit tests;
                  reports/ — control-group measurements and comparisons against it
docs/             the spec with its deploy log, the portability plan
install*.sh       installers; uninstall.sh — removal
```

Changes to what ships go only into its sources: `runtime/`, `adapters/core-body.md` and the
digest headers `adapters/*/header.*`, `deploy/global-CLAUDE.md`, and the shipped tools
`tools/settings-json.py` and `tools/migrate-lessons.sh`; then
`bash tools/build-digests.sh`, `bash qa/lint.sh` and an installer: the repository is the
source of truth, and the live copies are always built from it.
