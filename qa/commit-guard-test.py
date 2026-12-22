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
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "runtime/hooks/commit-guard.sh"
BASH = ("C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else shutil.which("bash"))
sys.path.insert(0, str(ROOT / "runtime/hooks"))
import commit_author  # noqa: E402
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


class AuthorCase(unittest.TestCase):
    """Judges a command where git is set up with an identity: "Name <address>", or "" for no one.
    git itself answers, so what wins over what is never a guess of this test."""
    AI, OWNER, SHELL = "Claude <noreply@anthropic.com>", "Dee <dee@example.com>", "Bash"

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="conductor-guard-")
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name).resolve()
        for name, who in (("ai", cls.AI), ("person", cls.OWNER)):  # repositories with a name of their own
            (cls.folder / name / "part").mkdir(parents=True)
            subprocess.run(["git", "init", "--quiet"], cwd=cls.folder / name, check=True, capture_output=True)
            with open(cls.folder / name / ".git/config", "a", encoding="utf-8") as config:
                config.write("[user]\n\tname = {}\n\temail = {}\n".format(*who.rstrip(">").split(" <")))

    def judge(self, command, configured=OWNER, **session):
        return self.judge_all([command], configured, **session)[0]

    def judge_all(self, commands, configured=OWNER, **session):
        name, address = configured.rstrip(">").split(" <") if configured else ("", "")
        config = self.folder / f"{name or 'no one'}.config"
        lines = [f"name = {name}", f"email = {address}"] if name else ["useConfigOnly = true"]
        config.write_text("\n\t".join(["[user]", *lines]) + "\n", encoding="utf-8")
        clean = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "EMAIL"}
        with mock.patch.dict(os.environ, {**clean, "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1",
                                          **session}, clear=True), ThreadPoolExecutor(8) as pool:
            return list(pool.map(lambda command: commit_author.verdict(command, str(self.folder), self.SHELL), commands))

    def refused(self, *commands, configured=AI, why="AI identity", **session):
        for command, verdict in zip(commands, self.judge_all(commands, configured, **session)):
            with self.subTest(command=command):
                self.assertIn(why, verdict or "let through")

    def passes(self, *commands, configured=AI, **session):
        for command, verdict in zip(commands, self.judge_all(commands, configured, **session)):
            with self.subTest(command=command):
                self.assertIsNone(verdict)

    def each(self, cases):
        """(command, verdict) for a table of (command, identity git is set up with)."""
        for identity in dict.fromkeys(configured for _, configured in cases):
            commands = [command for command, configured in cases if configured == identity]
            yield from zip(commands, self.judge_all(commands, identity))

    def in_two_repositories(self, *shapes):
        """`{}` in a shape is the folder of a repository set up with a name of its own."""
        self.refused(*(shape.format("ai") for shape in shapes), configured=self.OWNER)
        self.passes(*(shape.format("person") for shape in shapes), configured=self.AI)

    def taken_away(self, *ways):
        """What the environment names is gone before the commit, so the name in the settings signs it."""
        commands = [f"{way}git commit -m x" for way in ways]
        self.refused(*commands, GIT_AUTHOR_NAME="Dee", GIT_AUTHOR_EMAIL="dee@example.com")
        self.passes(*commands, configured=self.OWNER, GIT_AUTHOR_NAME="Claude", GIT_AUTHOR_EMAIL="noreply@anthropic.com")

    def back_from_another_repository(self, *shapes):
        """The commit is made where the command started; the folder in between has another name."""
        self.refused(*(shape.format("person") for shape in shapes), configured=self.AI)
        self.passes(*(shape.format("ai") for shape in shapes), configured=self.OWNER)


