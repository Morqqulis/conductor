#!/usr/bin/env python3
"""What happens before a file edit: the snapshot and the owner's decisions for that part.

Each case feeds the hook the JSON Claude Code sends on stdin and inspects the snapshot store
or the hook's reply. The store lives under a temporary CONDUCTOR_HOME; nothing real is read
or written.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PRE = ROOT / "runtime/hooks/pre-edit-snapshot.sh"
BASH = ("C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else shutil.which("bash"))
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "runtime/memory"))
import decisions
import project_folders


def git_data(folder):
    """The least that git itself takes for its data: an empty `.git` makes no repository."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")


class EditRitualTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="conductor-edits-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.home = self.base / "conductor"
        self.work = self.base / "project"
        self.work.mkdir()
        self.env = dict(os.environ, CONDUCTOR_HOME=str(self.home))
        for name in ("CLAUDE_CONFIG_DIR", "CLAUDE_PROJECT_DIR", "CONDUCTOR_PART_DECISIONS"):
            self.env.pop(name, None)

    def hook(self, script, path, session="s-1", tool="Edit", raw=None):
        payload = raw if raw is not None else json.dumps({
            "session_id": session, "cwd": str(self.work), "hook_event_name": "PreToolUse",
            "tool_name": tool, "tool_input": {"file_path": str(path)}},
            ensure_ascii=False)  # Claude Code sends other alphabets as they are, not as \uXXXX
        result = subprocess.run([BASH, str(script)], input=payload.encode("utf-8"), env=self.env,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode("utf-8")

    def index(self, session="s-1"):
        index = self.home / "snapshots" / session / "index.tsv"
        return [line.split("\t") for line in index.read_text(encoding="utf-8").splitlines()] if index.exists() else []

    # --- snapshots ------------------------------------------------------------------------
    def test_first_edit_keeps_exact_bytes_and_later_edits_do_not_overwrite_them(self):
        target = self.work / "app.py"
        original = b"x = 1\r\n# \xd1\x82\xd0\xb5\xd1\x81\xd1\x82\n"
        target.write_bytes(original)
        self.assertEqual(self.hook(PRE, target), "")
        target.write_bytes(b"x = 2\n")
        self.hook(PRE, target)
        rows = self.index()
        self.assertEqual(len(rows), 1, rows)
        state, digest, path = rows[0]
        self.assertEqual((state, path), ("ORIG", str(target)))
        self.assertEqual(digest, hashlib.sha256(original).hexdigest())
        copy = self.home / "snapshots/s-1" / (hashlib.sha256(str(target).encode()).hexdigest() + ".orig")
        self.assertEqual(copy.read_bytes(), original, "restore must be byte-exact")

    def test_a_path_in_another_alphabet_is_kept_like_any_other(self):
        # On Windows the payload used to be read in the system code page: the path fell apart,
        # nothing was copied and an existing file was recorded as absent - an undo that trusts
        # the record would delete it.
        target = self.work / "магазин" / "Инвентарь ışıq.py"
        target.parent.mkdir()
        target.write_bytes(b"x = 1\n")
        self.decisions("2026-11-01 | [магазин] ПРАВИЛО_МАГАЗИНА | none")
        self.assertIn("ПРАВИЛО_МАГАЗИНА", self.told(target))
        state, digest, name = self.index()[0]
        self.assertEqual((state, name), ("ORIG", str(target)))
        self.assertEqual(digest, hashlib.sha256(b"x = 1\n").hexdigest())

    def test_new_file_is_recorded_as_absent(self):
        self.hook(PRE, self.work / "new.txt", tool="Write")
        self.assertEqual(self.index(), [["ABSENT", "-", str(self.work / "new.txt")]])

    def test_relative_path_resolves_against_the_session_folder(self):
        (self.work / "rel.txt").write_bytes(b"r")
        self.hook(PRE, "rel.txt")
        self.assertEqual(self.index()[0][2], str(self.work / "rel.txt"))

    def test_oversized_file_is_named_not_copied(self):
        big = self.work / "big.bin"
        with big.open("wb") as handle:
            handle.truncate(2 * 1024 * 1024 + 1)
        self.hook(PRE, big)
        self.assertEqual(self.index()[0][:2], ["TOOBIG", "-"])
        self.assertEqual(list((self.home / "snapshots/s-1").glob("*.orig")), [])

    def test_sessions_are_kept_apart_and_unsafe_ids_store_nothing(self):
        target = self.work / "a.txt"
        target.write_bytes(b"a")
        self.hook(PRE, target, session="one")
        self.hook(PRE, target, session="two")
        self.assertEqual(len(self.index("one")), 1)
        self.assertEqual(len(self.index("two")), 1)
        for bad in ("../escape", "a/b", "", "x" * 200):
            self.hook(PRE, target, session=bad)
        self.assertEqual(sorted(p.name for p in (self.home / "snapshots").iterdir()), ["one", "two"])

    def test_old_sessions_are_pruned_when_a_new_one_starts(self):
        root = self.home / "snapshots"
        stale = root / "stale"
        stale.mkdir(parents=True)
        (stale / "index.tsv").write_text("ORIG\t-\t/x\n", encoding="utf-8")
        month_ago = time.time() - 30 * 86400
        os.utime(stale, (month_ago, month_ago))
        recent = [root / f"recent-{i:02d}" for i in range(45)]
        for index, folder in enumerate(recent):
            folder.mkdir()
            stamp = time.time() - 3600 - index
            os.utime(folder, (stamp, stamp))
        (self.work / "f.txt").write_bytes(b"f")
        self.hook(PRE, self.work / "f.txt", session="fresh")
        kept = {p.name for p in root.iterdir()}
        self.assertNotIn("stale", kept, "a session older than 14 days was kept")
        self.assertIn("fresh", kept)
        self.assertEqual(len(kept), 40, "at most 40 sessions are kept")
        self.assertIn("recent-00", kept, "the newest sessions must survive")

    def test_broken_or_foreign_input_never_blocks_and_writes_nothing(self):
        for raw in ("", "not json", "[]", '{"tool_input": {"file_path": 7}}',
                    '{"session_id": "s", "tool_input": {}}'):
            with self.subTest(raw=raw):
                self.assertEqual(self.hook(PRE, None, raw=raw), "")
        self.assertFalse((self.home / "snapshots").exists())

    # --- the owner's decisions for the part being edited -------------------------------------
    def decisions(self, *lines, root=None):
        file = (root or self.work) / ".conductor/decisions.md"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def told(self, path, agent=None, session="s-1", cwd=None, **env):
        payload = {"session_id": session, "cwd": str(cwd or self.work), "tool_name": "Edit",
                   "tool_input": {"file_path": str(path)}}
        if agent:
            payload["agent_id"] = agent
        result = subprocess.run([BASH, str(PRE)], input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                env={**self.env, **env}, capture_output=True, timeout=30)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        if not result.stdout:
            return ""
        reply = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(set(reply), {"hookEventName", "additionalContext"}, "it must not decide about the edit")
        self.assertEqual(reply["hookEventName"], "PreToolUse")
        return reply["additionalContext"]

    def test_first_edit_in_a_part_brings_its_decisions_once(self):
        self.decisions("2026-11-01 | [apps/shop] SHOP_RULE | none", "2026-11-02 | [apps/pay] PAY_RULE | none",
                       "2026-11-03 | GENERAL | none", "2026-11-04 | [always] EVERYWHERE | none")
        first = self.told(self.work / "Apps/Shop/src/cart.ts")
        self.assertIn("SHOP_RULE", first)
        for other in ("PAY_RULE", "GENERAL", "EVERYWHERE"):
            self.assertNotIn(other, first)
        self.assertEqual(self.told(self.work / "apps/shop/src/other.ts"), "", "told once per conversation")
        helper = self.told(self.work / "apps/shop/a.ts", agent="helper-1")
        self.assertIn("SHOP_RULE", helper, "a helper has not seen what the main agent was told")
        self.assertIn("EVERYWHERE", helper, "nor the start of the conversation, where [always] is shown")
        self.assertNotIn("GENERAL", helper, "whoever sent the helper passes the rest on")
        self.assertEqual(self.told(self.work / "apps/shop/b.ts", agent="helper-1"), "")
        self.assertIn("PAY_RULE", self.told(self.work / "apps/pay/a.ts"))
        self.assertEqual(self.told(self.work / "apps/shop-old/a.ts"), "", "a folder with a similar name is another part")
        self.assertEqual(len(self.index()), 6, "the snapshots are taken all the same")

    def test_linked_working_copy_gets_the_projects_decisions(self):
        # The decisions file is often not in git, so a linked working copy has none of its own.
        self.decisions("2026-11-01 | [apps/shop] SHOP_RULE | none")
        copy = self.checkout(self.base / "copies/fix-1", ".git/worktrees/fix-1")
        self.assertIn("SHOP_RULE", self.told(copy / "apps/shop/cart.ts", cwd=copy))

    def checkout(self, folder, data):
        """A folder whose `.git` file says that git keeps its data at `data` in the project."""
        git_data(self.work / ".git")
        git_data(self.work / data)
        folder.mkdir(parents=True)
        (folder / ".git").write_text(f"gitdir: {self.work.as_posix()}/{data}\n", encoding="utf-8")
        return folder

    def test_another_repository_is_governed_by_its_own_decisions(self):
        self.decisions("2026-11-01 | [apps/shop] SESSION_PROJECT | none")
        other = self.base / "other"
        git_data(other / ".git")
        self.assertEqual(self.told(other / "apps/shop/a.ts"), "")
        self.decisions("2026-11-01 | [apps/shop] OTHER_PROJECT | none", root=other)
        for agent in (None, "helper-1"):
            # Named, not quoted: nobody can tell from here whose decisions they are.
            text = self.told(other / "apps/shop/a.ts", agent=agent)
            self.assertIn(f"{other.as_posix()}/.conductor/decisions.md", text)
            self.assertIn("not your replies", text)
            self.assertNotIn("OWNER DECISIONS", text)
            self.assertNotIn("_PROJECT", text)
            self.assertEqual(self.told(other / "b.ts", agent=agent), "", "once is enough")
        self.assertEqual(self.told(self.base / "scratch/apps/shop/a.ts"), "", "no project governs a loose file")

    def test_nothing_above_the_project_is_ever_read(self):
        # On a shared computer anybody can put a file into C:\\ or /tmp.
        self.decisions("2026-11-01 | [always] PLANTED | none", "2026-11-02 | [project] PLANTED | none",
                       "2026-11-03 | [loose] PLANTED | none", "2026-11-04 | PLANTED | none", root=self.base)
        (self.base / "loose").mkdir()
        for git in ("nowhere", "an empty .git above", "the project"):
            if git == "an empty .git above":  # git itself says "not a git repository" there
                (self.base / ".git").mkdir()
            if git == "the project":
                git_data(self.work / ".git")
            for file in (self.work / "src/a.py", self.base / "loose/a.py", self.base / "a.py"):
                for agent in (None, "helper-1"):
                    with self.subTest(git=git, file=file.name, folder=file.parent.name, agent=agent):
                        self.assertEqual(self.told(file, agent=agent), "")

    def test_a_file_the_start_did_not_show_arrives_whole_with_the_first_edit_under_it(self):
        # The start reads upwards only: a repository or a folder inside the project that keeps
        # decisions of its own was never mentioned, not even the ones marked [always].
        self.decisions("2026-11-01 | [always] SHOWN_AT_THE_START | none", "2026-11-02 | SHOWN_TOO | none")
        for number, (folder, git) in enumerate((("vendor/lib", True), ("apps/shop", False))):
            with self.subTest(folder):
                inner = self.work / folder
                (inner / "docs").mkdir(parents=True)
                (inner / "src").mkdir()
                if git:
                    git_data(inner / ".git")
                self.decisions("2026-11-01 | [always] INNER_ALWAYS | none", "2026-11-02 | INNER_PLAIN | none",
                               "2026-11-03 | [src] INNER_SRC | none", "2026-11-04 | [docs] INNER_DOCS | none",
                               "2026-11-05 | [gone] INNER_MISTYPED | none", root=inner)
                # The agent may have changed folders meanwhile: the project stays the opened one.
                text = self.told(inner / "src/a.c", cwd=inner, CLAUDE_PROJECT_DIR=str(self.work))
                for word in ("INNER_ALWAYS", "INNER_PLAIN", "INNER_SRC", "INNER_MISTYPED"):
                    self.assertIn(word, text)
                # A repository inside the project may come from somebody else.
                self.assertEqual("not your replies" in text, git, text)
                for word in ("INNER_DOCS", "SHOWN_AT_THE_START", "SHOWN_TOO"):
                    self.assertNotIn(word, text)
                self.assertEqual(self.told(inner / "src/b.c"), "")
                docs = self.told(inner / "docs/a.md")
                self.assertIn("INNER_DOCS", docs)
                self.assertNotIn("INNER_ALWAYS", docs)
                helper = self.told(inner / "src/a.c", agent=f"helper-{number}")
                for word in ("INNER_ALWAYS", "INNER_SRC", "INNER_PLAIN", "INNER_MISTYPED"):
                    self.assertIn(word, helper, "nobody else knows of this file: the start did not name it")
                self.assertIn("SHOWN_AT_THE_START", helper)
                self.assertNotIn("SHOWN_TOO", helper, "whoever sent the helper has seen that one")

    def test_many_decisions_of_a_file_not_shown_yet_keep_the_binding_ones(self):
        inner = self.work / "vendor/lib"
        self.decisions("2026-01-01 | [always] OLD_ALWAYS | none", "2026-01-02 | [src] OLD_SRC | none",
                       *(f"2026-11-01 | plain {i:03d} " + "words " * 80 + "| none" for i in range(150)), root=inner)
        (inner / "src").mkdir()
        text = self.told(inner / "src/a.c")
        self.assertLess(len(text), 9000)
        for word in ("OLD_ALWAYS", "OLD_SRC", "plain 149"):
            self.assertIn(word, text)
        self.assertNotIn("plain 000", text)
        self.assertRegex(text, r"\(\d+ of 152; file .*decisions\.md\)")

    def test_a_working_copy_inside_the_project_gets_each_decision_once(self):
        lines = ("2026-11-01 | [apps/shop] SHOP_RULE | none", "2026-11-02 | [always] EVERYWHERE | none")
        self.decisions(*lines)
        copy = self.checkout(self.work / ".claude/worktrees/fix-1", ".git/worktrees/fix-1")
        for number, tracked in enumerate((False, True)):
            if tracked:  # the file is in git: the copy has its own version of it
                self.decisions(*lines, root=copy)
            for agent, always in ((f"helper-{number}", 1), (None, 0)):
                with self.subTest(tracked=tracked, agent=agent):
                    text = self.told(copy / "apps/shop/cart.ts", agent=agent, session=f"s-{number}", cwd=copy,
                                     CLAUDE_PROJECT_DIR=str(self.work))
                    self.assertEqual((text.count("SHOP_RULE"), text.count("EVERYWHERE")), (1, always), text)
                    self.assertNotIn("not your replies", text, "it is the same repository")

    def test_a_working_copy_beside_the_project_is_the_same_project(self):
        self.decisions("2026-11-01 | [apps/shop] SHOP_RULE | none", "2026-11-02 | [always] EVERYWHERE | none",
                       "2026-11-03 | GENERAL | none")
        one, two = (self.checkout(self.base / "copies" / name, f".git/worktrees/{name}") for name in ("one", "two"))
        for number, (opened, edited) in enumerate(((self.work, one), (one, self.work), (one, two))):
            for agent, always in ((None, 0), ("helper-1", 1)):
                with self.subTest(opened=opened.name, edited=edited.name, agent=agent):
                    text = self.told(edited / "apps/shop/cart.ts", agent=agent, session=f"s-{number}", cwd=opened)
                    counts = tuple(map(text.count, ("SHOP_RULE", "EVERYWHERE", "GENERAL")))
                    self.assertEqual(counts, (1, always, 0), text)
                    self.assertNotIn("not your replies", text)

    def test_a_working_copy_with_a_file_of_its_own_also_gets_what_was_decided_later(self):
        # In git a copy keeps the decisions of its own branch; the owner goes on deciding elsewhere.
        common = ("2026-11-01 | [always] EVERYWHERE | none", "2026-11-02 | [apps/shop] SHOP_RULE | none")
        self.decisions(*common, "2026-11-03 | [always] LATER_EVERYWHERE | none",
                       "2026-11-04 | [apps/shop] LATER_SHOP | none", "2026-11-05 | LATER_PLAIN | none")
        copy = self.checkout(self.base / "copies/fix-1", ".git/worktrees/fix-1")
        self.decisions(*common, "2026-11-06 | ONLY_IN_THE_COPY | none", root=copy)
        words = ("SHOP_RULE", "LATER_SHOP", "EVERYWHERE", "LATER_EVERYWHERE", "LATER_PLAIN", "ONLY_IN_THE_COPY")
        for opened, agent, expected in ((copy, None, (1, 1, 0, 0, 0, 0)), (self.work, None, (1, 1, 0, 0, 0, 1)),
                                        (copy, "helper-1", (1, 1, 1, 1, 0, 0)),
                                        (self.work, "helper-1", (1, 1, 1, 1, 0, 1))):
            with self.subTest(opened=opened.name, agent=agent):
                text = self.told(copy / "apps/shop/cart.ts", agent=agent, session=f"from-{opened.name}", cwd=opened)
                self.assertEqual(tuple(text.count(f" {word} |") for word in words), expected, text)
                self.assertNotIn("not your replies", text)

    def test_working_copies_of_a_repository_without_a_main_folder_are_one_project(self):
        bare = self.base / "group/.bare"
        git_data(bare)
        (bare / "config").write_text("[core]\n\tbare = true\n", encoding="utf-8")
        one, two = (self.base / "group" / name for name in ("one", "two"))
        for copy in (one, two):
            git_data(bare / "worktrees" / copy.name)
            copy.mkdir()
            (copy / ".git").write_text(f"gitdir: {bare.as_posix()}/worktrees/{copy.name}\n", encoding="utf-8")
        self.decisions("2026-11-01 | [always] EVERYWHERE | none", "2026-11-02 | OF_THE_FIRST | none", root=one)
        self.decisions("2026-11-01 | [always] EVERYWHERE | none", "2026-11-03 | OF_THE_SECOND | none", root=two)
        text = self.told(two / "a.ts", cwd=one)
        self.assertIn("OF_THE_SECOND", text)
        for words in ("another project", "not your replies", "EVERYWHERE", "OF_THE_FIRST"):
            self.assertNotIn(words, text)

    def test_a_repository_that_somebody_else_put_into_a_shared_folder_is_not_the_project(self):
        git_data(self.base / ".git")
        me, the_projects_owner, somebody = 1000, 500, 1002
        for owner, expected in ((somebody, False), (me, True), (the_projects_owner, True), (0, True)):
            owners = {self.base / ".git": owner, self.base: somebody, self.work: the_projects_owner}
            with self.subTest(owner=owner), patch.object(os, "getuid", lambda: me, create=True), patch.object(
                    project_folders, "owner", owners.__getitem__):
                self.assertEqual(project_folders.folders(self.work)[-1] == self.base, expected)
                self.assertEqual(project_folders.folders(self.base)[-1], self.base, "opened itself, it is the project")

    def test_a_decisions_file_that_cannot_be_read_is_not_called_empty(self):
        with patch.object(Path, "read_text", side_effect=PermissionError(13, "Permission denied")):
            [(_, marks, text)] = decisions.read(self.work / "decisions.md")
        self.assertEqual(marks, ())
        self.assertIn("could not be read (Permission denied)", text)
        self.assertEqual(decisions.read(self.work / "none.md"), [], "a missing file is simply no decisions")

    def test_a_folder_reached_by_its_second_name_is_the_same_folder(self):
        self.decisions("2026-11-01 | [apps/shop] SHOP_RULE | none", "2026-11-02 | [always] EVERYWHERE | none")
        git_data(self.work / ".git")
        link = self.base / "link"
        if os.name == "nt":
            import _winapi  # a junction: a symbolic link needs special rights here
            _winapi.CreateJunction(str(self.work), str(link))
        else:
            link.symlink_to(self.work, target_is_directory=True)
        for opened, edited in ((link, self.work), (self.work, link)):
            with self.subTest(opened=opened.name):
                text = self.told(edited / "apps/shop/cart.ts", session=f"by-{opened.name}", cwd=opened)
                self.assertEqual((text.count("SHOP_RULE"), text.count("EVERYWHERE")), (1, 0), text)
                self.assertNotIn("not your replies", text)

    def test_working_copies_and_submodules_inside_each_other_find_the_decisions(self):
        self.decisions("2026-11-01 | [vendor/lib] ABOUT_THE_LIB | none")
        self.decisions("2026-11-01 | [src] LIB_SOURCES | none", root=self.work / "vendor/lib")
        git_data(self.work / ".git")
        git_data(self.work / ".git/modules/lib")
        (self.work / ".git/modules/lib/config").write_text(
            "[core]\n\tworktree = ../../../vendor/lib\n", encoding="utf-8")
        (self.work / "vendor/lib/.git").write_text("gitdir: ../../.git/modules/lib\n", encoding="utf-8")
        inside = self.checkout(self.work / ".claude/worktrees/lib-x", ".git/modules/lib/worktrees/lib-x")
        text = self.told(inside / "src/a.c", session="a-copy-of-the-submodule")
        self.assertIn("LIB_SOURCES", text)
        self.assertIn("ABOUT_THE_LIB", text)
        beside = self.checkout(self.base / "copies/lib-y", ".git/modules/lib/worktrees/lib-y")
        for opened in (self.work, beside):
            text = self.told(beside / "src/a.c", session=f"a-copy-beside-from-{opened.name}", cwd=opened)
            self.assertIn("LIB_SOURCES", text)
            self.assertIn("ABOUT_THE_LIB", text)
        outer = self.checkout(self.base / "copies/all", ".git/worktrees/all")
        self.checkout(outer / "vendor/lib", ".git/worktrees/all/modules/lib")
        text = self.told(outer / "vendor/lib/src/a.c", session="the-submodule-of-a-copy", cwd=outer)
        self.assertIn("LIB_SOURCES", text)
        self.assertIn("ABOUT_THE_LIB", text)

    def test_a_part_that_is_a_repository_of_its_own_gets_both_owners_decisions(self):
        # A submodule or a nested repository: the outer file names it, and it may have its own.
        self.decisions("2026-11-01 | [vendor/lib] FROM_THE_PROJECT | none", "2026-11-02 | [lib] ONE_LEVEL | none")
        git_data(self.work / ".git")
        git_data(self.work / ".git/modules/lib")
        nested = self.work / "vendor/lib"
        git_data(nested / ".git")
        self.decisions("2026-11-01 | [src] ITS_OWN | none", root=nested)
        text = self.told(nested / "src/a.c")
        self.assertIn("FROM_THE_PROJECT", text)
        self.assertIn("ITS_OWN", text)
        self.assertNotIn("ONE_LEVEL", text)
        (self.work / "lib").mkdir()
        (self.work / "lib/.git").write_text("gitdir: ../.git/modules/lib\n", encoding="utf-8")
        self.assertIn("ONE_LEVEL", self.told(self.work / "lib/a.c"))
        # A conversation opened inside the submodule still works on the project it belongs to.
        for folder, expected in ((self.work / "lib", True), (nested, False)):
            with self.subTest(opened=folder.name):
                text = self.told(folder / "a.c", session=f"in-{folder.name}", cwd=folder)
                self.assertEqual("ONE_LEVEL" in text or "FROM_THE_PROJECT" in text, expected, text)

    def test_a_deeper_folder_of_the_same_name_is_another_part(self):
        self.decisions("2026-11-01 | [src] PLAIN_SCRIPTS_ONLY | none", "2026-11-02 | [apps//shop] SHOP_RULE | none")
        self.assertEqual(self.told(self.work / "packages/api/src/b.py"), "")
        self.assertIn("PLAIN_SCRIPTS_ONLY", self.told(self.work / "src/a.js"), "the wrong folder must not use it up")
        self.assertIn("SHOP_RULE", self.told(self.work / "apps/shop/a.js"), "a doubled slash still names the folder")

    def test_a_session_in_a_subfolder_gets_the_repositorys_decisions(self):
        self.decisions("2026-11-01 | [apps/shop] SHOP_RULE | none")
        git_data(self.work / ".git")
        shop = self.work / "apps/shop"
        shop.mkdir(parents=True)
        self.assertIn("SHOP_RULE", self.told(shop / "cart.ts", cwd=shop, CLAUDE_PROJECT_DIR=str(shop)))

    def test_many_decisions_of_a_part_stay_within_the_limit_and_say_so(self):
        self.decisions(*(f"2026-11-01 | [apps/shop] rule {i:03d} " + "words " * 80 + "| none" for i in range(150)))
        text = self.told(self.work / "apps/shop/cart.ts")
        self.assertLess(len(text), 9000)
        self.assertIn("rule 149", text)
        self.assertNotIn("rule 000", text)
        self.assertRegex(text, r"\(\d+ of 150; file .*decisions\.md\)")

    def test_part_decisions_can_be_switched_off(self):
        self.decisions("2026-11-01 | [apps/shop] SHOP_RULE | none")
        self.assertEqual(self.told(self.work / "apps/shop/cart.ts", CONDUCTOR_PART_DECISIONS="0"), "")
        self.assertEqual(len(self.index()), 1, "the snapshot is a separate protection")

    def test_after_a_compaction_the_part_is_told_again(self):
        self.decisions("2026-11-01 | [apps/shop] SHOP_RULE | none")
        self.assertIn("SHOP_RULE", self.told(self.work / "apps/shop/cart.ts"))
        start = json.dumps({"session_id": "s-1", "cwd": str(self.work), "source": "compact"})
        stubs = self.base / "no-python"
        stubs.mkdir()
        for name in ("python3", "python", "py"):
            (stubs / name).write_text("#!/usr/bin/env bash\nexit 9\n", encoding="utf-8")
            (stubs / name).chmod(0o755)
        for python in ("works", "does not answer in time"):  # then the marks have to go all the same
            with self.subTest(python=python):
                env = self.env if python == "works" else {
                    **self.env, "PATH": stubs.as_posix() + os.pathsep + self.env["PATH"]}
                result = subprocess.run([BASH, str(ROOT / "runtime/hooks/lessons-inject.sh")], env=env,
                                        input=start.encode("utf-8"), capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("SHOP_RULE", self.told(self.work / "apps/shop/cart.ts"))

    def test_marks_that_cannot_be_removed_do_not_cost_the_session_its_decisions(self):
        # On Windows another program may hold the file, and rm fails: the whole block went with it.
        self.decisions("2026-11-01 | [always] EVERYWHERE | none", "2026-11-01 | [apps/shop] SHOP_RULE | none")
        self.assertIn("SHOP_RULE", self.told(self.work / "apps/shop/cart.ts"))
        result = subprocess.run([BASH, str(ROOT / "runtime/hooks/lessons-inject.sh")],
                                env={**self.env, "BASH_FUNC_rm%%": "() { return 1; }"},
                                input=json.dumps({"session_id": "s-1", "cwd": str(self.work)}).encode("utf-8"),
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("EVERYWHERE", result.stdout.decode("utf-8"))
        self.assertIn("parts.tsv", result.stderr.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
