#!/usr/bin/env python3
"""Real hooks, migration and isolated installation; never use live memory."""
import json
import time
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
HOOK = Path(os.environ.get("CONDUCTOR_MEMORY_HOOK", ROOT / "runtime/hooks/lessons-inject.sh"))
MIGRATE = Path(os.environ.get("CONDUCTOR_MIGRATE_TOOL", ROOT / "tools/migrate-lessons.sh"))


# The harness hands over at most 10,000 characters of one hook; the block keeps below it with
# room left for the one-line environment note.
MAX_BLOCK = 9000


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="conductor-memory-")
        self.addCleanup(self.tmp.cleanup)
        self.tmp.name = os.path.realpath(self.tmp.name)  # it may be a short name (RUNNER~1) or a link
        self.config = Path(self.tmp.name) / "config with spaces"
        self.home = self.config / "conductor"
        self.store = self.home / "lessons"
        self.store.mkdir(parents=True)
        self.ledger = self.home / "lessons.md"
        self.index = self.store / "INDEX.md"
        self.profile = Path(self.tmp.name) / "profile"
        self.profile.mkdir()
        self.env = dict(os.environ, HOME=self.profile.as_posix(), USERPROFILE=str(self.profile),
                        GIT_CONFIG_GLOBAL=str(self.profile / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        CLAUDE_CONFIG_DIR=self.config.as_posix(),
                        CONDUCTOR_HOME=self.home.as_posix(), CONDUCTOR_LESSONS=self.ledger.as_posix())
        # Hermetic: a project directory inherited from the calling session would add that
        # project's own decisions file to every hook payload under test.
        self.env.pop("CLAUDE_PROJECT_DIR", None)

    def run_script(self, script, *args):
        return subprocess.run([BASH, str(script), *map(str, args)], env=self.env, cwd=self.tmp.name,
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def payload(self):
        result = self.run_script(HOOK)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        if not result.stdout:
            return ""
        text = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(text), MAX_BLOCK)
        return text

    def session_block(self, cwd=None, project_env=None, stdin_data=None):
        env = {k: v for k, v in self.env.items() if k != "CLAUDE_PROJECT_DIR"}
        if project_env is not None:
            env["CLAUDE_PROJECT_DIR"] = str(project_env)
        data = stdin_data if stdin_data is not None else json.dumps({"hook_event_name": "SessionStart",
                                                                     "cwd": str(cwd or self.tmp.name)})
        result = subprocess.run([BASH, str(HOOK)], env=env, input=data, capture_output=True,
                                text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(text), MAX_BLOCK)
        return text

    def test_owner_decisions_arrive_first_and_newest_first(self):
        project = Path(self.tmp.name) / "project with spaces"
        (project / ".conductor").mkdir(parents=True)
        (project / ".conductor/decisions.md").write_text(
            "# comment\n2026-11-04 | Plugin postponed | several users need access\n", encoding="utf-8")
        (self.home / "decisions.md").write_text(
            "2026-10-01 | OLD_GLOBAL | never\n2026-11-04 | NEW_GLOBAL | never\n", encoding="utf-8")
        self.ledger.write_text("2026-11-01 | trigger | LESSON_RULE\n", encoding="utf-8")
        text = self.session_block(cwd=project)
        self.assertTrue(text.startswith("OWNER DECISIONS"), text[:80])
        self.assertIn("Plugin postponed | several users need access", text)
        self.assertLess(text.index("NEW_GLOBAL"), text.index("OLD_GLOBAL"))
        self.assertNotIn("# comment", text)
        self.assertIn("CONDUCTOR LESSONS", text)  # lessons navigation still delivered
        self.assertIn("Record a decision only when the owner states it explicitly", text)
        self.assertIn("Do not copy the owner's words: write a precise, self-contained instruction", text)

    def test_no_decisions_yet_still_says_where_to_record(self):
        text = self.session_block()
        self.assertIn("OWNER DECISIONS", text)
        self.assertIn("None recorded yet.", text)
        self.assertIn(str(self.home / "decisions.md").replace(os.sep, "/") if os.name == "nt" else str(self.home / "decisions.md"), text)

    def test_many_decisions_keep_the_newest_and_count_the_rest(self):
        lines = [f"2026-10-{i % 28 + 1:02d} | decision {i:03d} with enough words to take real space | none"
                 for i in range(200)]
        (self.home / "decisions.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        text = self.session_block()
        self.assertIn("decision 199", text)          # newest kept
        self.assertNotIn("decision 000", text)       # oldest yields
        self.assertRegex(text, r"Not shown: \d+ older")

    def project(self, lines, *folders):
        root = Path(self.tmp.name) / "big project"
        (root / ".conductor").mkdir(parents=True, exist_ok=True)
        for folder in folders:
            (root / folder).mkdir(parents=True, exist_ok=True)
            above, git, _ = folder.partition(".git")
            for data in (root / above / git, root / folder) if git else ():
                self.git_data(data)
        (root / ".conductor/decisions.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return root

    @staticmethod
    def git_data(folder):
        """The least that git itself takes for its data: an empty `.git` makes no repository."""
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    LONG = [f"2026-11-{i % 28 + 1:02d} | project decision {i:03d} " + "with many words " * 25 + "| none"
            for i in range(120)]

    def without_python(self):
        """The same environment where every Python on the PATH fails, as the Store stub does."""
        stubs = Path(self.tmp.name) / "no-python"
        stubs.mkdir(exist_ok=True)
        for name in ("python3", "python"):
            (stubs / name).write_text("#!/usr/bin/env bash\nexit 9\n", encoding="utf-8")
            (stubs / name).chmod(0o755)
        self.env["PATH"] = stubs.as_posix() + os.pathsep + self.env["PATH"]

    def test_a_long_project_file_never_hides_the_decisions_for_all_projects(self):
        # The project's own long file used up the whole room, so the owner's rule for every
        # project reached no session at all.
        (self.home / "decisions.md").write_text(
            "2026-12-17 | ONLY_RUSSIAN " + "to the owner, in every project " * 12 + "| never\n", encoding="utf-8")
        project = self.project(self.LONG)
        for python in (True, False):
            with self.subTest(python=python):
                if not python:
                    self.without_python()
                text = self.session_block(cwd=project)
                self.assertIn("ONLY_RUSSIAN", text)
                self.assertIn("project decision 119", text, "the newest project decision")
                self.assertLess(text.index("ONLY_RUSSIAN"), text.index("project decision 119"))

    def test_decisions_marked_always_are_shown_however_old_they_are(self):
        old = ["2026-01-02 | [always] NEVER_SEND_MAIL without a yes | the owner lifts it",
               "2026-01-03 | [Always] KEEP_BACKUPS | none"]
        text = self.session_block(cwd=self.project(old + self.LONG))
        self.assertIn("NEVER_SEND_MAIL", text)
        self.assertIn("KEEP_BACKUPS", text)
        self.assertLess(text.index("NEVER_SEND_MAIL"), text.index("project decision 119"))

    def test_decisions_for_one_part_are_counted_not_shown(self):
        project = self.project(["2026-11-01 | [apps/shop] SHOP_ONLY | none",
                                "2026-11-02 | [apps/shop/, apps\\pay] SHOP_AND_PAY | none",
                                "2026-11-03 | [no/such/folder] MISTYPED_MARK | none",
                                "2026-11-04 | GENERAL | none"], "apps/shop", "apps/pay")
        text = self.session_block(cwd=project)
        self.assertNotIn("SHOP_ONLY", text)
        self.assertNotIn("SHOP_AND_PAY", text)
        self.assertIn("apps/shop 2", text)
        self.assertIn("apps/pay 1", text)
        self.assertIn("GENERAL", text)
        self.assertIn("MISTYPED_MARK", text, "a mark that names no folder must not hide a decision")

    def test_a_mark_that_no_edit_can_match_does_not_hide_the_decision(self):
        # Each of these names something that exists, yet is never the relative path of an edited file.
        project = self.project([], "apps/shop")
        (project / ".conductor/decisions.md").write_text("".join(
            f"2026-11-0{day} | [{mark}] {word} | none\n" for day, (mark, word) in enumerate((
                (".", "WHOLE_PROJECT"), (f"{project.as_posix()}/apps/shop", "FULL_PATH"),
                (f"../{project.name}/apps/shop", "PATH_FROM_OUTSIDE"), ("./apps/shop", "SHOP_ONLY")), 1)),
            encoding="utf-8")
        text = self.session_block(cwd=project)
        for word in ("WHOLE_PROJECT", "FULL_PATH", "PATH_FROM_OUTSIDE"):
            with self.subTest(word):
                self.assertIn(word, text)
        self.assertNotIn("SHOP_ONLY", text, "an ordinary mark still waits for its folder")

    def test_a_link_or_a_loosely_spelled_folder_is_not_taken_for_a_part(self):
        project = self.project(["2026-11-01 | [API](docs/api.md) LINK_FIRST | none",
                                "2026-11-02 | [apps/shop.] TRAILING_DOT | none",  # Windows opens it all the same
                                "2026-11-03 | [apps//shop] DOUBLE_SLASH | none"], "api", "apps/shop")
        text = self.session_block(cwd=project)
        self.assertIn("LINK_FIRST", text)
        self.assertIn("TRAILING_DOT", text)
        self.assertIn("apps/shop 1", text, "a doubled slash still names the folder")

    def test_without_the_delivery_at_an_edit_every_decision_is_listed(self):
        self.env["CONDUCTOR_PART_DECISIONS"] = "0"
        text = self.session_block(cwd=self.project(["2026-11-01 | [apps/shop] SHOP_ONLY | none"], "apps/shop"))
        self.assertIn("SHOP_ONLY", text)
        self.assertNotIn("by part", text)

    def test_a_session_in_a_subfolder_works_with_the_repositorys_decisions(self):
        root = self.project(["2026-11-01 | OF_THE_REPOSITORY | none", "2026-11-02 | [apps/shop] SHOP_ONLY | none"],
                            ".git", "apps/shop/src")
        text = self.session_block(cwd=root / "apps/shop/src")
        self.assertIn("OF_THE_REPOSITORY", text)
        self.assertIn("apps/shop 1", text)
        self.assertIn(f"or {root.as_posix()}/.conductor/decisions.md (this project only)", text)
        nearer = root / "apps/shop/.conductor/decisions.md"
        nearer.parent.mkdir()
        nearer.write_text("2026-11-03 | OF_THE_SHOP | none\n", encoding="utf-8")
        text = self.session_block(cwd=root / "apps/shop/src")
        self.assertIn("OF_THE_SHOP", text)
        self.assertIn("OF_THE_REPOSITORY", text, "the farther file holds here too")
        self.assertIn(f"or {nearer.as_posix()} (this project only)", text)
        self.project(["2026-11-01 | [always] ALWAYS_OF_THE_REPOSITORY | none", "2026-11-02 | [apps/shop] SHOP_ONLY | none",
                      *self.LONG], "apps/shop/src")
        nearer.write_text("\n".join(self.LONG).replace("project", "shop") + "\n", encoding="utf-8")
        text = self.session_block(cwd=root / "apps/shop/src")
        self.assertIn("ALWAYS_OF_THE_REPOSITORY", text, "a long nearer file must not push it out")
        self.assertIn("shop decision 119", text)
        self.assertRegex(text, rf"\d+ older in {root.as_posix()}/\.conductor/decisions\.md", "counted, not lost")

    def test_a_submodule_belongs_to_the_project_around_it_and_a_plain_repository_does_not(self):
        root = self.project(["2026-11-01 | [always] OUTER_ALWAYS | none", "2026-11-02 | [libs/one] ABOUT_ONE | none"],
                            ".git/modules/libs/one", "libs/one/src", "libs/two/.git", "libs/two/src")
        (root / "libs/one/.git").write_text("gitdir: ../../.git/modules/libs/one\n", encoding="utf-8")
        text = self.session_block(cwd=root / "libs/one/src")
        self.assertIn("OUTER_ALWAYS", text)
        self.assertIn("libs/one 1", text)
        text = self.session_block(cwd=root / "libs/two/src")
        self.assertNotIn("OUTER_ALWAYS", text, "nothing says that the owner of one is the owner of the other")
        self.assertIn(f"or {root.as_posix()}/libs/two/.conductor/decisions.md (this project only)", text)
        (root / ".conductor/decisions.md").unlink()
        text = self.session_block(cwd=root / "libs/one/src")
        self.assertIn(f"or {root.as_posix()}/libs/one/.conductor/decisions.md (this project only)", text,
                      "a first decision stays with the repository it was made in")

    def test_a_home_folder_kept_in_git_is_not_the_project_of_everything_in_it(self):
        self.git_data(self.profile / ".git")
        (self.profile / ".conductor").mkdir()
        (self.profile / ".conductor/decisions.md").write_text("2026-11-01 | ABOUT_THE_HOME | none\n", encoding="utf-8")
        notes = self.profile / "notes"
        notes.mkdir()
        text = self.session_block(cwd=notes)
        self.assertNotIn("ABOUT_THE_HOME", text)
        self.assertIn(f"or {notes.as_posix()}/.conductor/decisions.md (this project only)", text)
        self.assertIn("ABOUT_THE_HOME", self.session_block(cwd=self.profile))

    def test_a_new_decision_is_recorded_where_every_later_session_looks(self):
        root = Path(self.tmp.name) / "fresh"
        self.git_data(root / ".git")
        (root / "apps/shop").mkdir(parents=True)
        text = self.session_block(cwd=root / "apps/shop")
        self.assertIn(f"or {root.as_posix()}/.conductor/decisions.md (this project only)", text)
        self.assertIn("None recorded yet.", text)

    def test_a_linked_working_copy_shows_the_main_checkouts_decisions(self):
        # The file is often not in git; a new working copy then has none and claimed "none recorded".
        main = self.project(["2026-11-01 | OF_THE_MAIN_CHECKOUT | none"], ".git/worktrees/fix-1")
        copy = Path(self.tmp.name) / "copies/fix-1"
        (copy / "src").mkdir(parents=True)
        for pointer in (f"{main.as_posix()}/.git/worktrees/fix-1", "../../big project/.git/worktrees/fix-1"):
            (copy / ".git").write_text(f"gitdir: {pointer}\n", encoding="utf-8")
            for folder in (copy, copy / "src"):
                with self.subTest(pointer=pointer, folder=folder.name):
                    text = self.session_block(cwd=folder)
                    self.assertIn("OF_THE_MAIN_CHECKOUT", text)
                    self.assertIn(f"or {main.as_posix()}/.conductor/decisions.md (this project only)", text)

    def test_a_linked_working_copy_with_its_own_file_shows_what_was_decided_later_too(self):
        # A file kept in git: the copy has the version of its own branch.
        same = ["2026-11-01 | [always] IN_BOTH | none", "2026-11-02 | OLD_ONE | none"]
        main = self.project([*same, "2026-11-04 | [always] LATER_ALWAYS | none", "2026-11-05 | LATER_ONE | none"],
                            ".git/worktrees/fix-1")
        copy = Path(self.tmp.name) / "copies/fix-1"
        (copy / ".conductor").mkdir(parents=True)
        (copy / ".git").write_text(f"gitdir: {main.as_posix()}/.git/worktrees/fix-1\n", encoding="utf-8")
        own = copy / ".conductor/decisions.md"
        own.write_text("\n".join([*same, "2026-11-03 | ONLY_IN_THE_COPY | none"]) + "\n", encoding="utf-8")
        text = self.session_block(cwd=copy)
        for word in ("IN_BOTH", "OLD_ONE", "LATER_ALWAYS", "LATER_ONE", "ONLY_IN_THE_COPY"):
            self.assertEqual(text.count(word), 1, text)
        self.assertIn(f"or {own.as_posix()} (this project only)", text, "a new one stays with the branch it is made on")

    def test_a_working_copy_whose_main_folder_is_not_there_keeps_its_decisions_itself(self):
        # The main folder was renamed, or the copy was made by the Linux inside Windows.
        copy = Path(self.tmp.name) / "copies/fix-1"
        copy.mkdir(parents=True)
        (copy / ".git").write_text(f"gitdir: {self.tmp.name}/renamed/.git/worktrees/fix-1\n", encoding="utf-8")
        self.assertIn(f"or {copy.as_posix()}/.conductor/decisions.md (this project only)", self.session_block(cwd=copy))

    def test_a_folder_opened_by_its_second_name_starts_with_its_projects_decisions(self):
        root = self.project(["2026-11-01 | OF_THE_REPOSITORY | none"], ".git", "apps/shop")
        link = Path(self.tmp.name) / "shop"
        if os.name == "nt":
            import _winapi  # a junction: a symbolic link needs special rights here
            _winapi.CreateJunction(str(root / "apps/shop"), str(link))
        else:
            link.symlink_to(root / "apps/shop", target_is_directory=True)
        self.assertIn("OF_THE_REPOSITORY", self.session_block(cwd=link))

    def test_a_linked_working_copy_of_a_submodule_finds_its_main_checkout(self):
        root = self.project([], ".git/modules/my lib", ".git/modules/my lib/worktrees/fix-1", "my lib/.conductor")
        (root / ".git/modules/my lib/config").write_text(
            "[core]\n\tbare = false\n\tworktree = ../../../my lib\n", encoding="utf-8")
        (root / "my lib/.conductor/decisions.md").write_text("2026-11-01 | OF_THE_LIBRARY | none\n", encoding="utf-8")
        copy = Path(self.tmp.name) / "copies/lib"
        copy.mkdir(parents=True)
        (copy / ".git").write_text(f"gitdir: {root.as_posix()}/.git/modules/my lib/worktrees/fix-1\n", encoding="utf-8")
        text = self.session_block(cwd=copy)
        self.assertIn("OF_THE_LIBRARY", text)
        self.assertIn(f"or {root.as_posix()}/my lib/.conductor/decisions.md (this project only)", text)

    def test_without_python_nothing_is_called_missing_that_was_not_looked_for(self):
        root = self.project(["2026-11-01 | OF_THE_REPOSITORY | none"], ".git", "src")
        self.without_python()
        text = self.session_block(cwd=root / "src")
        self.assertNotIn("None recorded yet.", text)
        self.assertIn("top of the repository", text)
        (self.home / "decisions.md").write_text("2026-11-01 | FOR_ALL_PROJECTS | none\n", encoding="utf-8")
        text = self.session_block(cwd=root / "src")
        self.assertIn("FOR_ALL_PROJECTS", text)
        self.assertIn("top of the repository", text, "the other file must not hide that this one was not looked for")
        self.assertNotIn("top of the repository", self.session_block(cwd=root))

    def test_free_room_goes_to_the_decisions_that_their_share_left_out(self):
        def lines(count, name):
            return [f"2026-11-{i + 1:02d} | {name}_{i:02d} " + "word " * 43 + "LAST_WORD | none" for i in range(count)]
        project = self.project([*(line.replace("| ", "| [always] ", 1) for line in lines(16, "ALWAYS")),
                                "2026-12-01 | GENERAL | none"])
        text = self.session_block(cwd=project)
        self.assertEqual((text.count("LAST_WORD"), text.count("GENERAL")), (16, 1), text)
        self.assertNotIn("[cut:", text)
        self.assertNotIn("Not shown", text)
        (self.home / "decisions.md").write_text("\n".join(lines(12, "FOR_ALL")) + "\n", encoding="utf-8")
        text = self.session_block(cwd=self.project(["2026-12-01 | GENERAL | none"]))
        self.assertEqual((text.count("LAST_WORD"), text.count("GENERAL")), (12, 1), text)

    def test_a_decision_is_never_made_longer_by_shortening_it(self):
        lines = [f"2026-11-{i % 28 + 1:02d} | rule {i:03d} " + "word " * 46 + "| none" for i in range(120)]
        self.assertTrue(240 < len(lines[0]) < 270, len(lines[0]))
        self.assertNotIn("[cut:", self.session_block(cwd=self.project(lines)))

    def test_long_decisions_are_shortened_only_when_they_do_not_fit_whole(self):
        long_line = "2026-11-01 | WHOLE " + "word " * 180 + "LAST_WORD | none"
        self.assertIn("LAST_WORD", self.session_block(cwd=self.project([long_line])))
        text = self.session_block(cwd=self.project(self.LONG))
        shown = [line for line in text.splitlines() if line.startswith("- 2026-11-")]
        self.assertGreater(len(shown), 12, "shortening must make room for more decisions")
        self.assertRegex(shown[0], r"\[cut: whole text on line 120\]$")
        self.assertRegex(text, r"\d+ older")

    def start(self, root, session, **env):
        """The session-start text of one conversation in `root`."""
        saved, self.env = self.env, dict(self.env, **env)
        try:
            return self.session_block(stdin_data=json.dumps(
                {"hook_event_name": "SessionStart", "session_id": session, "cwd": str(root)}))
        finally:
            self.env = saved

    def test_outgrown_project_rules_ask_one_conversation_a_week_to_offer_a_cleanup(self):
        root = self.project(["2026-10-01 | RECENT_RULE | none"], ".git", "docs/more rules")
        (root / "CLAUDE.md").write_text("x" * 39_000 + "\nMore: @docs/more\\ rules/part.md.\n", encoding="utf-8")
        (root / "docs/more rules/part.md").write_text("y" * 1_500, encoding="utf-8")
        note = "PROJECT RULES HAVE OUTGROWN"
        self.assertNotIn(note, self.start(root, "off", CONDUCTOR_RULES_NOTICE="0"))
        text = self.start(root, "first")
        self.assertIn(note, text)
        self.assertRegex(text, r"loads 40,\d{3} characters of project rules in 2 file")
        self.assertIn("RECENT_RULE", text)
        self.assertNotIn(note, self.start(root, "second"))
        self.assertNotIn(note, self.start(root, "first"))  # nor the same conversation after a compaction
        self.assertNotIn(note, self.start(root / "docs", "in a subfolder"))
        [mark] = self.home.glob(".rules-notice-*")
        week_ago = time.time() - 8 * 24 * 3600
        os.utime(mark, (week_ago, week_ago))
        self.assertIn(note, self.start(root, "third"))

    def test_only_rules_that_every_conversation_loads_are_counted(self):
        root = self.project(["2026-10-01 | RULE | none"], ".git", ".claude/rules", "work")
        big = "z" * 30_000
        (root / "CLAUDE.md").write_text("x" * 20_000 + "\nNot loaded: `@big.md`\n```\n@big.md\n```\n", encoding="utf-8")
        for name in ("big.md", "AGENTS.md"):  # mentioned in code; not read beside a CLAUDE.md
            (root / name).write_text(big, encoding="utf-8")
        (root.parent / "CLAUDE.md").write_text(big, encoding="utf-8")  # above the repository
        part = root / ".claude/rules/part.md"
        part.write_text('---\npaths:\n  - "apps/**"\n---\n' + big, encoding="utf-8")
        note = "PROJECT RULES HAVE OUTGROWN"
        self.assertNotIn(note, self.start(root / "work", "one"))
        part.write_text("---\nname: part\n---\n" + big, encoding="utf-8")
        self.assertIn(note, self.start(root / "work", "two"))

    def test_many_decisions_out_of_view_ask_for_a_cleanup_too(self):
        root = self.project(["2026-10-01 | [always] ALWAYS_RULE | none", *self.LONG])
        (root / "AGENTS.md").write_text("small", encoding="utf-8")
        text = self.start(root, "one")
        self.assertIn("PROJECT RULES HAVE OUTGROWN THEIR USE: more than 20 project decisions", text)
        self.assertIn("ALWAYS_RULE", text)

    def test_strange_imports_neither_lose_the_decisions_nor_the_measure(self):
        always = [f"2026-10-01 | [always] ALWAYS_{i:02d} | none" for i in range(12)]
        root = self.project([*always, *self.LONG], ".git")
        for name, body in (("no such user", "Animate @~60fps and see @~nobody/rules.md\n" + "x" * 41_000),
                           ("many", "@a " * 60_000),
                           ("many different", " ".join(f"@part{i}.md" for i in range(20_000)))):
            with self.subTest(name):
                (root / "CLAUDE.md").write_text(body, encoding="utf-8")
                for mark in self.home.glob(".rules-notice-*"):
                    mark.unlink()
                text = self.start(root, "one")
                self.assertIn("PROJECT RULES HAVE OUTGROWN", text)
                self.assertEqual(text.count("[always] ALWAYS_"), 12)

    def test_project_comes_from_claude_project_dir_then_payload_cwd(self):
        first, second = Path(self.tmp.name) / "first", Path(self.tmp.name) / "second"
        for folder, marker in ((first, "FIRST_PROJECT"), (second, "SECOND_PROJECT")):
            (folder / ".conductor").mkdir(parents=True)
            (folder / ".conductor/decisions.md").write_text(f"2026-11-04 | {marker} | never\n", encoding="utf-8")
        text = self.session_block(cwd=second, project_env=first)
        self.assertIn("FIRST_PROJECT", text)
        self.assertNotIn("SECOND_PROJECT", text)
        self.assertIn("SECOND_PROJECT", self.session_block(cwd=second))

    def test_task_routing_replaces_unrelated_recency_preview(self):
        self.ledger.write_text("\n".join(f"2026-09-25 | old-{i} | " + "x" * 600 for i in range(7))
                               + "\n2026-09-25 | newest | NEWEST_RULE\n", encoding="utf-8")
        self.index.write_text("- 2026-09-24 [old](old.md) — archived rule\n", encoding="utf-8")
        text = self.payload()
        self.assertNotIn("NEWEST_RULE", text)
        self.assertIn("memory/recall.md", text)
        self.assertIn("task", text)
        self.assertIn(self.index.as_posix(), text)
        self.assertIn(self.ledger.as_posix(), text)

    def test_oversized_inbox_cannot_hide_recall_or_sources(self):
        self.ledger.write_text("2026-09-24 | earlier | PREVIOUS_RULE\n2026-09-25 | huge | " + "яə" * 4000,
                               encoding="utf-8")
        self.index.write_text("- 2026-09-24 [old](old.md) — old\n", encoding="utf-8")
        text = self.payload()
        self.assertNotIn("PREVIOUS_RULE", text)
        self.assertIn("memory/recall.md", text)
        self.assertIn(self.ledger.as_posix(), text)
        self.assertIn(self.index.as_posix(), text)

    def test_due_empty_and_unicode(self):
        # With no lessons the block carries only the owner-decisions part, never an empty
        # lessons section.
        for prepare in (lambda: None, lambda: (self.ledger.write_text("# inbox\n", encoding="utf-8"),
                                               self.index.write_text("# index\n", encoding="utf-8"))):
            prepare()
            text = self.payload()
            self.assertTrue(text.startswith("OWNER DECISIONS"), text[:60])
            self.assertNotIn("CONDUCTOR LESSONS", text)
        self.ledger.write_text("\n".join(f"2026-09-25 | урок-{i} | yaddaş ə сохранён" for i in range(13)), encoding="utf-8")
        text = self.payload()
        self.assertIn("DISTILL DUE", text)
        self.assertIn("13 entries", text)
        self.assertNotIn("урок-12", text)
        self.assertNotIn("yaddaş ə сохранён", text)

    def test_unindexed_store_still_delivers_recall_pointer(self):
        (self.store / "unindexed.md").write_text("# Python paths", encoding="utf-8")
        self.assertIn("memory/recall.md", self.payload())

    def test_global_only_install_ships_recall_without_claude_for_three_languages(self):
        isolated = Path(self.tmp.name) / "global home"
        isolated.mkdir()
        self.env.update(HOME=isolated.as_posix(), USERPROFILE=str(isolated),
                        GIT_CONFIG_GLOBAL=str(isolated / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
        for language in ("Russian", "English", "Azerbaijani"):
            with self.subTest(language=language):
                result = self.run_script(ROOT / "install-global.sh", "--language", language)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                cli = self.home / "memory/recall.py"
                self.assertTrue(cli.is_file(), "global-only installation has no recall tool")
                self.assertTrue((cli.parent / "corpus.py").is_file())
                self.assertTrue((cli.parent / "recall.md").is_file())
                rules = (isolated / ".codex/AGENTS.md").read_text(encoding="utf-8")
                self.assertIn(self.home.resolve().as_posix() + "/memory/recall.md", rules)
                self.assertIn("Answer in " + language, rules)
                self.ledger.write_text("2020-01-01 | Python | Check encoding", encoding="utf-8")
                recall = subprocess.run([sys.executable, "-B", str(cli), "--query", "Python"],
                                        env=self.env, capture_output=True, encoding="utf-8", timeout=15)
                self.assertEqual(recall.returncode, 0, recall.stdout + recall.stderr)
                self.assertEqual(len(json.loads(recall.stdout)["candidates"]), 1)

    def test_migration_preserves_bad_lines_and_orders_dated_before_undated(self):
        (self.store / "old.md").write_text("# UNDATED_RULE\n", encoding="utf-8")
        self.ledger.write_text("# inbox\n2026-09-25 | same | FIRST_RULE\n2026-09-25 | same | SECOND_RULE\nmalformed", encoding="utf-8")
        result = self.run_script(MIGRATE)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = self.index.read_text(encoding="utf-8")
        self.assertLess(text.index("2026-09-25"), text.index("undated"))
        self.assertIn("malformed", self.ledger.read_text(encoding="utf-8"))
        self.assertIn("FIRST_RULE", text)
        self.assertIn("SECOND_RULE", text)
        self.assertEqual(len(list(self.store.glob(".filed-*.inbox"))), 1)

    def test_cyrillic_trigger_files_under_a_readable_slug(self):
        # The shipped rules mandate Russian replies, so most captured triggers are Cyrillic;
        # an ASCII-only slug filed every one of them as DATE-lesson-N.md with an index entry
        # that named nothing. With a UTF-8 locale the trigger becomes the file name; without
        # one the ASCII fallback still produces a file and keeps the trigger inside it.
        self.ledger.write_text("2026-09-25 | Ошибка При Запуске миграции | RULE_RU\n", encoding="utf-8")
        probe = ("for c in C.UTF-8 C.utf8 en_US.UTF-8 en_US.utf8; do "
                 "[ \"$(printf 'й' | LC_ALL=$c sed -e 's/[^[:alnum:]]/-/g' 2>/dev/null)\" = 'й' ] && exit 0; done; exit 1")
        utf8 = subprocess.run([BASH, "-c", probe], env=self.env, capture_output=True).returncode == 0
        result = self.run_script(MIGRATE)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        filed = [f.name for f in self.store.glob("2026-09-25-*.md")]
        self.assertEqual(len(filed), 1, filed)
        index = self.index.read_text(encoding="utf-8")
        if utf8:
            # Lower-casing Cyrillic depends on the available sed/awk; the readable name does not.
            self.assertEqual(filed[0].lower(), "2026-09-25-ошибка-при-запуске-миграции.md")
            self.assertIn("[ошибка-при-запуске-миграции](2026-09-25-ошибка-при-запуске-миграции.md)", index.lower())
        else:
            self.assertEqual(filed, ["2026-09-25-lesson.md"])
        self.assertIn("RULE_RU", (self.store / filed[0]).read_text(encoding="utf-8"))

    def test_fail_open_hooks_survive_an_unset_home(self):
        # `set -u` turned an unset HOME into a fatal expansion before any fail-open trap.
        env = {k: v for k, v in self.env.items() if k not in ("HOME", "CONDUCTOR_HOME", "CONDUCTOR_LESSONS", "CLAUDE_CONFIG_DIR")}
        for hook in ("lessons-inject.sh", "user-prompt.sh"):
            with self.subTest(hook=hook):
                result = subprocess.run([BASH, str(ROOT / "runtime/hooks" / hook)], env=env, input="{}",
                                        capture_output=True, text=True, encoding="utf-8", timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("unbound variable", result.stderr)
                if result.stdout:
                    json.loads(result.stdout)

    def test_installer_without_language_does_not_wait_on_an_open_pipe(self):
        # The language menu read stdin even when it was a pipe nobody writes to, so an
        # installer started by an agent or a script hung until killed.
        hold = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.PIPE)
        # Reap the holder and close its pipe, or Python reports a still-running process and
        # an unclosed file when the test ends.
        self.addCleanup(hold.stdout.close)
        self.addCleanup(hold.wait)
        self.addCleanup(hold.kill)
        result = subprocess.run([BASH, str(ROOT / "install.sh"), "--skip-global-md", "--skip-companions"],
                                env=self.env, stdin=hold.stdout, capture_output=True, text=True,
                                encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.home / "reply-language").read_text(encoding="utf-8").strip(), "Russian")

    def test_per_message_reminder_carries_the_plain_language_rule(self):
        hook = ROOT / "runtime/hooks/user-prompt.sh"

        def reminder():
            result = subprocess.run([BASH, str(hook)], env=self.env, input="{}", capture_output=True,
                                    text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

        (self.home / "reply-language").write_text("Azerbaijani\n", encoding="utf-8")
        text = reminder()
        self.assertIn("Reply in Azerbaijani (unless an owner decision names another language), "
                      "in plain everyday words", text)
        self.assertIn("in the sentence where it first appears", text)
        self.assertIn("each sentence on its own line, short paragraphs, a list for parallel items or steps, the key point in bold", text)
        for typed in ("ru", "RU", "Ru"):  # as the first installers saved it
            (self.home / "reply-language").write_text(typed + "\n", encoding="utf-8")
            self.assertIn("Reply in Russian (", reminder())
        # Without a usable saved choice the reminder defers to the rules' language; it must
        # never invite the model to switch to the language of the prompt.
        (self.home / "reply-language").write_text("Rus$(touch x)\n", encoding="utf-8")
        self.assertIn("Reply in the language your rules set", reminder())
        (self.home / "reply-language").unlink()
        text = reminder()
        self.assertIn("Reply in the language your rules set", text)
        self.assertNotIn("user's language", text)

    def test_distill_reminder_repeats_at_most_hourly_per_session(self):
        self.ledger.write_text("\n".join(f"2026-09-25 | trigger {i} | rule {i}" for i in range(13)), encoding="utf-8")
        hook = ROOT / "runtime/hooks/user-prompt.sh"

        def text(session):
            result = subprocess.run([BASH, str(hook)], env=self.env, capture_output=True, text=True,
                                    encoding="utf-8", timeout=30,
                                    input=json.dumps({"session_id": session, "prompt": "ok"}))
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("DISTILL DUE", text("s-one"))
        self.assertNotIn("DISTILL DUE", text("s-one"), "repeated on the very next message")
        self.assertIn("DISTILL DUE", text("s-two"), "another session must still be told")
        stamp = self.home / ".distill-reminded-s-one"
        hour_ago = time.time() - 3700
        os.utime(stamp, (hour_ago, hour_ago))
        self.assertIn("DISTILL DUE", text("s-one"), "an hour later the reminder returns")

    def test_installed_memory_maintenance_needs_no_source_checkout(self):
        self.ledger.write_text("2026-09-25 | restored | SAVED_RULE\n", encoding="utf-8")
        result = self.run_script(ROOT / "install.sh", "--skip-global-md", "--skip-companions")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        utility = self.home / "memory/migrate-lessons.sh"
        self.assertTrue(utility.is_file(), "installed distillation has no maintenance utility")
        result = self.run_script(utility, "--ledger", self.ledger.as_posix())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SAVED_RULE", self.index.read_text(encoding="utf-8"))

    def test_repeated_migration_keeps_every_raw_batch(self):
        clock_bin = Path(self.tmp.name) / "clock-bin"
        clock_bin.mkdir()
        clock = clock_bin / "date"
        clock.write_text("#!/usr/bin/env bash\nprintf '20260925-000000\\n'\n", encoding="utf-8")
        clock.chmod(0o755)
        shell_bin = clock_bin.as_posix()
        if os.name == "nt":
            shell_bin = subprocess.check_output(["cygpath", "-u", str(clock_bin)], text=True).strip()
        for rule in ("FIRST_RAW_BATCH", "SECOND_RAW_BATCH"):
            self.ledger.write_text(f"2026-09-25 | same | {rule}\n", encoding="utf-8")
            result = subprocess.run([BASH, "-c", 'export PATH="$1:$PATH"; bash "$2"',
                                     "clock-fixture", shell_bin, str(MIGRATE)], env=self.env,
                                    capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        batches = [p.read_text(encoding="utf-8") for p in self.store.glob(".filed-*.inbox")]
        self.assertEqual(len(batches), 2, "same-second migration overwrote a raw batch")
        self.assertTrue(any("FIRST_RAW_BATCH" in text for text in batches))
        self.assertTrue(any("SECOND_RAW_BATCH" in text for text in batches))

    def test_missing_option_values_do_not_mutate_memory(self):
        self.ledger.write_bytes(b"2026-09-25 | fixture | KEEP\n")
        before = self.ledger.read_bytes()
        for flag in ("--ledger", "--store"):
            with self.subTest(flag=flag):
                result = self.run_script(MIGRATE, flag)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("needs a value", result.stderr)
                self.assertEqual(self.ledger.read_bytes(), before)
                self.assertEqual(list(self.store.iterdir()), [])

    def test_three_languages_install_and_render_current_digests(self):
        for language in ("Russian", "English", "Azerbaijani"):
            with self.subTest(language=language):
                installed = self.run_script(ROOT / "install.sh", "--language", language, "--skip-companions")
                self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
                self.assertIn("Answer in " + language, (self.config / "CLAUDE.md").read_text(encoding="utf-8"))
                self.assertEqual((self.home / "reply-language").read_text().strip(), language)
                for relative in ("adapters/core-body.md", "adapters/cursor/conductor-core.mdc",
                                 "adapters/antigravity/conductor-core.md"):
                    source = ROOT / relative
                    rendered = subprocess.run(
                        [BASH, "-c", '. "$1"; apply_reply_language "$2" "$3"', "language-fixture",
                         str(ROOT / "tools/reply-language.sh"), language, str(source)],
                        env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=15)
                    self.assertEqual(rendered.returncode, 0, rendered.stderr)
                    self.assertEqual(rendered.stdout, source.read_text(encoding="utf-8").replace(
                        "Answer in Russian", "Answer in " + language))
                    self.assertIn("Answer in " + language, rendered.stdout)


if __name__ == "__main__":
    unittest.main()