class IdentityTest(AuthorCase):
    """A commit that would name an AI as author or co-author is refused."""

    def test_ai_lines_in_the_message_are_refused(self):
        for line in ("Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>",
                     "co-authored-by: Somebody <bot@anthropic.com>",
                     "Claude-Session: https://claude.ai/code/session_x",
                     "🤖 Generated with [Claude Code](https://claude.com/claude-code)"):
            with self.subTest(line=line):
                verdict = self.judge(f'git commit -m "Fix the parser\n\n{line}"')
                self.assertIn("AI attribution line", verdict)
        heredoc = "git commit -m \"$(cat <<'EOF'\nFix\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEOF\n)\""
        self.assertIn("AI attribution line", self.judge(heredoc))

    def test_an_ai_line_that_does_not_start_a_line_of_the_command_is_refused_too(self):
        line = "Co-Authored-By: Claude <noreply@anthropic.com>"
        for command in (f'git commit -m "Fix" -m "{line}"',
                        f"git commit -m 'Fix' -m '{line}'",
                        f'git commit -m "Fix" --trailer "{line}"',
                        f'git commit -m "Fix" --trailer="{line}"',
                        'git commit -m "Fix" --trailer "Co-authored-by=Claude <noreply@anthropic.com>"',
                        "git commit -m \"$(printf 'Fix\\n\\n" + line + "')\"",
                        'git commit -m "Fix" -m "Claude-Session: https://claude.ai/code/session_x"',
                        'git commit -m "Fix" -m "Co-Authored-By: Claude Opus 5.6"',         # no address at all
                        'git commit -m "Fix" --trailer "Co-Authored-By: Claude"',
                        f"printf 'Fix\\n\\n{line}\\n' | git commit -F -",
                        f'LINE="{line}"; git commit -m "Fix" -m "$LINE"'):
            with self.subTest(command=command):
                self.assertIn("AI attribution line", self.judge(command) or "let through")

    def test_the_app_and_the_products_named_claude_are_the_ai_too(self):
        """GitHub shows `claude[bot]` as a contributor; a person called Claude has a surname."""
        for who in ("claude[bot] <209825114+claude[bot]@users.noreply.github.com>", "Claude Code <claude-code@users.noreply.github.com>",
                    "Claude AI <claude@claude.ai>", "Claude Opus 5.6 <opus@example.com>", "Claude <claude@users.noreply.github.com>"):
            self.refused(f'git commit -m "Fix\n\nCo-authored-by: {who}"', f'git commit -m Fix --trailer "Co-authored-by: {who}"',
                         configured=self.OWNER, why="AI attribution line")
            self.refused(f'git commit -m x --author="{who}"', configured=self.OWNER)
            self.refused("git commit -m x", configured=who)
        for who in ("Claude Martin <claude@martin.example>", "Claude Aiken <c@aiken.example>", "Claude Codet <c@codet.example>",
                    "Jean-Claude Dupont <jc@dupont.example>"):
            self.passes(f'git commit -m "Fix\n\nCo-authored-by: {who}"', f'git commit -m x --author="{who}"', configured=self.OWNER)
            self.passes("git commit -m x", configured=who)

    def test_an_ai_author_is_refused_wherever_it_comes_from(self):
        self.assertIn("author would be an AI identity", self.judge("git commit -m x", configured=self.AI))
        self.assertIn("pass --author=", self.judge("git add -A && git commit -m x", configured=self.AI))
        for command, configured in (
                ('git commit --author="Claude <noreply@anthropic.com>" -m x', self.OWNER),
                ("GIT_AUTHOR_NAME=Claude GIT_AUTHOR_EMAIL=noreply@anthropic.com git commit -m x", self.OWNER),
                ("git commit --amend --reset-author --no-edit", self.AI),
                ('git -c user.name="Claude" -c user.email="noreply@anthropic.com" commit -m x', self.OWNER),
                ("git -c user.email=noreply@anthropic.com commit -m x", self.OWNER),
                ("git -c author.name=Claude -c user.name=Dee commit -m x", self.OWNER),  # git: author.* wins
                ("GIT_AUTHOR_NAME=Dee git commit -m x", self.AI),            # the address is still the AI's
                ('git config user.email noreply@anthropic.com && git config user.name Claude && git commit -m x', ""),
                ('git commit "--author=Claude <noreply@anthropic.com>" -m x', self.OWNER),   # quoted whole
                ('git commit --author=Claude -m x', self.OWNER),             # git looks the address up
                ("GIT_AUTHOR_NAME=Dee; GIT_AUTHOR_EMAIL=dee@example.com; git commit -m x", self.AI),  # not exported
        ):
            with self.subTest(command=command):
                self.assertIn("AI identity", self.judge(command, configured) or "let through")

    def test_a_name_in_the_environment_wins_as_it_does_in_git(self):
        session = {"GIT_AUTHOR_NAME": "Claude", "GIT_AUTHOR_EMAIL": "noreply@anthropic.com"}
        self.refused("git commit -m x", '-c user.name=Dee'.join(("git ", " -c user.email=dee@example.com commit -m x")),
                     "git config user.name Dee && git commit -m x", configured=self.OWNER, **session)
        self.passes("export GIT_AUTHOR_NAME=Dee GIT_AUTHOR_EMAIL=dee@example.com && git commit -m x",
                    "GIT_AUTHOR_NAME=Dee; GIT_AUTHOR_EMAIL=dee@example.com; git commit -m x",  # exported already
                    'git commit --author="Dee <dee@example.com>" -m x', configured=self.OWNER, **session)

    def test_git_is_asked_in_the_folder_of_the_commit(self):
        self.in_two_repositories("cd {} && git commit -m x", "cd {}/part; git add -A; git commit -m x",
                                 "git -C {} commit -m x", "cd {} && git -C part commit -m x", "pushd {} && git commit -m x",
                                 'cd "$NOWHERE"; cd "./{}" && git commit -m x', "(cd {} && git commit -m x) 2>&1 | tail -3",
                                 "{{ cd {} && git commit -m x; }}", "if cd {}; then git commit -m x; fi", "cd {} || exit 1; git commit -m x",
                                 "save() {{ cd {}; git commit -m x; }}; save", 'R={}; cd "$R/part" && git commit -m x',
                                 f"cd '{self.folder.as_posix()}/{{}}' && git commit -m x")
        if os.name == "nt":  # Git Bash writes C:/x as /c/x
            drive, rest = self.folder.as_posix().split(":", 1)
            self.in_two_repositories(f"cd /{drive.lower()}{rest}/{{}} && git commit -m x", f"git -C /{drive.lower()}{rest}/{{}} commit -m x")

    def test_a_folder_that_was_left_again_does_not_count(self):
        self.back_from_another_repository(
            "pushd {}; git status; popd; git commit -m x", "cd {} && git status; cd - >/dev/null; git commit -m x",
            "(cd {} && git status -s); git commit -m x", "said=$(cd {} && git status -s); git commit -m x",
            "said=`cd {} && git status -s`; git commit -m x", '(cd {} && git commit --author="Dee <dee@example.com>" -m a); git commit -m x')

    def test_a_name_that_was_set_counts_where_it_was_set(self):
        name = "user.name Dee; git {0} user.email dee@example.com"
        here, wide = f"git config {name.format('config')}", f"git config --global {name.format('config --global')}"
        self.passes(f"{here}; git commit -m x", f"({here}); git commit -m x", f"{wide}; git commit -m x",
                    "git config user.name Dee --local; git config user.email dee@example.com --local; git commit -m x",
                    "GIT_AUTHOR_NAME=Dee; GIT_AUTHOR_EMAIL=dee@example.com; export GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL; git commit -m x",
                    "export GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL; GIT_AUTHOR_NAME=Dee; GIT_AUTHOR_EMAIL=dee@example.com; git commit -m x",
                    "{ export GIT_AUTHOR_NAME=Dee GIT_AUTHOR_EMAIL=dee@example.com; git commit -m x; }")
        self.passes("export GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL; git commit -m x", GIT_AUTHOR_NAME="Dee", GIT_AUTHOR_EMAIL="dee@example.com")
        self.refused("(export GIT_AUTHOR_NAME=Dee GIT_AUTHOR_EMAIL=dee@example.com); git commit -m x")
        self.refused(f"cd ai; {wide}; git commit -m x",                       # the repository's own name is stronger
                     f"cd person; {here}; cd ..; git commit -m x", f"git -C person config {name.format('-C person config')}; git commit -m x")
        self.passes(f"cd ai; {here}; {wide}; git commit -m x", f"git -C ai config {name.format('-C ai config')}; git -C ai commit -m x")

    def test_a_name_taken_away_leaves_the_one_in_the_settings(self):
        both = "GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL"
        self.taken_away(f"unset {both}; ", "env -u GIT_AUTHOR_NAME -u GIT_AUTHOR_EMAIL ",
                        f"export GIT_AUTHOR_NAME=Ann GIT_AUTHOR_EMAIL=ann@example.com; git status; unset {both}; ",
                        f"unset {both}; GIT_AUTHOR_NAME=Ann; GIT_AUTHOR_EMAIL=ann@example.com; ")  # not exported any more
        self.passes(f"(unset {both}); git commit -m x", "rm -f out; git commit -m x",
                    GIT_AUTHOR_NAME="Dee", GIT_AUTHOR_EMAIL="dee@example.com")

    def test_an_author_read_from_the_settings_is_the_one_in_the_settings(self):
        """The rule names `git config user.name`: an agent may well write it into --author."""
        both = ('git commit --author="$(git config user.name) <$(git config user.email)>" -m x',
                'N=$(git config user.name); E=$(git config user.email); git commit --author="$N <$E>" -m "$(date)"')
        self.refused(*both)
        self.passes(*both, configured=self.OWNER)
        self.refused(*both, GIT_AUTHOR_NAME="Dee", GIT_AUTHOR_EMAIL="dee@example.com")  # not what the settings say
        self.passes('git config user.name; A="Dee <dee@example.com>"; git commit --author="$A" -m x',
                    "A=$(git log -1 --format='%an <%ae>'); git commit --author=\"$A\" -m x",
                    "git config user.name; A=$(git log -1 --format='%an <%ae>'); git commit --author=\"$A\" -m x")  # only looked
        self.refused('A="Claude <noreply@anthropic.com>"; git commit --author="$A" -m x', configured=self.OWNER)

    def test_only_the_options_of_the_commit_itself_count(self):
        """An option of the next command, or a word of the message, once let an AI author through."""
        self.refused(
                'git -C . add -A; git -C . commit -m "x"; git -C . log -1',
                'git commit -m "x" 2>&1 | tail -c 300',
                'git commit -m "x"; git -c color.ui=false status',
                "git commit -m x # keep -c",
                'git commit -m "Support the -c flag"',
                'git commit -qm "Fix" -m "why --amend now works" -- -C',
                "git commit -m --amend",
                'git commit --message "use --amend now"',
                "git commit -m $'Don\\'t\\nuse -c here'",
                "git commit -F - <<'EOF'\nSay --amend\nEOF",
                "git commit -m \"$(cat <<'EOF'\nSay --amend (see -C\n\nDon't stop\nEOF\n)\" && git -C . log -1",
                'git commit -m "`date` -c"; git -C . status',
                "git commit -m 'Say --author=\"Dee <dee@example.com>\" there'",
                "git commit --fixup HEAD",                        # these two make a commit of one's own
                "git commit --squash HEAD -m x",
        )

    def test_every_commit_of_the_line_is_judged(self):
        person = '--author="Dee <dee@example.com>"'
        self.refused(
                f"git commit -m a; git commit {person} -m b",
                f"git commit {person} -m a && git commit -m b",
                "GIT_AUTHOR_NAME=Dee GIT_AUTHOR_EMAIL=dee@example.com git commit -m a; git commit -m b",
                "(cd sub && git commit -m x) 2>&1 | tail -3",
                "if npm test; then git add -A; git commit -m x; fi",
                "for part in a b; do git -C $part commit -m x; done",
                "{ git add -A; git commit -m x; }",
                'said=$(cd "$(pwd)" && git commit -m x 2>&1); echo "$said"',
                "echo `git commit -m x`",
                "time git commit -m x", "timeout 60 git commit -m x", "rtk git commit -m x",
                "env -u GIT_COMMITTER_NAME git commit -m x", "timeout -s KILL 60 git commit -m x", "nice -n 5 git commit -m x",
                "echo x | xargs -I{} git commit -m {}", "echo x | xargs -I {} git commit -m {}", "function save { git commit -m x; }; save",
        )

    def test_the_owner_and_everything_not_judged_pass(self):
        allowed = [
            ('git commit -m "Fix the parser"', self.OWNER),
            ('git commit --author="Dee <dee@example.com>" -m x', self.AI),       # the option decides
            ("git commit --author 'Dee <dee@example.com>' -m x", self.AI),
            ("GIT_AUTHOR_NAME=Dee GIT_AUTHOR_EMAIL=dee@example.com git commit -m x", self.AI),
            ("git commit --amend --no-edit", self.AI),                           # keeps the old author
            ("git commit -C HEAD~1", self.AI),
            ("git push origin main", self.AI),                                   # only commits have authors
            ("git log --author=Claude", self.AI),
            ('git commit -m "Remove the Co-Authored-By: lines for AI from old commits"', self.OWNER),
            ("git commit -m 'Refuse \"Co-Authored-By: Claude\" lines'", self.OWNER),  # named, no address
            ('git -c user.name=Dee -c user.email=dee@example.com commit -m x', self.AI),
            ('GIT_AUTHOR_NAME=Dee GIT_AUTHOR_EMAIL=dee@example.com git -c user.name=Claude commit -m x', self.OWNER),
            ('git commit -m x', "Claude Dupont <claude@dupont.example>"),        # a person
            ('git commit -m x', ""),                                             # git could not be asked
            ("git commit -aC HEAD~1", self.AI),
            ("git commit -CHEAD~1; git -C . log -1", self.AI),
            ("git commit --reuse-message=HEAD~1", self.AI),
            ("git commit -m 'Refuse --author=\"Claude <noreply@anthropic.com>\"' --author='Dee <dee@example.com>'", self.AI),
            ("git commit -m \"$(cat <<'EOF'\nIt is (a \"test\nEOF\n)\" \\\n  --author=\"Dee <dee@example.com>\"", self.AI),
            ('if true; then git commit --author="Dee <dee@example.com>" -m x; fi', self.AI),
            ("export GIT_AUTHOR_NAME=Dee GIT_AUTHOR_EMAIL=dee@example.com; git commit -m a; git commit -m b", self.AI),
            ("git config user.name Dee && git config --local user.email dee@example.com && git commit -m x", self.AI),
            ("echo 'git commit -m x'; git log --grep \"git commit\"", self.AI),
            ("cat <<'EOF'\ngit commit -m x\nEOF", self.AI),
            ('bash -c "git commit -m x"', self.AI),                              # another shell: not looked into
            ('git commit -m "no end', ""),
            ('git commit -m "Fix" -m "Co-Authored-By: Claude Martin <claude@martin.example>"', self.OWNER),   # a person
            ("git commit -m 'Refuse \"Co-Authored-By: Claude <noreply@anthropic.com>\" lines'", self.OWNER),
            ("git commit -m x; git log --grep='Co-Authored-By: Claude <noreply@anthropic.com>'", self.OWNER),
            ('git commit -m "Thank Claude for the idea"', self.OWNER),
        ]
        for command, verdict in self.each(allowed):
            with self.subTest(command=command):
                self.assertIsNone(verdict)

    def test_an_option_behind_an_unreadable_part_still_counts(self):
        # Bash runs a heredoc that nothing ends; its own quotes inside ${...} are read by no one here.
        for command in ("git commit --author='Dee <dee@example.com>' -F - <<EOF\nno end",
                        "git commit -m \"${name//\"'\"/}\" --author=\"Dee <dee@example.com>\""):
            with self.subTest(command=command):
                self.assertIsNone(self.judge(command, self.AI))

    def test_no_input_can_break_the_reader(self):
        for junk in ("", ";", "&&", "|", "<<", "git", '"', "'", "\\", "`", "$'", "$(", ")", "((", "a <<", "a <<EOF\nno end",
                     "a;;b", "x & & y; git commit", "\x00git commit", "git commit -m", "git commit --author",
                     '"$(' * 3000 + "git commit", "$(" * 3000 + "git commit", "`" * 3001 + "git commit",
                     "A=x; " + "A=$A$A; " * 60 + "git commit -m $A"):
            with self.subTest(junk=junk[:20]):
                self.judge(junk, self.OWNER)  # must not raise

    def test_a_long_line_is_read_at_once(self):
        """A search that starts over at every word takes 15 seconds here: the guard would be cut off."""
        started = time.monotonic()
        self.passes('git commit -m "Fix\nco-authored-by: ' + "claude " * 16000 + '<"', configured=self.OWNER)
        self.assertLess(time.monotonic() - started, 5)


