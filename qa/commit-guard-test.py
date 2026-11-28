#!/usr/bin/env python3
"""Commit guard: a commit or push that would run after a failed step is refused; every
ordinary way of committing is let through; anything the reader cannot follow is let through.

The table drives the reader directly; the last cases drive the real hook the way Claude
Code does (JSON on stdin, a decision on stdout).
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "runtime/hooks/commit-guard.sh"
BASH = ("C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else shutil.which("bash"))
sys.path.insert(0, str(ROOT / "runtime/hooks"))
import commit_guard  # noqa: E402

HEREDOC_COMMIT = '''git add -A && git commit -q --author="Dee <d@e>" -m "$(cat <<'EOF'
Fix it; don't "break" | anything

A body with ; and | and $(odd) `things` (unbalanced " quote
EOF
)" && git push -u origin main'''

REFUSED = {
    # the six recorded incidents, by shape
    'bash qa/lint.sh; git commit -m x': 'followed by ";" or a new line',
    'bash qa/lint.sh; echo "exit=$?"; git commit -m x': 'followed by ";" or a new line',
    'bash qa/lint.sh | tail -1 && git commit -m x': 'feeds a pipe',
    'npm test 2>&1 | tail -20 && git add -A && git commit -m x && git push': 'feeds a pipe',
    'set -e; npm run lint && echo ok; git commit -m x': '"set -e" does not act there',
    'set -e\nnpm run lint && npm test && echo done\ngit commit -m x': '"set -e" does not act there',
    'npm test || true; git commit -m x': 'followed by "||" inside its own line',
    'npm test || true && git commit -m x': 'joined by "||"',
    # the same accident in other clothes
    'npm test\ngit commit -m x': 'followed by ";" or a new line',
    "python3 - <<'EOF'\nimport sys; sys.exit(1)\nEOF\ngit add -A && git commit -m x": 'followed by ";" or a new line',
    'make check & git push': 'runs in the background',
    'cargo fmt --check ; git -C repo commit -m x': 'followed by ";" or a new line',
    'cd repo && ./check.sh; GIT_AUTHOR_NAME=a git commit -m x': 'followed by ";" or a new line',
    'git diff --check; git commit -m x': 'followed by ";" or a new line',
    'set -e; set +e; npm test; git push': 'followed by ";" or a new line',
    'set -o pipefail; npm test | tee log; git push': 'followed by ";" or a new line',
    'npm test |& tail -3 && git push origin main': 'feeds a pipe',
    'set -euo pipefail\nnpm test | tee log || true\ngit commit -m x': 'followed by "||"',
}

ALLOWED = [
    'git commit -m x',
    'git push -u origin main',
    'git add -A && git commit -m "a; b | c" && git push',
    'bash qa/lint.sh && git commit -m x',
    'bash qa/lint.sh && npm test && git add -A && git commit -m x && git push',
    'cd repo; git add .; git commit -m x',               # nothing before it can be red
    'git status; git diff; git add -A; git commit -m x',
    'set -e\nnpm run lint\nnpm test\ngit commit -m x',     # errexit stops a plain line
    'set -euo pipefail; npm test | tee log; git commit -m x',
    'set -o pipefail; npm test | tail -5 && git commit -m x',
    'npm test > out.log 2>&1 && git commit -m x',
    'npm test &> out.log && git commit -m x',
    'FOO=1 BAR=2 npm test && git -c user.name=x commit -m x',
    'echo start; npm test && git commit -m x',
    "cat <<'EOF' > notes.txt\nanything; here | at all\nEOF\ngit add notes.txt && git commit -m x",
    HEREDOC_COMMIT,
    'git stash push -m wip; git status',                  # "push" here is not git push
    'git log --oneline | head -3',                        # no commit at all
    'echo "git commit; later"',
    'npm test; git log -1',
    # shell the reader does not follow: let through
    'if npm test; then git commit -m x; fi',
    'for f in a b; do echo $f; done; git commit -m x',
    '(npm test; git commit -m x)',
    'npm test; x="$(date)"; git commit -m "$x"',
    'npm test; bash -c "git commit -m x"',
    'npm test "unfinished; git commit -m x',
    '! npm test; git commit -m x',
]


class ReaderTest(unittest.TestCase):
    def test_a_commit_that_a_failed_step_cannot_stop_is_refused(self):
        for command, reason in REFUSED.items():
            with self.subTest(command=command):
                verdict = commit_guard.verdict(command)
                self.assertIsNotNone(verdict, "let through")
                self.assertIn(reason, verdict)

    def test_ordinary_commits_and_unreadable_shell_are_let_through(self):
        for command in ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(commit_guard.verdict(command))

    def test_the_refusal_names_the_step_and_the_action(self):
        verdict = commit_guard.verdict('bash qa/lint.sh; git push origin main')
        self.assertIn('`bash qa/lint.sh`', verdict)
        self.assertIn('runs the push whether it failed or not', verdict)

    def test_no_input_can_break_the_reader(self):
        for junk in ('', ';', '&&', '|', '<<', 'git', '"', "'", '\\', 'a <<', 'a <<EOF\nno end',
                     'a;;b', '$(', 'x & & y; git commit', '\x00git commit', 'a ' * 5000 + '; git commit'):
            with self.subTest(junk=junk[:20]):
                commit_guard.verdict(junk)  # must not raise


class HookTest(unittest.TestCase):
    def hook(self, command, raw=None, **env):
        payload = raw if raw is not None else json.dumps({
            "session_id": "s", "cwd": str(ROOT), "hook_event_name": "PreToolUse",
            "tool_name": "Bash", "tool_input": {"command": command}})
        done = subprocess.run([BASH, str(HOOK)], input=payload.encode("utf-8"),
                              env=dict(os.environ, **env), capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("utf-8")

    def test_the_hook_denies_in_the_form_claude_code_reads(self):
        reply = json.loads(self.hook('bash qa/lint.sh | tail -1 && git commit -m x'))
        decision = reply["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertIn("Conductor commit guard: nothing was run.", decision["permissionDecisionReason"])
        self.assertIn('"&&" and no pipe', decision["permissionDecisionReason"])

    def test_the_hook_is_silent_for_everything_else(self):
        self.assertEqual(self.hook('bash qa/lint.sh && git commit -m x'), "")
        self.assertEqual(self.hook('ls -la'), "")
        self.assertEqual(self.hook(HEREDOC_COMMIT), "")
        for raw in ("", "not json", "[]", '{"tool_name": "Bash", "tool_input": {"command": 7}}',
                    '{"tool_name": "Edit", "tool_input": {"command": "x; git commit"}}'):
            with self.subTest(raw=raw):
                self.assertEqual(self.hook(None, raw=raw), "")

    def test_the_off_switch(self):
        self.assertEqual(self.hook('npm test; git commit -m x', CONDUCTOR_COMMIT_GUARD="0"), "")
        self.assertNotEqual(self.hook('npm test; git commit -m x', CONDUCTOR_COMMIT_GUARD="1"), "")


if __name__ == "__main__":
    unittest.main()
