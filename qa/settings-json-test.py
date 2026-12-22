#!/usr/bin/env python3
"""Test suite for tools/settings-json.py, driven exactly the way the installers drive it.

Why this file exists: settings-json.py is the highest-blast-radius code in this repo.
It performs surgery on settings.json files owned by OTHER tools - the user's model
choice, their theme, their own hooks, plugin state. A regression here does not break
Conductor; it silently corrupts someone else's configuration, and the user finds out
days later. An early version already did exactly that: a bare "conductor" substring
match deleted an unrelated "semiconductor-lint" hook. Ownership must recognize actual
shipped hook invocations, not names or metadata; tests check both foreign preservation
and legitimate removal.

Every test goes through the real CLI via subprocess - the same entry point the bash
installers call - and asserts on what is left on disk, never on imported internals.
Stdlib only (unittest + tempfile + subprocess + json), so `python qa/settings-json-test.py`
runs anywhere the installers do.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "settings-json.py"
)
# POSIX path on purpose: the installers always hand the tool the deployed conductor tree
# as a POSIX path, even on Windows (the hooks run under bash).
CONDUCTOR_DIR = "/home/user/.claude/conductor"

# A hook entry no sane sentinel may ever touch: "conductor" appears only as a bare
# substring of a longer word, exactly the shape that triggered the historical bug.
FOREIGN_HOOK_ENTRY = {
    "matcher": "Bash",
    "hooks": [{"type": "command", "command": "semiconductor-core-lint --fast"}],
}


def run_tool(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, TOOL, *argv], capture_output=True, text=True, encoding="utf-8"
    )


def write_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def read_json(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def canonical(data) -> str:
    """One unambiguous serialization, so 'survived at the JSON level' is byte-comparable."""
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


def is_conductor_entry(entry) -> bool:
    return f"{CONDUCTOR_DIR}/hooks/" in json.dumps(entry)


class SettingsJsonTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="settings-json-test-")
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "settings.json")

    def install(self) -> subprocess.CompletedProcess:
        return run_tool("install-hooks", "--file", self.path, "--conductor-dir", CONDUCTOR_DIR)

    # (1) Fresh install into a file that does not exist yet.
    def test_install_creates_valid_file_with_all_events(self):
        res = self.install()
        self.assertEqual(res.returncode, 0, f"install-hooks into a fresh file failed: {res.stderr}")
        data = read_json(self.path)  # raises -> the tool wrote invalid JSON

        hooks = data.get("hooks")
        self.assertIsInstance(hooks, dict, "install-hooks did not create a 'hooks' object")

        session = hooks.get("SessionStart")
        self.assertIsInstance(session, list, "SessionStart event missing after install")
        self.assertEqual(len(session), 1, "expected exactly one SessionStart entry")
        self.assertEqual(
            session[0].get("matcher"), "startup|resume|clear|compact|fork",
            "SessionStart matcher must cover startup|resume|clear|compact|fork "
            "(compact especially: post-compaction is when the core must be re-injected; "
            "fork: a branched session inherits no hook output)",
        )
        commands = [h.get("command") for h in session[0].get("hooks", [])]
        self.assertEqual(
            commands,
            [f'bash "{CONDUCTOR_DIR}/hooks/session-start.sh"',
             f'bash "{CONDUCTOR_DIR}/hooks/lessons-inject.sh"'],
            "SessionStart must run session-start.sh then lessons-inject.sh, quoted for bash",
        )

        for event, script in (
            ("SubagentStart", "subagent-start.sh"),
            ("UserPromptSubmit", "user-prompt.sh"),
        ):
            entries = hooks.get(event)
            self.assertIsInstance(entries, list, f"{event} event missing after install")
            self.assertTrue(
                any(script in json.dumps(e) for e in entries),
                f"{event} does not run {script}",
            )

        # Nothing runs after a tool call: every such hook would slow each command or edit.
        self.assertNotIn("PostToolUse", hooks)
        self.assertNotIn("PostToolUseFailure", hooks)
        # The edit helper: before every file-editing tool, and nothing else (a wider matcher
        # would run Python on every Read and Bash call).
        entries = [e for e in hooks.get("PreToolUse", []) if "pre-edit-snapshot.sh" in json.dumps(e)]
        self.assertEqual(len(entries), 1, "expected exactly one PreToolUse entry running pre-edit-snapshot.sh")
        self.assertEqual(entries[0].get("matcher"), "Edit|Write|MultiEdit|NotebookEdit")
        # The commit guard: before a command in either shell, and nothing else (it reads a command line).
        guard = [e for e in hooks["PreToolUse"] if "commit-guard.sh" in json.dumps(e)]
        self.assertEqual(len(guard), 1, "expected exactly one PreToolUse entry running commit-guard.sh")
        self.assertEqual(guard[0].get("matcher"), "Bash|PowerShell")
        self.assertEqual(len(hooks["PreToolUse"]), 2, "PreToolUse: the snapshot and the commit guard")

    def test_an_install_from_before_the_commit_guard_passes_the_default_audit_only(self):
        # The one case here that imports the module: the updater calls audit() the same way,
        # and the two audit modes are not reachable through the command line.
        import importlib.util
        spec = importlib.util.spec_from_file_location("settings_json", TOOL)
        MODULE = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(MODULE)

        def without_guard(entries):
            return [e for e in entries if "commit-guard.sh" not in json.dumps(e)]

        def guard_for_bash_alone(entries):
            return [dict(e, matcher="Bash") if "commit-guard.sh" in json.dumps(e) else e for e in entries]

        for earlier in (without_guard, guard_for_bash_alone):
            with self.subTest(earlier=earlier.__name__):
                self.assertEqual(self.install().returncode, 0)
                data = read_json(self.path)
                data["hooks"]["PreToolUse"] = earlier(data["hooks"]["PreToolUse"])
                self.assertEqual(MODULE.audit(data, CONDUCTOR_DIR, "bash"), [],
                                 "an update run by the older updater must not roll back")
                exact = MODULE.audit(data, CONDUCTOR_DIR, "bash", exact=True)
                self.assertTrue(any("'Bash|PowerShell'" in error and "PreToolUse" in error for error in exact), exact)
                MODULE.install(data, CONDUCTOR_DIR, "bash")
                self.assertEqual(MODULE.audit(data, CONDUCTOR_DIR, "bash", exact=True), [])
                self.assertEqual(MODULE.strip(data), 6)  # every Conductor command leaves, the guard included
                self.assertNotIn("hooks", data)

    # (2) install-hooks then strip-hooks is a round trip: foreign data is untouchable.
    def test_strip_after_install_round_trips_foreign_data(self):
        original = {
            "model": "user-chosen",
            "theme": "t\u00ebmn\u00e1ja",  # non-ASCII on purpose: ensure_ascii must not mangle it
            "hooks": {
                "PreToolUse": [
                    {"matcher": "Edit", "hooks": [{"type": "command", "command": "my-linter --fix"}]}
                ]
            },
        }
        write_json(self.path, original)
        before = canonical(read_json(self.path))

        self.assertEqual(self.install().returncode, 0, "install-hooks failed on a populated file")
        self.assertNotEqual(
            canonical(read_json(self.path)), before,
            "install-hooks changed nothing; the round trip below would prove nothing",
        )
        res = run_tool("strip-hooks", "--file", self.path)
        self.assertEqual(res.returncode, 0, f"strip-hooks failed after install: {res.stderr}")
        self.assertEqual(
            canonical(read_json(self.path)), before,
            "install + strip did not return the file to its pre-install content; "
            "foreign keys or foreign hooks were altered or lost",
        )

    # (2b) A file that never had hooks must not keep an empty 'hooks' key after the round trip.
    def test_strip_after_install_leaves_no_empty_hooks_key(self):
        write_json(self.path, {"model": "user-chosen"})
        self.assertEqual(self.install().returncode, 0, "install-hooks failed")
        self.assertEqual(run_tool("strip-hooks", "--file", self.path).returncode, 0,
                         "strip-hooks failed")
        self.assertNotIn(
            "hooks", read_json(self.path),
            "strip-hooks left an empty 'hooks' key behind; the file must look as if "
            "conductor was never installed",
        )

    # (3) Regression for the bare-substring bug: 'conductor' inside longer words is not ours.
    def test_semiconductor_lookalikes_survive_strip(self):
        write_json(self.path, {
            "semiconductor-commit-gate-x": {"enabled": True},
            "hooks": {"PostToolUse": [FOREIGN_HOOK_ENTRY]},
        })
        before = read_bytes(self.path)
        res = run_tool("strip-hooks", "--file", self.path)
        self.assertEqual(res.returncode, 0, f"strip-hooks failed on foreign-only file: {res.stderr}")
        self.assertEqual(
            read_bytes(self.path), before,
            "strip-hooks rewrote a file containing zero conductor entries; the "
            "semiconductor-* lookalikes were matched by the sentinel (substring bug is back)",
        )

    def test_foreign_commands_and_metadata_survive_strip(self):
        foreign = [
            {"type": "command", "command": "company-conductor-core-lint --fast"},
            {"type": "command", "command": "conductor-core-lint --fast"},
            {"type": "command", "command": "company-conductor-commit-gate --check"},
            {"type": "command", "command": "my-linter", "label": "conductor-core"},
            {"type": "command", "command": "my-linter",
             "description": f"see {CONDUCTOR_DIR}/hooks/session-start.sh"},
            {"type": "prompt", "prompt": f"Review {CONDUCTOR_DIR}/hooks/session-start.sh"},
            {"type": "command", "command": f'echo "{CONDUCTOR_DIR}/hooks/session-start.sh"'},
            {"type": "command", "command": f'bash "{CONDUCTOR_DIR}/hooks/company-check.sh"'},
            {"type": "command", "command": 'bash "/repo/conductor/tools/lint.sh"'},
            {"type": "command", "command": f'bash "{CONDUCTOR_DIR}/hooks/session-start.sh.bak"'},
            {"type": "command", "command": f'bash "{CONDUCTOR_DIR}/hooks/session-start.sh" && my-linter'},
            {"type": "command", "command": f'bash -c "{CONDUCTOR_DIR}/hooks/session-start.sh"'},
            {"type": "command", "command": 'bash "unterminated'},
            {"type": "command", "command": ""},
            {"type": "command", "command": None},
        ]
        for hook in foreign:
            with self.subTest(hook=hook):
                write_json(self.path, {"hooks": {"PreToolUse": [{"hooks": [hook]}]}})
                before = read_bytes(self.path)
                res = run_tool("strip-hooks", "--file", self.path)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(read_bytes(self.path), before, "foreign hook was removed or rewritten")

    def test_reinstall_and_audit_preserve_foreign_lookalikes(self):
        foreign = {
            "hooks": {"SessionStart": [{"hooks": [
                {"type": "command", "command": "company-conductor-core-lint --fast"},
                {"type": "command", "command": "my-linter", "label": "conductor-core"},
            ]}]},
        }
        write_json(self.path, foreign)
        for _ in range(2):
            res = self.install()
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(read_json(self.path)["hooks"]["SessionStart"][0],
                             foreign["hooks"]["SessionStart"][0], "installation erased foreign hooks")
        before_audit = read_bytes(self.path)
        res = run_tool("audit-hooks", "--file", self.path, "--conductor-dir", CONDUCTOR_DIR)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(read_bytes(self.path), before_audit)
        res = run_tool("strip-hooks", "--file", self.path)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(read_json(self.path), foreign)

    def test_shipped_legacy_powershell_commands_are_removed(self):
        commands = [
            f"pwsh -NoProfile -ExecutionPolicy Bypass -File {CONDUCTOR_DIR}/hooks/{name}.ps1"
            for name in ("session-start", "lessons-inject", "subagent-start", "user-prompt", "pre-commit-gate")
        ] + [
            'powershell -NoProfile -ExecutionPolicy Bypass -File "C:/User Space/.cursor/conductor/gate.ps1"',
            f"pwsh -NoProfile -ExecutionPolicy Bypass -File {CONDUCTOR_DIR}/adapters/cursor/gate.ps1",
        ]
        write_json(self.path, {"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": value} for value in commands
        ]}]}})
        res = run_tool("strip-hooks", "--file", self.path)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"commands removed: {len(commands)}", res.stdout)
        self.assertEqual(read_json(self.path), {})

    def test_standalone_hook_invocations_with_quoted_paths_are_removed(self):
        path = "/home/User Space/.claude/conductor/hooks/session-start.sh"
        commands = [f'"{path}"', f"bash '{path}'", f'/usr/bin/bash "{path}"',
                    f'"C:/Program Files/Git/bin/bash.exe" "{path}"',
                    f'bash --noprofile --norc "{path}"', f'sh "{path}"']
        write_json(self.path, {"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": value} for value in commands
        ]}]}})
        res = run_tool("strip-hooks", "--file", self.path)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"commands removed: {len(commands)}", res.stdout)
        self.assertEqual(read_json(self.path), {})

    # (4) A genuine conductor entry is recognized by its path - POSIX and Windows separators.
    def test_genuine_conductor_entries_are_removed(self):
        ours_posix = {"hooks": [{"type": "command",
                                 "command": f'bash "{CONDUCTOR_DIR}/hooks/user-prompt.sh"'}]}
        ours_win = {"hooks": [{"type": "command",
                               "command": 'bash "C:\\claude\\conductor\\hooks\\user-prompt.sh"'}]}
        write_json(self.path, {
            "hooks": {"PostToolUse": [FOREIGN_HOOK_ENTRY, ours_posix, ours_win]},
        })
        res = run_tool("strip-hooks", "--file", self.path)
        self.assertEqual(res.returncode, 0, f"strip-hooks failed: {res.stderr}")
        self.assertIn(
            "conductor hook commands removed: 2", res.stdout,
            "strip-hooks reports removed leaf commands, not whole event entries",
        )
        remaining = read_json(self.path)["hooks"]["PostToolUse"]
        self.assertEqual(
            remaining, [FOREIGN_HOOK_ENTRY],
            "strip-hooks had to remove both conductor path entries (/conductor/ and "
            "\\conductor\\) and keep only the foreign one",
        )

    def test_mixed_entry_preserves_foreign_hooks_and_wrapper_fields(self):
        mixed = {
            "matcher": "Bash",
            "label": "shared wrapper",
            "hooks": [
                {"type": "command", "command": "my-linter --fix", "timeout": 30},
                {"type": "command",
                 "command": f'bash "{CONDUCTOR_DIR}/hooks/test-run-journal.sh"',
                 "timeout": 10},
                {"type": "command",
                 "command": 'bash "C:\\claude\\conductor\\hooks\\test-run-journal.sh"',
                 "timeout": 10},
            ],
        }
        write_json(self.path, {"hooks": {"PostToolUse": [mixed]}})

        res = run_tool("strip-hooks", "--file", self.path)

        self.assertEqual(res.returncode, 0, f"strip-hooks failed: {res.stderr}")
        self.assertEqual(
            read_json(self.path),
            {"hooks": {"PostToolUse": [{
                "matcher": "Bash",
                "label": "shared wrapper",
                "hooks": [
                    {"type": "command", "command": "my-linter --fix", "timeout": 30}
                ],
            }]}},
            "strip-hooks removed a shared wrapper or its foreign sibling instead of only "
            "the POSIX and Windows Conductor leaf hooks",
        )

    # (5) Broken JSON: refuse loudly, touch nothing.
    def test_broken_json_is_refused_and_untouched(self):
        broken = b'{"model": "user-chosen", THIS IS NOT JSON'
        with open(self.path, "wb") as fh:
            fh.write(broken)
        for argv in (("strip-hooks", "--file", self.path),
                     ("install-hooks", "--file", self.path, "--conductor-dir", CONDUCTOR_DIR),
                     ("strip-key", "--file", self.path, "--key", "model")):
            res = run_tool(*argv)
            self.assertNotEqual(
                res.returncode, 0,
                f"{argv[0]} exited 0 on a broken JSON file; it must refuse",
            )
            self.assertEqual(
                read_bytes(self.path), broken,
                f"{argv[0]} modified a broken JSON file; refusal must leave it byte-identical",
            )

    # (6) Malformed but valid-JSON shapes: strip must not crash and must not lose data.
    def test_strip_tolerates_nondict_hooks_and_nonlist_events(self):
        for shape in (
            {"model": "user-chosen", "hooks": "not-a-dict"},
            {"model": "user-chosen", "hooks": {"SessionStart": "not-a-list", "PreToolUse": 7}},
        ):
            write_json(self.path, shape)
            before = read_bytes(self.path)
            res = run_tool("strip-hooks", "--file", self.path)
            self.assertEqual(
                res.returncode, 0,
                f"strip-hooks crashed on malformed shape {shape!r}: {res.stderr}",
            )
            self.assertEqual(
                read_bytes(self.path), before,
                f"strip-hooks altered a file it could not safely interpret: {shape!r}",
            )

    # (6b) Regression: install() once crashed with an AttributeError traceback when "hooks"
    # was present but not a dict (setdefault returned the non-dict value). It must refuse
    # in one clean line, the way load() refuses broken JSON, and leave the file untouched.
    def test_install_with_nondict_hooks_refuses_cleanly(self):
        write_json(self.path, {"model": "user-chosen", "hooks": "not-a-dict"})
        before = read_bytes(self.path)
        res = self.install()
        self.assertNotEqual(
            res.returncode, 0,
            "install-hooks exited 0 on a non-dict 'hooks' value; it must refuse",
        )
        self.assertNotIn(
            "Traceback", res.stderr,
            "install-hooks crashed with a Python traceback on a non-dict 'hooks' value "
            "instead of refusing cleanly",
        )
        self.assertIn(
            "refusing", res.stderr,
            "the refusal must say plainly that the file is not being touched",
        )
        self.assertEqual(
            read_bytes(self.path), before,
            "install-hooks modified a file whose 'hooks' shape it refused",
        )

    # (6c) Same refusal one level down: a TARGET event whose value is not a list must be
    # refused cleanly by install-hooks, file untouched - not surfaced as an AttributeError.
    def test_install_with_nonlist_target_event_refuses_cleanly(self):
        write_json(self.path, {"hooks": {"SessionStart": "not-a-list"}})
        before = read_bytes(self.path)
        res = self.install()
        self.assertNotEqual(res.returncode, 0,
                            "install-hooks exited 0 on a non-list SessionStart value")
        self.assertNotIn("Traceback", res.stderr,
                         "install-hooks crashed with a traceback on a non-list event value")
        self.assertIn("refusing", res.stderr,
                      "the refusal must say plainly that the file is not being touched")
        self.assertEqual(read_bytes(self.path), before,
                         "install-hooks modified a file whose event shape it refused")

    # (6d) A FOREIGN empty event array is not ours to delete: strip must leave it (and
    # must not rewrite the file at all when nothing of ours was found).
    def test_foreign_empty_event_array_survives_strip(self):
        write_json(self.path, {"hooks": {"ForeignEvent": []}})
        before = read_bytes(self.path)
        res = run_tool("strip-hooks", "--file", self.path)
        self.assertEqual(res.returncode, 0, f"strip-hooks failed: {res.stderr}")
        self.assertEqual(read_bytes(self.path), before,
                         "strip-hooks deleted or rewrote a foreign empty event array")
        # And after a full install+strip cycle the foreign empty event must still be there.
        self.assertEqual(self.install().returncode, 0, "install-hooks failed")
        self.assertEqual(run_tool("strip-hooks", "--file", self.path).returncode, 0,
                         "strip-hooks failed after install")
        self.assertEqual(read_json(self.path), {"hooks": {"ForeignEvent": []}},
                         "the foreign empty event array did not survive an install+strip cycle")

    # (7) strip-key removes what is there and shrugs at what is not.
    def test_strip_key_present_and_absent(self):
        write_json(self.path, {"model": "user-chosen", "conductor-commit-gate": {"on": True}})
        res = run_tool("strip-key", "--file", self.path, "--key", "conductor-commit-gate")
        self.assertEqual(res.returncode, 0, f"strip-key failed on a present key: {res.stderr}")
        self.assertEqual(
            read_json(self.path), {"model": "user-chosen"},
            "strip-key must remove exactly the named key and nothing else",
        )
        before = read_bytes(self.path)
        res = run_tool("strip-key", "--file", self.path, "--key", "conductor-commit-gate")
        self.assertEqual(res.returncode, 0, "strip-key on an absent key must be a no-op exit 0")
        self.assertEqual(
            read_bytes(self.path), before,
            "strip-key rewrote the file even though the key was absent",
        )

    # (8) install-hooks is idempotent: rerunning replaces, never accumulates.
    def test_install_twice_leaves_one_set_of_entries(self):
        write_json(self.path, {"hooks": {"SessionStart": [FOREIGN_HOOK_ENTRY]}})
        for i in (1, 2):
            res = self.install()
            self.assertEqual(res.returncode, 0, f"install-hooks run #{i} failed: {res.stderr}")
        hooks = read_json(self.path)["hooks"]
        for event in ("SessionStart", "SubagentStart", "UserPromptSubmit", "PreToolUse"):
            ours = [e for e in hooks.get(event, []) if is_conductor_entry(e)]
            self.assertEqual(
                len(ours), 2 if event == "PreToolUse" else 1,
                f"{event} holds {len(ours)} conductor entries after two installs; "
                "a second install must replace the first, not stack on top of it",
            )
        foreign = [e for e in hooks["SessionStart"] if not is_conductor_entry(e)]
        self.assertEqual(
            foreign, [FOREIGN_HOOK_ENTRY],
            "the pre-existing foreign SessionStart hook was lost or duplicated by reinstalling",
        )

    def test_hook_command_survives_shell_metacharacters_in_conductor_dir(self):
        # The registered command is a bash line with the path in double quotes, where `$`,
        # a backtick, `\\` and `"` still expand. A config directory carrying one of them used
        # to register a command bash would resolve to a different path. A backslash is not
        # exercised: the recogniser reads it as a Windows separator by design.
        tricky = '/home/user/.cl$aude/`x`/conductor'
        self.assertEqual(run_tool("install-hooks", "--file", self.path, "--conductor-dir", tricky).returncode, 0)
        entry = read_json(self.path)["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        self.assertTrue(entry.startswith("bash "), entry)
        # shutil.which, not a bare "bash": on Windows CreateProcess finds the System32 WSL
        # stub before Git Bash on PATH.
        bash = shutil.which("bash")
        self.assertIsNotNone(bash, "bash is required for this test")
        echoed = subprocess.run([bash, "-c", "printf '%s\\n' " + entry[len("bash "):]],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(echoed.stdout.rstrip("\n"), f"{tricky}/hooks/session-start.sh")
        audit = run_tool("audit-hooks", "--file", self.path, "--conductor-dir", tricky, "--shell", "bash")
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertEqual(run_tool("strip-hooks", "--file", self.path).returncode, 0)
        self.assertNotIn("hooks", read_json(self.path))

    def test_previous_release_matcher_passes_default_audit_but_not_exact(self):
        # An update runs the OLD installed updater, which verifies with the NEW module: the
        # previous matcher must still pass, or every update from that release rolls back.
        self.assertEqual(self.install().returncode, 0)
        data = read_json(self.path)
        data["hooks"]["SessionStart"][0]["matcher"] = "startup|resume|clear|compact"
        write_json(self.path, data)
        audit = ("audit-hooks", "--file", self.path, "--conductor-dir", CONDUCTOR_DIR)
        self.assertEqual(run_tool(*audit).returncode, 0)
        exact = run_tool(*audit, "--exact")
        self.assertEqual(exact.returncode, 1)
        self.assertIn("matcher must be 'startup|resume|clear|compact|fork'", exact.stderr)

    def with_retired(self, data):
        """`data` the way the previous release registered it: two recorders after tool calls."""
        for event, matcher, script in (
                ("PostToolUse", "Bash", "test-run-journal.sh"),
                ("PostToolUseFailure", "Bash", "test-run-journal.sh"),
                ("PostToolUse", "Edit|Write|MultiEdit|NotebookEdit", "post-edit-check.sh")):
            data["hooks"].setdefault(event, []).append({"matcher": matcher, "hooks": [
                {"type": "command", "command": f'bash "{CONDUCTOR_DIR}/hooks/{script}"', "timeout": 10}]})
        return data

    def test_registrations_of_earlier_releases_pass_until_the_next_install_removes_them(self):
        # The updater installed with an earlier release verifies with this module: the shapes
        # it finds must pass, or the update rolls back. Only the exact audit, which triggers
        # the re-registration, may flag them. And every script they name must still exist.
        audit = ("audit-hooks", "--file", self.path, "--conductor-dir", CONDUCTOR_DIR)
        self.assertEqual(self.install().returncode, 0)
        current = read_json(self.path)
        previous = self.with_retired(read_json(self.path))
        oldest = self.with_retired(read_json(self.path))
        del oldest["hooks"]["PreToolUse"]
        oldest["hooks"]["PostToolUse"].pop()  # from before the edit helper
        for label, data in (("previous", previous), ("oldest", oldest)):
            with self.subTest(label):
                write_json(self.path, data)
                self.assertEqual(run_tool(*audit).returncode, 0, run_tool(*audit).stderr)
                self.assertEqual(run_tool(*audit, "--exact").returncode, 1)
                self.assertEqual(self.install().returncode, 0)
                self.assertEqual(read_json(self.path), current)
        for entry in previous["hooks"]["PostToolUse"] + previous["hooks"]["PostToolUseFailure"]:
            name = entry["hooks"][0]["command"].rsplit("/", 1)[1].rstrip('"')
            script = os.path.join(os.path.dirname(TOOL), "..", "runtime", "hooks", name)
            self.assertTrue(os.path.isfile(script), f"{name}: registered by older installs")

    def test_edit_ritual_registrations_are_checked_exactly(self):
        audit = ("audit-hooks", "--file", self.path, "--conductor-dir", CONDUCTOR_DIR)
        cases = {
            "a retired recorder twice": lambda d: self.with_retired(self.with_retired(d)),
            "a retired recorder on every tool": lambda d: self.with_retired(d)["hooks"]["PostToolUse"][0].update(matcher="*"),
            "snapshot widened to every tool": lambda d: d["hooks"]["PreToolUse"][0].update(matcher="*"),
            "snapshot points at another script": lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].update(
                command=d["hooks"]["PreToolUse"][0]["hooks"][0]["command"].replace("pre-edit-snapshot", "post-edit-check")),
        }
        for label, damage in cases.items():
            with self.subTest(label):
                self.assertEqual(self.install().returncode, 0)
                data = read_json(self.path)
                damage(data)
                write_json(self.path, data)
                self.assertEqual(run_tool(*audit).returncode, 1, f"default audit accepted: {label}")

    def test_audit_accepts_exact_install_with_foreign_entries_without_rewriting(self):
        self.assertEqual(self.install().returncode, 0, "install-hooks failed")
        data = read_json(self.path)
        data["hooks"]["SessionStart"].append(FOREIGN_HOOK_ENTRY)
        data["foreign-note"] = {
            "names": ["session-start.sh", "lessons-inject.sh", "PostToolUseFailure"]
        }
        data["hooks"]["ForeignObject"] = {"command": "my-linter --fix"}
        data["hooks"]["ForeignString"] = "foreign malformed event"
        data["hooks"]["ForeignMixed"] = ["foreign", {"nested": [7, None]}]
        write_json(self.path, data)
        before = read_bytes(self.path)

        res = run_tool(
            "audit-hooks", "--file", self.path,
            "--conductor-dir", CONDUCTOR_DIR, "--shell", "bash",
        )

        self.assertEqual(res.returncode, 0, f"audit-hooks rejected a valid install: {res.stderr}")
        self.assertIn("audit passed", res.stdout)
        self.assertEqual(read_bytes(self.path), before, "audit-hooks rewrote settings.json")

    def test_audit_rejects_sentinel_in_unexpected_event_regardless_of_shape(self):
        self.assertEqual(self.install().returncode, 0, "install-hooks failed")
        baseline = read_json(self.path)
        registered_command = f'bash "{CONDUCTOR_DIR}/hooks/session-start.sh"'
        shapes = {
            "object": {"command": registered_command},
            "string": registered_command,
            "list": [{"foreign": True}, registered_command],
            "mixed": [7, {"nested": [None, {"command": registered_command}]}],
            "wrong-type": {"type": "prompt", "command": registered_command},
            "mixed-command-wrapper": {"command": "my-linter", "hooks": [
                {"command": registered_command}
            ]},
        }

        for label, shape in shapes.items():
            with self.subTest(label=label):
                data = json.loads(json.dumps(baseline))
                data["hooks"]["UnexpectedEvent"] = shape
                write_json(self.path, data)
                before = read_bytes(self.path)
                res = run_tool(
                    "audit-hooks", "--file", self.path,
                    "--conductor-dir", CONDUCTOR_DIR, "--shell", "bash",
                )
                self.assertNotEqual(
                    res.returncode, 0,
                    f"audit-hooks accepted a Conductor sentinel in {label} event data",
                )
                self.assertIn("UnexpectedEvent", res.stderr)
                self.assertEqual(read_bytes(self.path), before, "audit-hooks rewrote settings.json")

    def test_audit_rejects_duplicate_or_malformed_registrations_with_a_reason(self):
        self.assertEqual(self.install().returncode, 0, "install-hooks failed")
        baseline = read_json(self.path)

        cases = []

        duplicate = json.loads(json.dumps(baseline))
        duplicate["hooks"]["SessionStart"].append(
            json.loads(json.dumps(duplicate["hooks"]["SessionStart"][0]))
        )
        cases.append(("duplicate", duplicate, "exactly one"))

        malformed = json.loads(json.dumps(baseline))
        malformed["hooks"]["SubagentStart"] = "not-an-array"
        cases.append(("structure", malformed, "JSON array"))

        matcher = json.loads(json.dumps(baseline))
        matcher["hooks"]["SessionStart"][0]["matcher"] = "startup|resume"
        cases.append(("matcher", matcher, "matcher"))

        wrong_path = json.loads(json.dumps(baseline))
        wrong_path["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"] = (
            'bash "/wrong/conductor/hooks/user-prompt.sh"'
        )
        cases.append(("path", wrong_path, "command"))

        timeout = json.loads(json.dumps(baseline))
        timeout["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] = 9
        cases.append(("timeout", timeout, "timeout"))

        for label, data, reason in cases:
            with self.subTest(label=label):
                write_json(self.path, data)
                before = read_bytes(self.path)
                res = run_tool(
                    "audit-hooks", "--file", self.path,
                    "--conductor-dir", CONDUCTOR_DIR, "--shell", "bash",
                )
                self.assertNotEqual(res.returncode, 0, f"audit-hooks accepted {label}")
                self.assertIn(reason, res.stderr, f"audit-hooks gave no clear {label} reason")
                self.assertEqual(read_bytes(self.path), before,
                                 f"audit-hooks rewrote settings.json for {label}")


if __name__ == "__main__":
    unittest.main()