class PowerShellTest(AuthorCase):
    """The same duty for a command given to the PowerShell tool, in the ways agents write it."""
    AI, OWNER, SHELL = AuthorCase.AI, AuthorCase.OWNER, "PowerShell"
    LINE = "Co-Authored-By: Claude <noreply@anthropic.com>"

    def test_an_ai_name_is_refused(self):
        for command, verdict in self.each((
                (f"git commit -m @'\nFix\n\n{self.LINE}\n'@", self.OWNER),
                (f'git add -A; git commit -m "Fix`n`n{self.LINE}"', self.OWNER),
                (f'$msg = @"\nFix\n\n{self.LINE}\n"@\ngit commit -m $msg', self.OWNER),
                (f"git commit -m 'Fix' -m '{self.LINE}'", self.OWNER),
                ('if ($?) { git commit --author="Claude <noreply@anthropic.com>" -m x }', self.OWNER),
                ("$env:GIT_AUTHOR_NAME = 'Claude'; git commit -m x", self.OWNER),
                ('$env:GIT_AUTHOR_EMAIL="noreply@anthropic.com"\ngit commit -m x', self.OWNER),
                ("& \"C:\\Program Files\\Git\\cmd\\git.exe\" -c user.name='Claude' commit -m x", self.OWNER),
                ("git `\n  commit -m x", self.AI),
                ("$out = git commit -m x 2>&1", self.AI),
                ("$out=git commit -m x", self.AI),
                ("Set-Location 'C:\\my repo' && git commit -m x", self.AI),
                ("Write-Output 'it''s ready' # note\ngit commit -m x", self.AI),
                ("(git commit -m x) | Out-Null", self.AI),
                # an option of the next command, a word of the message, a second commit
                ('git commit -m "x"; git -c color.ui=false status', self.AI),
                ('git commit -m "x" 2>&1 | Select-Object -Last 5; git -C . log -1', self.AI),
                ("git commit -m @'\nSay --amend (see -C\n\nDon't stop\n'@\ngit -C . log -1", self.AI),
                ('git commit -m "It is ""quoted"" -c here" -m --amend', self.AI),
                ('if ($?) { git commit -m "x" }; git -C . log -1', self.AI),
                ('if (Test-Path a) { git commit -m "x" }', self.AI),
                ("git commit -m (Get-Content msg.txt -Raw); git -C . log -1", self.AI),
                ("git commit -m a --author='Dee <dee@example.com>'; git commit -m b", self.AI),
                ("git commit -m 'Say --author=\"Dee <dee@example.com>\"'", self.AI),
                ("git commit --fixup HEAD", self.AI),
                ("git config user.name 'Claude'; git config user.email 'noreply@anthropic.com'; git commit -m x", ""),
                # an answer kept in anything a value can be put into
                *((f"{kept} git commit -m x", self.AI) for kept in (
                    "[string]$out =", "$script:out =", "${out} =", "$out, $err =", "$log +=", "$r.out =", '$h["a"] =',
                    "$x = @{ a =", "function f { return", ".", "cmd /c")),
                ("git <# note #> commit -m x", self.AI),
                ("$out, $err =git commit -m x", self.AI),
                ("git commit -m a = b", self.AI),                                       # no assignment here
                ("& { param($text) git commit -m $text } 'x'", self.AI),
                ("$a = @'\n'@; git commit -m @'\nFix\n'@; git -C . log -1", self.AI),
                ("git commit -m \u201cFix -c it\u201d; git -C . status", self.AI),             # curly quotes are quotes
                ("git commit -m 'it\u2019\u2019s --amend'; git -C . status", self.AI),
                ("${env:GIT_AUTHOR_NAME} = 'Claude'; git commit -m x", self.OWNER),
                ("$env:GIT_AUTHOR_EMAIL = $env:GIT_COMMITTER_EMAIL = 'noreply@anthropic.com'; git commit -m x", self.OWNER),
                ("$GIT_AUTHOR_NAME = 'Dee'; $GIT_AUTHOR_EMAIL = 'dee@example.com'; git commit -m x", self.AI),  # variables
                ('git commit "--author=Claude <noreply@anthropic.com>" -m x', self.OWNER),
                ('git commit -m "Fix" -m "Co-Authored-By: Claude Opus 5.6"', self.OWNER),
        )):
            with self.subTest(command=command):
                self.assertIsNotNone(verdict, "let through")

    def test_the_owner_and_everything_that_is_no_commit_pass(self):
        for command, verdict in self.each((
                ("git commit -m @'\nFix the parser\n'@", self.OWNER),
                ("git commit --author='Dee <dee@example.com>' -m x", self.AI),
                ("$env:GIT_AUTHOR_NAME='Dee'; $env:GIT_AUTHOR_EMAIL='dee@example.com'; git commit -m x", self.AI),
                ("git commit --amend --no-edit", self.AI),
                (f"Write-Output 'git commit; {self.LINE}'", self.AI),
                ("$text = @'\ngit commit -m x\n'@", self.AI),
                ('$text = "one`" two\ngit commit -m x"', self.AI),
                ("# git commit -m x", self.AI),
                ("<# git commit\n -m x #> git status", self.AI),
                ('Get-Content notes.txt | Select-String "git commit"', self.AI),
                ("git log --author=Claude --grep commit", self.AI),
                ("Get-Item git; Write-Output commit", self.AI),
                ("git commit -m (Get-Content msg.txt -Raw) --author='Dee <dee@example.com>'", self.AI),
                ("git commit -m ${text} --author='Dee <dee@example.com>'", self.AI),
                ("git commit -m 'a'--author='Dee <dee@example.com>'", self.AI),         # two words to PowerShell
                ('git commit -m $(Get-Content msg.txt -Raw) 2>&1 --author "Dee <dee@example.com>" | Out-Null', self.AI),
                ("git commit -m 'Refuse --author=\"Claude <noreply@anthropic.com>\"' --author='Dee <dee@example.com>'", self.AI),
                ("git commit -aC HEAD; git -C . log -1", self.AI),
                ("$env:GIT_AUTHOR_NAME='Dee'; $env:GIT_AUTHOR_EMAIL='dee@example.com'; git commit -m a; git commit -m b", self.AI),
                ("$env:GIT_AUTHOR_NAME = (git config user.name); $env:GIT_AUTHOR_EMAIL = $address; git commit -m x", self.AI),
                ("$env:GIT_AUTHOR_NAME = $env:GIT_COMMITTER_NAME = 'Dee'; $env:GIT_AUTHOR_EMAIL = 'dee@example.com'; git commit -m x",
                 self.AI),
                ("git config user.name 'Dee'; git config user.email 'dee@example.com'; git commit -m x", self.AI),
                ("$GIT_AUTHOR_NAME = 'Claude'; git commit -m x", self.OWNER),
                ("git commit -m 'Fix' -m 'Co-Authored-By: Claude Martin <claude@martin.example>'", self.OWNER),
        )):
            with self.subTest(command=command):
                self.assertIsNone(verdict)

    def test_git_is_asked_in_the_folder_of_the_commit(self):
        self.in_two_repositories("Set-Location {}; git commit -m x", "cd {}; git commit -m x", "git -C {} commit -m x",
                                 "Set-Location -Path './{}/part'; git commit -m x", "Push-Location {}; git commit -m x",
                                 "Set-Location {} -ErrorAction Stop; git commit -m x", "if (Test-Path {0}) {{ cd {0} }}; git commit -m x")
        self.back_from_another_repository("Push-Location {}; git status; Pop-Location; git commit -m x", "cd {}; git status; cd -; git commit -m x",
                                          "pushd {}; popd; git commit -m x",
                                          "Push-Location; Set-Location {}; git status; Pop-Location; git commit -m x")

    def test_an_author_read_from_the_settings_is_the_one_in_the_settings(self):
        both = ('$n = git config user.name; $e = git config user.email; git commit --author="$n <$e>" -m x',
                'git commit --author="$(git config user.name) <$(git config user.email)>" -m x')
        self.refused(*both)
        self.passes(*both, configured=self.OWNER)
        self.passes('$a = git log -1 --format="%an <%ae>"; git commit --author=$a -m x')

    def test_a_name_taken_away_leaves_the_one_in_the_settings(self):
        self.taken_away("$env:GIT_AUTHOR_NAME = $null; $env:GIT_AUTHOR_EMAIL = $null; ",
                        "$env:GIT_AUTHOR_NAME = ''; $env:GIT_AUTHOR_EMAIL=\"\"; ",
                        "Remove-Item Env:GIT_AUTHOR_NAME, Env:GIT_AUTHOR_EMAIL; ",
                        "Remove-Item Env:GIT_AUTHOR_NAME,Env:GIT_AUTHOR_EMAIL; ",
                        "ri Env:\\GIT_AUTHOR_NAME -ErrorAction SilentlyContinue; Remove-Item -Path env:git_author_email; ")
        self.passes("Get-Item Env:GIT_AUTHOR_NAME, Env:GIT_AUTHOR_EMAIL; git commit -m x",
                    GIT_AUTHOR_NAME="Dee", GIT_AUTHOR_EMAIL="dee@example.com")

    def test_quotes_inside_a_string_do_not_end_it(self):
        """An option behind the quote is a word of the message; one behind the string is an option."""
        for text in ('"Say ""--amend"" twice"', '"Say `"new`" --amend"', "'Say ''--amend'' twice'", 'It`"s` --amend'):
            self.refused(f"git commit -m {text}")
            self.passes(f"git commit -m {text} --amend", f"git commit -m {text} --author='Dee <dee@example.com>'")
        self.refused('git commit -m Fix --trailer "Co-authored-by`: Claude <claude@users.noreply.github.com>"',
                     configured=self.OWNER, why="AI attribution line")

    def test_no_input_can_break_the_reader(self):
        for junk in ("", "`", "'", '"', "@'", "@'\nno end", "<#", "$x =", "=", "git", "git `", "& ", "{(;)}",
                     "$env:GIT_AUTHOR_NAME =", "\x00git commit", '"$(' * 2000 + "git commit"):
            with self.subTest(junk=junk[:20]):
                self.judge(junk, self.OWNER)  # must not raise


