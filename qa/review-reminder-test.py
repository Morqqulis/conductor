#!/usr/bin/env python3
"""The reviewer reminder: one line next to a large, unreviewed push to the main branch, and
silence for every other push. Real git repositories, a conversation record in the form Claude
Code writes, and for the end-to-end case the real hook.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "runtime/hooks/commit-guard.sh"
BASH = ("C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else shutil.which("bash"))
sys.path.insert(0, str(ROOT / "runtime/hooks"))
import review_reminder  # noqa: E402

UNREVIEWED = "this conversation holds no independent review of them"
PERSON = {"GIT_AUTHOR_NAME": "Dee", "GIT_AUTHOR_EMAIL": "dee@example.com",
          "GIT_COMMITTER_NAME": "Dee", "GIT_COMMITTER_EMAIL": "dee@example.com"}


def code(lines, word="x"):
    return "".join(f"{word}{number} = {number}\n" for number in range(lines))


class ReminderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="conductor-reminder-")
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name).resolve()
        self.repo = self.top / "магазин"  # any alphabet
        self.git("init", "--quiet", "--bare", "-b", "main", str(self.top / "remote.git"), cwd=self.top)
        self.git("init", "--quiet", "-b", "main", str(self.repo), cwd=self.top)
        (self.repo / "old.py").write_text(code(3), encoding="utf-8", newline="\n")
        self.commit()
        self.git("remote", "add", "origin", str(self.top / "remote.git"))
        self.git("push", "--quiet", "-u", "origin", "main")
        self.record = self.top / "s-1.jsonl"
        self.entries = 0

    def git(self, *args, cwd=None):
        subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=cwd or self.repo, check=True,
                       capture_output=True, env={**os.environ, **PERSON})

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "x")

    def said(self, tool, record=None, **given):
        """One tool call in the conversation's record, a minute after the previous one."""
        self.entries += 1
        path = record or self.record
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({
                "type": "assistant", "timestamp": f"2026-12-01T10:{self.entries:02d}:00.000Z",
                "message": {"content": [{"type": "tool_use", "id": "t", "name": tool, "input": given}]},
            }, ensure_ascii=False, separators=(",", ":")) + "\n")

    def write(self, name, lines, record=None, committed=True):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code(lines), encoding="utf-8", newline="\n")
        self.said("Write", record, file_path=str(path), content=code(lines))
        if committed:
            self.commit()

    def line(self, command="git push", cwd=None):
        return review_reminder.reminder(command, {"cwd": str(cwd or self.repo), "transcript_path": str(self.record)})

    def test_a_large_push_nobody_read_brings_one_line_and_a_review_silences_it(self):
        self.write("shop/cart.py", 400)
        text = self.line()
        self.assertIn("about 400 changed lines of code go to main", text)
        self.assertIn(UNREVIEWED, text)
        self.said("Agent", description="Independent review of the cart", prompt="...")
        self.assertEqual(self.line(), "")
        self.write("shop/cart.py", 500)       # a fix after the review: smaller than the reviewed part
        self.said("Edit", file_path=str(self.repo / "shop/cart.py"), old_string="a\nb\nc", new_string="a\nB\nc")
        self.write("Shop/Orders.py", 1200)    # a whole new part after it
        self.assertIn("were written after its last independent review", self.line())

    def test_less_than_the_limit_or_the_smaller_part_after_the_review_stays_silent(self):
        self.write("a.py", 900)
        self.said("Agent", description="Проверка корзины", prompt="...")
        self.write("b.py", 350)  # over the limit, but the larger part was read
        self.assertEqual(self.line(), "")
        self.git("push", "--quiet", "origin", "main")
        self.write("c.py", 100)
        self.said("Agent", description="Проверка заказов", prompt="...")
        self.write("d.py", 299)  # the larger part, but under the limit
        self.assertEqual(self.line(), "")

    def test_what_counts_as_a_review(self):
        self.write("a.py", 400)
        before = self.record.read_bytes()
        reviews = (("Agent", {"description": "Skeptic: refute the claim"}),
                   ("Task", {"description": "x", "prompt": "Conductor preset: review|T2"}),
                   ("Agent", {"description": "x", "prompt": "y", "subagent_type": "conductor-reviewer"}),
                   ("Skill", {"skill": "code-review"}),
                   ("Workflow", {"script": "export const meta = {name: 'review-changes'}"}))
        others = (("Agent", {"description": "Build the orders page", "prompt": "then review and audit it"}),
                  ("Agent", {"description": "Open the preview page"}),
                  ("Skill", {"skill": "preview"}),
                  ("Skill", {"skill": "marketing:seo-audit"}),
                  ("Skill", {"skill": "superpowers:receiving-code-review"}),
                  ("Workflow", {"script": "export const meta = {name: 'migrate'}" + " " * 600 + "review"}))
        for expected, calls in (("", reviews), (UNREVIEWED, others)):
            for tool, given in calls:
                with self.subTest(tool=tool, given=str(given)[:60]):
                    self.record.write_bytes(before)
                    self.said(tool, **given)
                    self.assertIn(expected, self.line())
                    self.assertEqual(bool(self.line()), bool(expected))
        self.record.write_bytes(before + json.dumps({
            "type": "user", "timestamp": "2026-12-01T11:00:00Z", "message": {
                "content": "<command-name>/code-review</command-name>"}}, separators=(",", ":")).encode() + b"\n")
        self.assertEqual(self.line(), "", "the owner started the review with a command")
        self.record.write_bytes(before + json.dumps({
            "type": "user", "timestamp": "2026-12-01T11:00:00Z", "message": {
                "content": "<command-name>/preview</command-name>"}}, separators=(",", ":")).encode() + b"\n")
        self.assertIn(UNREVIEWED, self.line(), "a preview is not a review")

    def test_the_folder_and_the_branch_come_from_the_command(self):
        self.git("push", "--quiet", "origin", "main:feature")
        self.write("a.py", 400)
        self.assertEqual(self.line("git push origin --tags"), "")
        self.assertIn("go to main", self.line("git push origin main --tags"))
        self.git("checkout", "--quiet", "-b", "feature")
        shell = ("/" + self.repo.drive[0].lower() + self.repo.as_posix()[2:]) if os.name == "nt" else str(self.repo)
        for command in ("git push origin HEAD:main 2>&1 | tail -3", "git push origin feature:refs/heads/main",
                        f'cd "{shell}" && git push origin +HEAD:main', f"git -C '{shell}' push origin main",
                        f"cd {self.top.as_posix()}\ncd магазин; X=1 git -c a.b=c push -o ci.skip \\\n origin HEAD:main",
                        'git commit -m "$(cat <<\'EOF\'\ncd /nowhere\nEOF\n)" && git push origin HEAD:main',
                        "# it's the last step\ngit push origin HEAD:main  # that's all",
                        "echo it\\'s ready; git push origin HEAD:main", "echo a#'b\n'; git push origin HEAD:main"):
            with self.subTest(command=command):
                away = command.startswith(("cd", "git -C"))
                self.assertIn("go to main", self.line(command, cwd=self.top if away else None))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)  # a folder nobody can tell must not turn into the current one
        for command in ('cd "$REPO"; cd . && git push origin HEAD:main', "git push", "git push origin feature",
                        "git push origin HEAD", "git push --dry-run origin main",
                        "git push origin --delete main", "git push origin :main", "git push origin --tags",
                        "git push elsewhere HEAD:main", 'cd "$REPO" && git push origin HEAD:main',
                        "cd /nowhere && git push origin HEAD:main", "echo git push origin HEAD:main",
                        "git stash push", "git commit -m 'git push origin HEAD:main'",
                        "git commit -m 'Explain the release\ngit push origin HEAD:main is the last step'",
                        'echo "first; git push origin HEAD:main"', "# git push origin HEAD:main",
                        "git status  # then: git push origin HEAD:main; done"):
            with self.subTest(command=command):
                self.assertEqual(self.line(command), "")

    def test_everything_it_reads_has_one_time_limit(self):
        self.write("a.py", 400)
        self.addCleanup(setattr, review_reminder, "SECONDS", review_reminder.SECONDS)
        review_reminder.SECONDS = 0
        self.assertEqual(self.line(), "", "git counts too: a slow disk ends in silence, not in a wait")

    def test_only_code_is_counted(self):
        for name in ("notes.md", "package-lock.json", "app.test.ts", "tests/big.py", "dist/app.js", "photo.svg"):
            self.write(name, 400)
        self.assertEqual(self.line(), "")
        self.write("a.py", 299)
        self.assertEqual(self.line(), "")

    def test_a_commit_in_the_same_command_counts_what_is_not_committed_yet(self):
        self.write("new.py", 200, committed=False)
        self.write("old.py", 150, committed=False)
        self.assertEqual(self.line(), "", "these files are not part of a plain push")
        self.assertIn("about 347 changed lines", self.line('git add -A && git commit -m "x" && git push'))

    def test_work_of_helpers_counts_and_an_unreadable_record_is_silent(self):
        helper = self.top / "s-1/subagents/agent-1.jsonl"
        self.write("a.py", 400, record=helper)
        self.said("Agent", description="Review the plan", prompt="...")
        self.assertEqual(self.line(), "", "the helper wrote it before the review")
        self.write("b.py", 700, record=helper)
        self.assertIn("about 700 of them were written after", self.line())
        self.assertEqual(review_reminder.reminder("git push", {"cwd": str(self.repo)}), "")
        self.record.unlink()
        self.assertEqual(self.line(), "")

    def test_the_real_hook_adds_the_line_without_deciding_and_can_be_switched_off(self):
        self.write("a.py", 400)
        payload = json.dumps({"session_id": "s", "cwd": str(self.repo), "transcript_path": str(self.record),
                              "hook_event_name": "PreToolUse", "tool_name": "Bash",
                              "tool_input": {"command": "git push origin main"}}, ensure_ascii=False)

        def hook(**env):
            done = subprocess.run([BASH, str(HOOK)], input=payload.encode("utf-8"), capture_output=True,
                                  env={**os.environ, **PERSON, **env}, timeout=60)
            self.assertEqual((done.returncode, done.stderr), (0, b""))
            return done.stdout.decode("utf-8")
        reply = json.loads(hook())["hookSpecificOutput"]
        self.assertEqual(set(reply), {"hookEventName", "additionalContext"}, "it must not decide about the push")
        self.assertIn(UNREVIEWED, reply["additionalContext"])
        self.assertEqual(hook(CONDUCTOR_REVIEW_REMINDER="0"), "")
        self.record.write_bytes(b"\xff\x00 not json\n" * 3)
        self.assertIn(UNREVIEWED, hook(), "a damaged line is skipped, not fatal")


if __name__ == "__main__":
    unittest.main()
