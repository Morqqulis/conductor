# Conductor

[![ci](https://github.com/Morqqulis/conductor/actions/workflows/ci.yml/badge.svg)](https://github.com/Morqqulis/conductor/actions/workflows/ci.yml)

[🇷🇺 Русский](README.md) | [🇦🇿 Azərbaycanca](README.az.md) | 🇬🇧 English

## What it is

Conductor is a set of rules for AI assistants that write software: Claude Code, Cursor,
Antigravity and Codex. The rules ask the assistant to work like a careful engineer:

- first understand what you are asking for, and tell you so in a sentence or two before starting;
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
| Claude Code connection | `~/.claude/settings.json` | six small programs: they feed the rules into the conversation, keep a copy of a file before it is edited, and check a command before a commit |
| Independent reviewer | `~/.claude/agents/conductor-reviewer.md` | a helper type of its own in Claude Code: it reads finished work and tries to break it |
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
| Start of a conversation | about 10 KB of rules and up to 9 KB of your recorded decisions and lesson-memory pointers |
| Each of your messages | about 0.8 KB of reminder |
| Each automatic notice (a command finished, a helper reported) | about 0.3 KB |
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

## When a project has rules of its own

A project often has its own `CLAUDE.md`. So that it and Conductor do not argue, there is one
order for every project, and the assistant knows it from the start of the conversation:

- **above everything**: your words in the conversation, then your recorded decisions;
- **the project decides what is right in it**: facts, commands, design, the checks it requires,
  and anything stricter about danger (live systems, data, money, secrets, people);
- **Conductor decides how work is proven and reported**: how often to check, when to call an
  independent reviewer, in what language and how to write to you.

A check the project requires is neither skipped nor repeated: it runs once per finished piece
of work. When two rules clash, the assistant says so in one line and goes on working.

Sometimes a project's rules outgrow their use: every conversation reads more than 40,000
characters of them, or more than 20 decisions do not fit into its start. Conductor then asks
the conversation inside that project to offer you a clean-up, once, after your task. Nothing
changes without your yes, and a no is recorded as your decision. The request comes at most
once a week per project.

### Your decisions

What you decide for the future the assistant records, one line each: for all projects in
`~/.claude/conductor/decisions.md`, for one project in `.conductor/decisions.md` inside it. In
Claude Code they arrive at the start of every conversation: first those for all projects, then
the project's lines marked `[always]` ("any work here needs this"), then the newest, as many as
fit; how many did not fit is said there too. A decision about one part of a project opens with
its folder, as in `[apps/shop]` (the path from the folder that holds `.conductor`), and arrives
with the first edit in that folder. A file the assistant changes with a terminal command does not
bring it: then the assistant reads the decisions file itself first. A decision that a new one
replaced moves to `decisions-archive.md` beside it.

Who gets which decisions:

- **the project is kept in git** - a conversation opened in a subfolder gets the decisions of the
  whole project; one opened in a submodule gets those of the project around it as well;
- **a separate working copy** (git worktree) gets both its own decisions file and the one in the
  main folder: what was decided there later binds here too. Without a main folder (a `bare`
  repository) every copy has only its own decisions;
- **a part of the project has a decisions file of its own** (a subfolder, or a git repository inside
  the project) - it arrives with the first edit inside. What such an inner repository keeps holds
  for the work in it only: somebody else may have written it;
- **a second assistant** that was given a part of the work gets, with its first edit, `[always]`,
  the decisions of its part and any file that the main conversation has not seen;
- **another project** edited in passing - the assistant is told where its decisions are and reads
  them itself.

Conductor looks for no decisions above the project. A git repository that somebody else made above
the opened folder is not taken for the project; on Windows the program cannot see who made it.

## Requirements

- `bash`, `git`, Python 3.10+. The installers need it (they edit settings files that belong to
  other tools), and so do, at work, the copy of a file before an edit and everything listed below
  under "What Conductor does on its own". Without Python those silently do nothing; the rules
  arrive all the same, and of your decisions only the newest that fit, `[always]` or not.
  On Windows a Python that has only the `py` command will do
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
Codes: `ru` for Russian, `en` for English, `az` for Azerbaijani.
`--ref vX.Y.Z` or a full commit (PowerShell: `-Ref`) pins the version: both the second-stage
bootstrap and the installed files come from it. An invalid value is refused before any download.

To go back to an older version (v2.2.0 is the oldest), run `conductor update` first, then
`conductor update --ref vX.Y.Z`; a plain `conductor update` brings you forward again. Do not run an older
version's installer over a newer one: run `conductor uninstall` first, then that installer.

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

### What Conductor does on its own, and how to turn it off

| What | When | Variable |
|---|---|---|
| Shows your decisions that the start of the conversation did not | with the first edit in that part of the project, not from the terminal | `CONDUCTOR_PART_DECISIONS=0` |
| Asks to offer a clean-up of overgrown project rules | at a conversation start, at most once a week | `CONDUCTOR_RULES_NOTICE=0` |
| Refuses a commit that a failed check would not stop | before a command with `git commit` or `git push` | `CONDUCTOR_COMMIT_GUARD=0` |
| Refuses a commit whose author or co-author is an AI | same place | `CONDUCTOR_COMMIT_IDENTITY=0` |
| Reminds of the independent reviewer | with a large push to the main branch | `CONDUCTOR_REVIEW_REMINDER=0` |
| Updates Conductor in a cloud session | when a new session starts | `CONDUCTOR_AUTO_UPDATE=0` |

`CONDUCTOR_COMMIT_GUARD=0` also turns off the two rows below it. Environment variables go into
the `env` section of `~/.claude/settings.json` or into the system itself. Besides this, before
the first edit of a file in a conversation its previous content is kept (the `snapshots` folder
in `~/.claude/conductor/`, files up to 2 MB, for two weeks and at most the 40 latest
conversations): from it the assistant takes back its own changes only. An edit by a terminal command
makes no such copy, so the assistant is told to change that way only files git holds in full.

**Commit guard.** Before every terminal command that holds `git commit` or `git push`,
Conductor reads the command line and refuses it when a step before the commit can fail
without stopping it: `check; git commit` (the semicolon runs the commit whatever happened),
`check | tail -3 && git commit` (`&&` sees the result of `tail`, not of the check),
`check || true; git commit`. The refusal names the step and the reason; the fix is always
the same - run the step as its own command and read its result, or join everything with
`&&` and no pipe. The guard does not run these commands and knows no project; one it cannot follow
(`if`, a loop, a nested shell) is let through. It looks for a failed step in Bash commands only,
not in those of the PowerShell tool. To turn it off, set `CONDUCTOR_COMMIT_GUARD=0`.

The same guard keeps an AI from becoming the author or co-author of a commit (on GitHub such a
commit lists the AI as a second contributor), in Bash and in PowerShell alike. It refuses a
`git commit` whose author would be an AI (`Claude <…@anthropic.com>`, as preset in cloud sessions)
or whose message holds a `Co-Authored-By` line for an AI, a "Generated with" line or a session link,
also as one more `-m` or a `--trailer`. Every commit of the command is judged by its own options,
and git itself is asked, in the folder of that commit, whose name it would write. The refusal says
what to do: name the person the session works for as the author (`--author="Name <email>"`) and drop
those lines. A commit that keeps an earlier commit's author (`--amend`) and one whose message comes
from a file are not judged. Not seen are a commit inside a script or `bash -c`, a name read from a
file (in PowerShell, a name in a variable too) and the commit git itself makes for `git merge` or
`git revert`. To turn this part alone off, set `CONDUCTOR_COMMIT_IDENTITY=0` (a person who signs as
plain "Claude" needs that too). To stop Claude Code from adding such lines at all, set
`"attribution": false` in its settings; personal settings do not reach cloud sessions - there the
repository itself needs a `.claude/settings.json`.

**Run recipe.** To look at its change in the running program, the assistant used to work out every
time how to start it, where trial data comes from and how to sign in. Now, having walked that path
once, it writes the commands that worked into the project itself, into the file
`.claude/skills/run-<app>/SKILL.md` (a project with several programs gets one for each), with no
passwords or keys, and tells you so in one line. The next conversation finds the file on its own, and
so do the built-in Claude Code commands `/run` and `/verify`; when a step of it stops working, the
assistant mends it. A page that only has to be opened and a program of one command need no recipe.

It is not always written: twelve times in thirteen trials. In six of the twelve the assistant also put
a small program beside it, 20 to 80 lines, that walks the path by itself and takes the screenshot. A
recipe suits the system it was written on. The trials ran on Windows, and all twelve hold commands that
Linux and the cloud do not have: there such a step has to be mended, and the recipe itself asks for it.

Claude Code itself guards the `.claude` folder: in auto mode the recipe is written without a question;
where you give the permissions, it asks about this file even if it accepts other edits at once. Measured
on an invented site with sign-in by code, the same request: 53, 73 and 89 seconds without a recipe, 34,
32 and 37 with one. If you do not want such files in a project, tell the assistant: it takes the recipe
away with everything beside it and records your decision for later conversations.

**Independent reviewer.** Before a large or dangerous piece of work is called done, another
assistant looks at it: it did not see how the work was made, and it gets your request word for word.
A helper type of its own is installed for that, `conductor-reviewer`: it has the command line and
files but no browser and no connected services, so it has far less to read before it starts.
Measured on one change with eight hidden mistakes: four such reviewers and two general helpers found
all eight; such a reviewer cost 0.24 dollars, a general helper 0.48 (with many connected services; the
fewer there are, the smaller the difference). Each proven finding goes into its report at once, so
work on it can start while the review goes on. Dangerous and noticeable findings, and any mistake with
money, access or data, are all named; of the small ones at most the five most useful, with the number
of the rest; matters of taste (style, names) are left out. When the review needs a browser or a
service, a general helper does it by the same rules.

This helper type is one file, `~/.claude/agents/conductor-reviewer.md`; conversations started after
the installation see it. If you do not want it, delete the file: updates do not bring it back, and a
general helper reviews. Installing again does bring it back, and so do updates after you went back to a
version without this file. If you change the file, the next update stops and names its full path and
what to run, as with any file of Conductor. If the `agents` folder is a link to another place, Conductor
writes nothing there. An older version that does not know this file cannot install it: after an update
from one run `conductor update` once more; `conductor doctor` tells you when that is needed. In cloud
sessions the file appears when the cloud runs the setup script again.

**Advisor.** Claude Code's settings can switch on an advisor (`advisorModel`): a stronger model,
usually dearer than the main one, that re-reads the whole conversation at every call. Claude Code
asks the assistant to call it in every task longer than a few steps. Measured on a small request,
one such call took more than a minute and cost almost half the price of the conversation, while the
same places were fixed without it ([report](qa/reports/reviewer-2026-12-22.md), in Russian). So
Conductor asks to call it only for the choice of approach in large dangerous work and when the
assistant is stuck, but not beside the independent reviewer. Helpers that get a part of the work are
told not to call it at all. The setting itself is left alone. If you want it more or less often, say
so; that is recorded as your decision.

**Reminder about the independent reviewer.** When 300 or more changed lines of code go to the main
branch and the conversation held no such review, or most of the lines were written after it, the
assistant sees one line next to the result of the push: start the review now, and tell you that the
push came first. Nothing is refused. Tests, dependency lock files and built files do not count. A
review is recognised by the helper type `conductor-reviewer`, by the title of the task given to a
helper, by the line
`Conductor preset: review` in that task, by the name or the opening of a script for several
helpers, and by the review command that was started; the other words of the task do not count. The
reminder does not see a push made through PowerShell, one to another branch, or one written in an
unusual way (through a variable, say); edits made with terminal commands it does not count as
written after the review.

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
`unmanaged file would be overwritten` and the path of the file. Keep them for manual comparison, or
run the installer with `--replace-modified`: it saves a copy and replaces the file. Do not delete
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
   diff inspection, reused results and new runs. What was checked on a screen comes with the
   screenshot the AI looked at, or with the path to it.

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
| The language of one project in Claude Code | record a language decision of the project in its `.conductor/decisions.md` (example below); it holds from the next conversation |
| The language of one project's adapters | `bash install-project.sh --repo <path> --language <name>` — overrides only that project, leaving the machine-wide choice untouched |

```text
2026-12-22 | [always] Reply in English in this project | the owner asks
```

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
`memory/migrate-lessons.sh` beside runtime; follow `playbooks/distill.md`. It is one
command: it files the lessons and names the ones that repeat earlier ones. The next run takes up an
interrupted one, and a lesson already filed word for word is not filed again.
Every session records and files its own lessons, in any project. The main reason to record one: the
owner came back because what was done does not work or is not what they meant. The others: a wrong
guess about a cause, a danger the reviewer confirmed, and a real bug a check caught. A recurring
lesson is a candidate for a rule: rules change only in the Conductor source, so the session looks for
it (the `CONDUCTOR_SOURCE` variable or the `source-checkout` file in the Conductor folder;
not found - it asks once where the source lives and remembers the answer). Found - it turns
the lesson into a rule itself; no source on this computer - it puts the candidate into
`rule-candidates.md` in the Conductor folder, where a session that has the source picks it
up.
In Claude Code and Codex the agent sees a ready search command from the start of the session, not a
selection of recent entries. Once the task is known, it runs the command with the words of the
request: `memory/recall.py --query "task words"` (Python 3 is needed). A short lesson is printed
whole. See `memory/recall.md`.
Search reads the inbox and full curated lessons, including files absent from the index.
A word weighs the more, the rarer it is in the memory. The everyday words of a request are better
left out: ten of them push out of the first five every fifth lesson that shares only two words with
the request. It retrieves lexical candidates: the agent judges meaning and applicability; synonyms
and terms in another language go into the same query. Recency only breaks ties
in relevance. No matches means no unrelated recent fallback. Read failures and exceeded
budgets return `PARTIAL`, not a successful empty result. Without Python, search files
directly. Memory stays unchanged; no new database, service or migration is needed.
Recall does not need to repeat on every message.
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

`bash uninstall.sh` from source uses the same mechanism. From ordinary PowerShell run
`conductor uninstall` itself: the word `bash` there may open the Linux inside Windows (WSL),
which has its own home folder. If Conductor was never installed there, there is nothing to
remove: the message names the folder that was searched and the command for Windows.
Lessons remain at their original location by default; `--keep-lessons` is compatible. Once
Conductor itself is gone, `bash uninstall.sh --remove-lessons` from source removes them (in Git
Bash). If the Conductor folder was deleted by hand, the `conductor` command can no longer start; use
`bash uninstall.sh` (on Windows in Git Bash): it removes the hooks left in the settings, and the
command, the reviewer's file and the rules for Codex and Antigravity when they are exactly what this
version installs; the others it leaves and names, each with the reason. Recorded decisions
(`decisions.md`) are never deleted.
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
                  doctor.sh — install health check, the remover for older versions'
                  git hooks
qa/               all.py — the checks, all at once, with one command;
                  lint.sh — the linter for budgets, wiring, and wording;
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
source of truth, and the live copies are always built from it. Before a push, `python qa/all.py`
runs the checks at the same time, with the same command as GitHub. Only GitHub runs the smoke
install and `shellcheck` (it looks for mistakes in shell scripts).