class HookTest(unittest.TestCase):
    def hook(self, command, raw=None, tool="Bash", **env):
        payload = raw if raw is not None else json.dumps({
            "session_id": "s", "cwd": str(ROOT), "hook_event_name": "PreToolUse",
            "tool_name": tool, "tool_input": {"command": command}},
            ensure_ascii=False)  # Claude Code sends other alphabets as they are, not as \uXXXX
        # Hermetic: the author git would use must not depend on the machine running the suite
        # (a cloud session presets an AI identity, which the guard rightly refuses).
        person = {"GIT_AUTHOR_NAME": "Dee", "GIT_AUTHOR_EMAIL": "dee@example.com"}
        done = subprocess.run([BASH, str(HOOK)], input=payload.encode("utf-8"),
                              env=dict(os.environ, **{**person, **env}), capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("utf-8")

    def test_the_hook_denies_in_the_form_claude_code_reads(self):
        reply = json.loads(self.hook('bash qa/lint.sh | tail -1 && git commit -m x'))
        decision = reply["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertIn("Conductor commit guard: nothing was run.", decision["permissionDecisionReason"])
        self.assertIn('"&&" and no pipe', decision["permissionDecisionReason"])

    def test_the_hook_reads_powershell_for_the_name_alone(self):
        ai = {"GIT_AUTHOR_NAME": "Claude", "GIT_AUTHOR_EMAIL": "noreply@anthropic.com"}
        reply = json.loads(self.hook("git add -A; git commit -m 'Правка'", tool="PowerShell", **ai) or "{}")
        self.assertEqual(reply.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", "let through")
        self.assertIn("AI identity", reply["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIn("AI identity", self.hook("Git commit -m x", tool="PowerShell", **ai) or "let through")
        # A failed step before the commit is judged by the rules of Bash only; the owner's own commit passes.
        self.assertEqual(self.hook("npm test; git commit -m 'Правка'", tool="PowerShell"), "")

    def test_the_hook_is_silent_for_everything_else(self):
        self.assertEqual(self.hook('bash qa/lint.sh && git commit -m x'), "")
        self.assertEqual(self.hook('ls -la'), "")
        self.assertEqual(self.hook(HEREDOC_COMMIT), "")
        for raw in ("", "not json", "[]", '{"tool_name": "Bash", "tool_input": {"command": 7}}',
                    '{"tool_name": "Edit", "tool_input": {"command": "x; git commit"}}'):
            with self.subTest(raw=raw):
                self.assertEqual(self.hook(None, raw=raw), "")

    def test_the_hook_asks_git_for_the_author_in_the_session_directory(self):
        # A folder named in another alphabet: read in the Windows code page, its name fell
        # apart, git could not be asked and an AI author went through unnoticed.
        with tempfile.TemporaryDirectory(prefix="conductor-guard-Проект-") as top:
            for name, email in (("Claude", "noreply@anthropic.com"), ("Dee", "dee@example.com")):
                repo = Path(top) / name
                repo.mkdir()
                for args in (("init", "--quiet"), ("config", "user.name", name), ("config", "user.email", email)):
                    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
            clean = {key: value for key, value in os.environ.items()
                     if not key.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))}

            def ask(repo, **extra):
                payload = json.dumps({"tool_name": "Bash", "cwd": str(Path(top) / repo),
                                      "tool_input": {"command": "git commit -m x"}}, ensure_ascii=False)
                done = subprocess.run([BASH, str(HOOK)], input=payload.encode("utf-8"),
                                      env=dict(clean, **extra), capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout.decode("utf-8")

            reply = json.loads(ask("Claude"))["hookSpecificOutput"]
            self.assertEqual(reply["permissionDecision"], "deny")
            self.assertIn("its author would be an AI identity (Claude <noreply@anthropic.com>",
                          reply["permissionDecisionReason"])
            self.assertEqual(ask("Dee"), "")
            self.assertEqual(ask("Claude", CONDUCTOR_COMMIT_IDENTITY="0"), "")  # this part alone, off
            self.assertEqual(ask("Claude", CONDUCTOR_COMMIT_GUARD="0"), "")
            self.assertEqual(ask("Claude", GIT_AUTHOR_NAME="Dee", GIT_AUTHOR_EMAIL="dee@example.com"), "")

    def test_the_off_switch(self):
        self.assertEqual(self.hook('npm test; git commit -m x', CONDUCTOR_COMMIT_GUARD="0"), "")
        self.assertNotEqual(self.hook('npm test; git commit -m x', CONDUCTOR_COMMIT_GUARD="1"), "")


if __name__ == "__main__":
    unittest.main()
