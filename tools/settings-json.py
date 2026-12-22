#!/usr/bin/env python3
"""JSON surgery on agent settings files, for the Conductor installers.

The installers are bash, but settings.json is real JSON owned by other tools: it holds
the user's model choice, their own hooks, plugin state. Editing it with text tools
corrupts it sooner or later, and `jq` is not present on every machine this ships to.
Python is, so the JSON layer lives here and the shell layer stays declarative.

Mutating operations are atomic (write to a temp file in the same directory, then replace):

  install-hooks   remove every conductor entry, then add the current ones
  strip-hooks     remove every conductor entry, leave everything else untouched
  audit-hooks     read only; verify the exact current conductor registrations

Ownership requires a standalone invocation of a shipped Conductor hook script.
Names, descriptions, prompt text and commands that merely mention Conductor are not
ownership evidence. Unrecognized or compound commands are preserved for manual review.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import tempfile

OWNED_SCRIPT = re.compile(
    r"(?:^|/)conductor/(?:"
    r"hooks/(?:session-start|lessons-inject|subagent-start|user-prompt)\.(?:sh|ps1)|"
    r"hooks/(?:pre-edit-snapshot|post-edit-check|commit-guard)\.sh|"
    r"hooks/test-run-journal\.sh|hooks/pre-commit-gate\.ps1|"
    r"adapters/(?:cursor|antigravity)/gate\.ps1)$|"
    r"(?:^|/)(?:\.cursor|\.agents)/conductor/gate\.ps1$"
)

# SessionStart fires on these lifecycle events. "compact" matters most: after a context
# compaction the core would otherwise be gone from the model's context while the session
# continues, which is the exact moment the discipline is needed and hardest to notice.
# "fork" is a branched session that inherits no hook output from its parent: without it the
# fork ran with no core at all while the per-prompt reminder kept announcing Conductor.
SESSION_MATCHER = "startup|resume|clear|compact|fork"
# The edit helper (runtime/hooks/edit_guard.py) runs before every file-editing tool: it keeps
# the file as it was and passes on the owner's decisions for that part of the project.
EDIT_MATCHER = "Edit|Write|MultiEdit|NotebookEdit"
# The commit guard (runtime/hooks/commit_guard.py) runs before a command in either shell. On
# Windows Claude Code offers both, and a commit signed by an AI passed through the second one.
GUARD_MATCHER = "Bash|PowerShell"
# Matchers shipped by earlier releases. An update is executed by the INSTALLED (older)
# updater, which never re-renders hooks, but verifies them with the NEWLY written copy of
# this module - so the default audit must accept the previous shape or every such update
# rolls back. The exact audit (used to decide whether to re-render) still flags it, and the
# next update or reinstall writes the current matcher.
LEGACY_MATCHERS = {SESSION_MATCHER: ("startup|resume|clear|compact",), GUARD_MATCHER: ("Bash",)}
# Registrations of earlier releases that install() no longer writes (event, matcher, script).
# The default audit accepts them, the exact audit flags them so that the next install or
# update removes them. Until then they run the empty scripts kept under the same names.
RETIRED = (
    ("PostToolUse", "Bash", "test-run-journal.sh"),
    ("PostToolUseFailure", "Bash", "test-run-journal.sh"),
    ("PostToolUse", EDIT_MATCHER, "post-edit-check.sh"),
)


def load(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        text = fh.read().strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        sys.exit(f"settings-json: {path} is not valid JSON ({exc}); refusing to touch it")
    if not isinstance(data, dict):
        sys.exit(f"settings-json: {path} does not hold a JSON object; refusing to touch it")
    return data


def save(path: str, data: dict) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def unquote(word: str) -> str:
    """Strip one layer of shell quotes; undo only the escapes command() itself writes."""
    if word[:1] == '"' and word[-1:] == '"' and len(word) >= 2:
        return re.sub(r'\\([\\"$`])', r"\1", word[1:-1])
    if word[:1] == "'" and word[-1:] == "'" and len(word) >= 2:
        return word[1:-1]
    return word


def owned_script(value):
    """The shipped script a Bash/PowerShell invocation runs, with forward slashes, or None.
    Recognizes the command without executing shell text."""
    if not isinstance(value, str):
        return None
    try:
        # Non-POSIX mode retains Windows backslashes inside quoted paths. Strip the
        # surrounding quotes only; do not interpret variables, escapes or operators.
        words = shlex.split(value, posix=False)
    except ValueError:
        return None
    words = [unquote(word) for word in words]
    if not words:
        return None
    executable = words[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    options = tuple(word.lower() for word in words[1:-1])
    if len(words) == 1:
        script = words[0]
    elif executable in ("bash", "bash.exe", "sh", "sh.exe") and all(
        option in ("--noprofile", "--norc", "--login", "-l", "-e", "-u") for option in options
    ):
        script = words[-1]
    elif executable in ("pwsh", "pwsh.exe", "powershell", "powershell.exe") and options in (
        ("-file",), ("-noprofile", "-file"),
        ("-noprofile", "-executionpolicy", "bypass", "-file"),
    ):
        script = words[-1]
    else:
        return None
    script = script.replace("\\", "/")
    return script if OWNED_SCRIPT.search(script) else None


def owns_command(value) -> bool:
    return owned_script(value) is not None


def conductor_dirs(data: dict) -> set:
    """Every Conductor folder the registered hooks point to; None stands for an owned
    command that is not a `<folder>/hooks/<script>` path. One folder that is not the current
    one means the settings file came from another computer or profile (see relocated())."""
    found = set()

    def walk(entry) -> None:
        if isinstance(entry, dict):
            for value in entry.values():
                walk(value)
        elif isinstance(entry, list):
            for value in entry:
                walk(value)
        else:
            script = owned_script(entry)
            if script is not None:
                folder, separator, name = script.rpartition("/hooks/")
                found.add(folder if separator and folder and "/" not in name else None)

    walk(data.get("hooks"))
    return found


def relocated(data: dict, conductor_dir: str, shell: str):
    """The folder a complete, untouched registration points to when it is not conductor_dir
    (a copied settings file), else None. Anything else that differs - a changed timeout, a
    missing entry, two folders - is not a move and stays for manual review."""
    folders = conductor_dirs(data)
    if len(folders) != 1:
        return None
    folder = next(iter(folders))
    if folder is None or folder == conductor_dir or audit(data, folder, shell):
        return None
    return folder


def owns_hook(hook) -> bool:
    return (isinstance(hook, dict) and hook.get("type", "command") == "command"
            and owns_command(hook.get("command")))


def is_ours(entry) -> bool:
    """Read-only audit also detects misplaced commands inside malformed structures."""
    if isinstance(entry, dict):
        return any(is_ours(value) for value in entry.values())
    if isinstance(entry, list):
        return any(is_ours(value) for value in entry)
    return owns_command(entry)


def strip(data: dict, ours=owns_hook) -> int:
    """Drop the leaf hooks that are `ours` (all of Conductor's) from every hook event. Returns how
    many were removed."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    removed = 0
    for event in list(hooks):
        entries = hooks[event]
        if not isinstance(entries, list):
            continue
        kept = []
        removed_here = 0
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
                kept.append(entry)
                continue
            foreign = [hook for hook in entry["hooks"] if not ours(hook)]
            removed_from_entry = len(entry["hooks"]) - len(foreign)
            if removed_from_entry == 0:
                kept.append(entry)
                continue
            removed_here += removed_from_entry
            if foreign:
                preserved = dict(entry)
                preserved["hooks"] = foreign
                kept.append(preserved)
        removed += removed_here
        if removed_here == 0:
            # Nothing of ours here - a foreign event, even an empty one, is left exactly
            # as found: we did not create it, so "as if never installed" means not ours
            # to delete.
            continue
        if kept:
            hooks[event] = kept
        else:
            # An empty event array is not equivalent to an absent one for every reader;
            # leave the file the way it would look if we had never been installed.
            del hooks[event]
    if not hooks and removed:
        del data["hooks"]
    return removed


def command(shell: str, script: str) -> str:
    # The hook command is a shell line, so the path is double-quoted; inside double quotes
    # `\\`, `"`, `$` and a backtick are still interpreted and must be escaped, or a config
    # directory such as ~/.claude$x would register a command that bash expands differently.
    escaped = script
    for char in ("\\", '"', "$", "`"):
        escaped = escaped.replace(char, "\\" + char)
    return f'{shell} "{escaped}"'


def install(data: dict, conductor_dir: str, shell: str) -> None:
    strip(data)
    hooks = data.setdefault("hooks", {})
    # A "hooks" that is not an object is a broken settings file; refuse in one line, the
    # way load() does for broken JSON, instead of surfacing a traceback.
    if not isinstance(hooks, dict):
        sys.exit(f"settings-json: 'hooks' is not a JSON object ({type(hooks).__name__}); refusing to touch it")

    def add(event: str, entry: dict) -> None:
        entries = hooks.setdefault(event, [])
        # Same refusal as above, one level down: a target event whose value is not a list
        # is a broken settings file, and a traceback is not a refusal.
        if not isinstance(entries, list):
            sys.exit(f"settings-json: hooks.{event} is not a JSON array ({type(entries).__name__}); refusing to touch it")
        entries.append(entry)

    def cmd(name: str) -> dict:
        return {
            "type": "command",
            "command": command(shell, f"{conductor_dir}/hooks/{name}"),
            "timeout": 10,
        }

    add("SessionStart", {
        "matcher": SESSION_MATCHER,
        "hooks": [cmd("session-start.sh"), cmd("lessons-inject.sh")],
    })
    add("SubagentStart", {"hooks": [cmd("subagent-start.sh")]})
    add("UserPromptSubmit", {"hooks": [cmd("user-prompt.sh")]})

    add("PreToolUse", {"matcher": EDIT_MATCHER, "hooks": [cmd("pre-edit-snapshot.sh")]})
    # The commit guard is the one hook that can refuse a command: a `git commit` / `git push`
    # joined to an earlier step so that the step's failure cannot stop it, and a commit in the
    # name of an AI. Installs from before these two entries lack them: the default audit
    # accepts that and the exact audit registers them on the next update.
    add("PreToolUse", {"matcher": GUARD_MATCHER, "hooks": [cmd("commit-guard.sh")]})


def audit(data: dict, conductor_dir: str, shell: str, exact: bool = False) -> list[str]:
    """Return structural errors in the Conductor hook registrations.

    exact=False also accepts the registration shapes of earlier releases (see
    LEGACY_MATCHERS and RETIRED): an update run by an older installed updater checks its
    untouched settings with this module and must not roll back. exact=True demands the
    shape install() writes today.
    """
    def cmd(name: str) -> dict:
        return {
            "type": "command",
            "command": command(shell, f"{conductor_dir}/hooks/{name}"),
            "timeout": 10,
        }

    # (event, wanted entry, may be absent when not exact)
    expected = [
        ("SessionStart", {"matcher": SESSION_MATCHER,
                          "hooks": [cmd("session-start.sh"), cmd("lessons-inject.sh")]}, False),
        ("SubagentStart", {"hooks": [cmd("subagent-start.sh")]}, False),
        ("UserPromptSubmit", {"hooks": [cmd("user-prompt.sh")]}, False),
        ("PreToolUse", {"matcher": EDIT_MATCHER, "hooks": [cmd("pre-edit-snapshot.sh")]}, True),
        ("PreToolUse", {"matcher": GUARD_MATCHER, "hooks": [cmd("commit-guard.sh")]}, True),
    ]
    if not exact:
        expected += [(event, {"matcher": matcher, "hooks": [cmd(script)]}, True)
                     for event, matcher, script in RETIRED]

    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return ["hooks must be a JSON object"]

    errors = []
    claimed = {}
    for event, wanted, newer in expected:
        entries = hooks.get(event)
        if entries is None and newer and not exact:
            continue
        if not isinstance(entries, list):
            errors.append(f"hooks.{event} must be a JSON array")
            continue
        accepted = {wanted.get("matcher")}
        if not exact:
            accepted.update(LEGACY_MATCHERS.get(wanted.get("matcher"), ()))
        owned = [entry for entry in entries if is_ours(entry)]
        # Several Conductor entries may share an event; each is told apart by its matcher.
        candidates = [entry for entry in owned if isinstance(entry, dict) and entry.get("matcher") in accepted]
        if sum(1 for wanted_event, _, _ in expected if wanted_event == event) == 1:
            candidates = owned  # a single registration on this event: report it even if its matcher is wrong
        if not candidates and newer and not exact:
            continue
        if len(candidates) != 1:
            errors.append(
                f"hooks.{event} must contain exactly one Conductor registration "
                f"for matcher {wanted.get('matcher')!r}; found {len(candidates)}"
            )
            continue

        actual = candidates[0]
        claimed.setdefault(event, []).append(id(actual))
        if not isinstance(actual, dict):
            errors.append(f"hooks.{event} Conductor registration must be a JSON object")
            continue

        expected_keys = set(wanted)
        if set(actual) != expected_keys:
            errors.append(
                f"hooks.{event} Conductor registration has wrong structure; "
                f"expected fields {sorted(expected_keys)}"
            )
        if actual.get("matcher") not in accepted:
            errors.append(
                f"hooks.{event} matcher must be {wanted.get('matcher')!r}; "
                f"found {actual.get('matcher')!r}"
            )

        actual_hooks = actual.get("hooks")
        wanted_hooks = wanted["hooks"]
        if not isinstance(actual_hooks, list):
            errors.append(f"hooks.{event}.hooks must be a JSON array")
            continue
        if len(actual_hooks) != len(wanted_hooks):
            errors.append(
                f"hooks.{event}.hooks must contain {len(wanted_hooks)} command(s); "
                f"found {len(actual_hooks)}"
            )
            continue
        for index, (actual_hook, wanted_hook) in enumerate(zip(actual_hooks, wanted_hooks)):
            prefix = f"hooks.{event}.hooks[{index}]"
            if not isinstance(actual_hook, dict):
                errors.append(f"{prefix} must be a JSON object")
                continue
            if set(actual_hook) != set(wanted_hook):
                errors.append(
                    f"{prefix} has wrong structure; expected fields {sorted(wanted_hook)}"
                )
            if actual_hook.get("type") != "command":
                errors.append(f"{prefix}.type must be 'command'")
            if actual_hook.get("command") != wanted_hook["command"]:
                errors.append(
                    f"{prefix}.command must be {wanted_hook['command']!r}; "
                    f"found {actual_hook.get('command')!r}"
                )
            if actual_hook.get("timeout") != 10:
                errors.append(
                    f"{prefix}.timeout must be 10; found {actual_hook.get('timeout')!r}"
                )

    known = {event for event, _, _ in expected}
    for event, entries in hooks.items():
        if event not in known:
            if is_ours(entries):
                errors.append(f"hooks.{event} contains an unexpected Conductor registration")
            continue
        if not isinstance(entries, list):
            continue
        extra = [entry for entry in entries if is_ours(entry) and id(entry) not in claimed.get(event, [])]
        if extra and not any(e.startswith(f"hooks.{event}") for e in errors):
            errors.append(f"hooks.{event} contains an unexpected Conductor registration")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_install = sub.add_parser("install-hooks")
    p_install.add_argument("--file", required=True)
    p_install.add_argument("--conductor-dir", required=True,
                           help="POSIX path to the deployed conductor tree")
    p_install.add_argument("--shell", default="bash")

    p_strip = sub.add_parser("strip-hooks")
    p_strip.add_argument("--file", required=True)

    p_audit = sub.add_parser("audit-hooks")
    p_audit.add_argument("--file", required=True)
    p_audit.add_argument("--conductor-dir", required=True,
                         help="POSIX path to the deployed conductor tree")
    p_audit.add_argument("--shell", default="bash")
    p_audit.add_argument("--exact", action="store_true",
                         help="reject registration shapes of earlier releases too")

    # Antigravity stores its gate as a top-level key rather than a hook array, so removing it
    # needs a different shape of surgery than strip-hooks performs.
    p_key = sub.add_parser("strip-key")
    p_key.add_argument("--file", required=True)
    p_key.add_argument("--key", required=True)

    args = parser.parse_args()
    data = load(args.file)

    if args.cmd == "audit-hooks":
        errors = audit(data, args.conductor_dir.rstrip("/"), args.shell, exact=args.exact)
        if errors:
            for error in errors:
                print(f"settings-json: audit failed: {error}", file=sys.stderr)
            return 1
        print("conductor hook audit passed: exact registrations present")
        return 0

    if args.cmd == "install-hooks":
        install(data, args.conductor_dir.rstrip("/"), args.shell)
        save(args.file, data)
        print("hooks registered: SessionStart (core + decisions + lessons), SubagentStart, "
              "UserPromptSubmit, PreToolUse (edit snapshots, commit guard)")
        return 0

    if args.cmd == "strip-key":
        if args.key in data:
            del data[args.key]
            save(args.file, data)
            print(f"removed top-level key: {args.key}")
        else:
            print(f"key absent, nothing to do: {args.key}")
        return 0

    removed = strip(data)
    if removed:
        save(args.file, data)
    print(f"conductor hook commands removed: {removed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
