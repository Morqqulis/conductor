"""Managed update flow with real files, including personal data and changed source."""
import base64
import importlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'runtime/updater'))


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / 'runtime/updater/installation.py').is_file(), 'update installation API absent')
        self.api = importlib.import_module('installation')
        self.temp = tempfile.TemporaryDirectory(prefix='conductor-install-update-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        for folder in ('runtime', 'tools', 'adapters', 'deploy'):
            shutil.copytree(ROOT / folder, self.source / folder, ignore=shutil.ignore_patterns('__pycache__'))
        self.paths = self.api.Paths(self.root / 'config Ж', self.root / 'profile')
        self.paths.runtime.mkdir(parents=True)

    def install(self, scopes, language='Russian'):
        self.paths.target('language').write_text(language + '\n', encoding='utf-8')
        payload = self.api.payload(self.source, self.paths, scopes, language)
        for key, (data, mode) in payload.items():
            if key.startswith('launcher'):
                continue  # Registration delivers commands, not the preceding shell installer.
            self.api.write(self.paths.target(key), data, mode)
        if 'claude' in scopes:
            result = subprocess.run([sys.executable, '-B', str(self.source / 'tools/settings-json.py'),
                                     'install-hooks', '--file', str(self.paths.target('settings')),
                                     '--conductor-dir', self.paths.runtime.as_posix()], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.api.register(self.paths, self.source, scopes)

    def test_update_preserves_private_files_language_and_foreign_settings(self):
        self.install(['claude', 'values', 'global'], 'Azerbaijani')
        private = self.paths.runtime / 'lessons.md'
        private.write_bytes(b'personal experience')
        settings = json.loads(self.paths.target('settings').read_bytes())
        settings['model'] = 'personal-choice'
        settings['hooks']['OtherEvent'] = [{'hooks': [{'type': 'command', 'command': 'personal-tool'}]}]
        self.paths.target('settings').write_text(json.dumps(settings), encoding='utf-8')
        core = self.source / 'runtime/core.md'
        self.assertIn(b'## IRON LAWS', core.read_bytes())
        core.write_bytes(core.read_bytes().replace(b'## IRON LAWS', b'## IRON LAWS (updated)'))
        changes = self.api.prepare(self.paths, self.source, 'a' * 40)
        self.assertNotIn('settings', changes)  # Already correct hooks: preserve JSON byte-for-byte.
        backup = self.api.apply_update(self.paths, changes)
        self.assertIn(b'IRON LAWS (updated)', self.paths.target('runtime/core.md').read_bytes())
        self.assertEqual(private.read_bytes(), b'personal experience')
        self.assertIn(b'Answer in Azerbaijani', self.paths.target('codex').read_bytes())
        self.assertEqual(json.loads(self.paths.target('settings').read_bytes()), settings)
        self.api.rollback(self.paths, backup)
        self.assertNotIn(b'IRON LAWS (updated)', self.paths.target('runtime/core.md').read_bytes())

    def test_update_rerenders_hook_registration_whose_shape_changed(self):
        # A release that changes the registration shape (here: a new SessionStart source)
        # used to fail every update: prepare() kept the old settings and verify() audited
        # them with the new module, so the update always rolled back.
        self.install(['claude', 'values', 'global'])
        settings = json.loads(self.paths.target('settings').read_bytes())
        settings['hooks']['OtherEvent'] = [{'hooks': [{'type': 'command', 'command': 'personal-tool'}]}]
        self.paths.target('settings').write_text(json.dumps(settings), encoding='utf-8')
        helper = self.source / 'tools/settings-json.py'
        text = helper.read_text(encoding='utf-8')
        old = 'SESSION_MATCHER = "startup|resume|clear|compact|fork"'
        self.assertIn(old, text)
        helper.write_text(text.replace(old, 'SESSION_MATCHER = "startup|resume|clear|compact|fork|future"'),
                          encoding='utf-8')
        changes = self.api.prepare(self.paths, self.source, 'a' * 40)
        self.assertIn('settings', changes)
        self.api.apply_update(self.paths, changes)
        updated = json.loads(self.paths.target('settings').read_bytes())
        self.assertEqual(updated['hooks']['SessionStart'][0]['matcher'], 'startup|resume|clear|compact|fork|future')
        self.assertEqual(updated['hooks']['OtherEvent'], settings['hooks']['OtherEvent'])

    def test_manual_rules_edit_refuses_without_any_write(self):
        self.install(['global'])
        target = self.paths.target('codex')
        target.write_bytes(target.read_bytes() + b'\nMy personal rule\n')
        before = target.read_bytes()
        with self.assertRaisesRegex(ValueError, 'modified.*codex'):
            self.api.prepare(self.paths, self.source, 'b' * 40)
        self.assertEqual(target.read_bytes(), before)

    @unittest.skipUnless(os.name == 'nt', 'Windows Git Bash vs WSL lookup')
    def test_windows_verification_uses_git_bash_when_path_bash_is_unusable(self):
        self.install(['claude'])
        launcher = self.root / 'other-bin'
        launcher.mkdir()
        (launcher / 'bash.cmd').write_text('@exit /b 73\r\n')
        with patch.dict(os.environ, PATH=str(launcher) + os.pathsep + os.environ['PATH']):
            failure = None
            try:
                self.api.verify(self.paths)
            except ValueError as exc:
                failure = str(exc)
            self.assertIsNone(failure, failure)

    def test_edit_between_preflight_and_apply_is_not_overwritten(self):
        self.install(['global'])
        target = self.paths.target('codex')
        changes = self.api.prepare(self.paths, self.source, 'b' * 40)
        target.write_bytes(target.read_bytes() + b'\nlater personal rule')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.api.apply_update(self.paths, changes)
        self.assertTrue(target.read_bytes().endswith(b'later personal rule'))

    def test_global_only_update_does_not_install_claude_or_overwrite_values(self):
        self.install(['global'], 'English')
        self.paths.target('claude-values').write_bytes(b'my own values')
        changes = self.api.prepare(self.paths, self.source, 'c' * 40)
        self.api.apply_update(self.paths, changes)
        self.assertFalse(self.paths.target('runtime/core.md').exists())
        self.assertFalse(self.paths.target('settings').exists())
        self.assertEqual(self.paths.target('claude-values').read_bytes(), b'my own values')

    def test_registration_merges_components_and_keeps_existing_records(self):
        self.install(['claude', 'values'])
        self.install(['global'])
        state = self.api.load_state(self.paths)
        self.assertEqual(state['scopes'], ['claude', 'global', 'values'])
        self.assertIn('runtime/core.md', state['files'])
        self.assertIn('codex', state['files'])

    def link(self, name, target):
        """A folder that leads elsewhere; Windows lets everybody make only a junction."""
        target.mkdir(parents=True, exist_ok=True)
        name.parent.mkdir(parents=True, exist_ok=True)
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(target), str(name))
        else:
            name.symlink_to(target, target_is_directory=True)

    def test_the_reviewer_is_installed_where_claude_code_looks_for_agents(self):
        self.install(['global'])
        reviewer = self.paths.config / 'agents/conductor-reviewer.md'
        self.assertFalse(reviewer.exists(), 'without Claude Code nobody would read it')
        self.install(['claude'])
        source = self.source / 'runtime/snippets/reviewer.md'
        self.assertEqual(reviewer.read_bytes(), source.read_bytes())
        head = reviewer.read_text(encoding='utf-8').split('---')[1]
        self.assertIn('\nname: conductor-reviewer\n', head)
        self.assertIn('\ntools: Bash, Read, Grep, Glob, Write\n', head, 'without the line it gets every tool and service')
        source.write_bytes(source.read_bytes() + b'One more rule.\n')
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'a' * 40))
        self.assertEqual(reviewer.read_bytes(), source.read_bytes())
        reviewer.write_bytes(b'mine')
        with self.assertRaisesRegex(ValueError, 'locally modified managed file: reviewer .*conductor-reviewer.md'):
            self.api.prepare(self.paths, self.source, 'b' * 40)
        self.assertEqual(reviewer.read_bytes(), b'mine')

    def test_an_agents_folder_kept_elsewhere_stops_nothing_and_is_not_written_to(self):
        elsewhere, agents = self.root / 'my own files', self.paths.config / 'agents'
        self.link(agents, elsewhere)
        self.install(['claude', 'values'])
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'a' * 40))
        self.assertEqual(list(elsewhere.iterdir()), [])
        agents.rmdir() if os.name == 'nt' else agents.unlink()  # the link itself
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'b' * 40))
        self.assertTrue((agents / 'conductor-reviewer.md').is_file())
        moved = self.root / 'moved'  # and the other way round: moved away and linked afterwards
        agents.rename(moved)
        self.link(agents, moved)
        before = (moved / 'conductor-reviewer.md').read_bytes()
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'c' * 40))
        self.assertEqual((moved / 'conductor-reviewer.md').read_bytes(), before)
        self.assertNotIn('reviewer', self.api.load_state(self.paths)['files'])

    def test_the_way_back_to_a_version_without_the_reviewer_is_open(self):
        self.install(['claude'])
        (self.source / 'runtime/snippets/reviewer.md').unlink()  # `conductor update --ref` of an earlier version
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'a' * 40))
        self.assertFalse(self.paths.target('reviewer').exists())
        self.assertNotIn('reviewer', json.loads(self.paths.target('state').read_bytes())['files'],
                         'the earlier version does not read a record with a key it does not know')

    def test_the_way_back_leaves_no_connection_to_a_script_the_older_release_lacks(self):
        """Such a connection fails at every edit and command, and the older release's own uninstall, which
        does not know the name, leaves it in the settings for good."""
        self.install(['claude'])
        mine = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'personal-tool'}]}
        settings = json.loads(self.paths.target('settings').read_bytes())
        settings['hooks']['PreToolUse'].append(mine)
        self.paths.target('settings').write_text(json.dumps(settings), encoding='utf-8')
        helper = self.source / 'tools/settings-json.py'  # what `--ref v2.2.0` brings
        text = helper.read_text(encoding='utf-8')
        for line in ('    r"hooks/(?:pre-edit-snapshot|post-edit-check|commit-guard)\\.sh|"\n',
                     '    add("PreToolUse", {"matcher": EDIT_MATCHER, "hooks": [cmd("pre-edit-snapshot.sh")]})\n',
                     '    add("PreToolUse", {"matcher": GUARD_MATCHER, "hooks": [cmd("commit-guard.sh")]})\n',
                     '        ("PreToolUse", {"matcher": EDIT_MATCHER, "hooks": [cmd("pre-edit-snapshot.sh")]}, True),\n',
                     '        ("PreToolUse", {"matcher": GUARD_MATCHER, "hooks": [cmd("commit-guard.sh")]}, True),\n'):
            self.assertIn(line, text)
            text = text.replace(line, '')
        helper.write_text(text, encoding='utf-8')
        for name in ('pre-edit-snapshot.sh', 'commit-guard.sh'):
            (self.source / 'runtime/hooks' / name).unlink()
        setup = importlib.import_module('deployment')
        for way, go in {
                'conductor update': lambda: self.api.apply_update(
                    self.paths, self.api.prepare(self.paths, self.source, 'a' * 40)),
                'conductor install': lambda: setup.apply_install(self.paths, setup.prepare_install(
                    self.paths, self.source, ['claude'], 'Russian', True, 'a' * 40), ['claude'])}.items():
            with self.subTest(way=way):
                backup = go()
                hooks = json.loads(self.paths.target('settings').read_bytes())['hooks']
                self.assertEqual(hooks['PreToolUse'], [mine])
                self.assertEqual({**hooks, 'PreToolUse': 0}, {**settings['hooks'], 'PreToolUse': 0}, 'the rest stays')
                self.api.rollback(self.paths, backup)
                self.assertEqual(json.loads(self.paths.target('settings').read_bytes()), settings)

    def test_the_commit_guard_follows_the_release_both_ways(self):
        """Releases before 2026-12-22 connected it to Bash alone. An update connects PowerShell too; the way
        back leaves one connection, in the shape the older release checks for."""
        self.install(['claude'])
        path, helper = self.paths.target('settings'), self.source / 'tools/settings-json.py'
        now, before = 'Bash|PowerShell', 'Bash'

        def guards():
            return [entry['matcher'] for entry in json.loads(path.read_bytes())['hooks']['PreToolUse']
                    if 'commit-guard.sh' in json.dumps(entry)]

        self.assertEqual(guards(), [now])
        text = helper.read_text(encoding='utf-8')
        older = text.replace(f'GUARD_MATCHER = "{now}"', f'GUARD_MATCHER = "{before}"')
        self.assertNotEqual(older, text)
        for number, (source, expected) in enumerate(((older, before), (text, now))):
            helper.write_text(source, encoding='utf-8')
            self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'ab'[number] * 40))
            self.assertEqual(guards(), [expected])

    def test_a_deleted_reviewer_stays_away_until_the_installer_runs_again(self):
        # Deleting the file is the way to do without it; every later update refused to go on.
        self.install(['claude'])
        reviewer = self.paths.target('reviewer')
        reviewer.unlink()
        source = self.source / 'runtime/snippets/reviewer.md'
        for number, revision in enumerate('ab'):
            source.write_bytes(source.read_bytes() + b'One more rule.\n')
            self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, revision * 40))
            self.assertFalse(reviewer.exists(), f'update {number + 1} brought it back')
            self.assertIsNone(self.api.incomplete(self.paths, self.api.load_state(self.paths)))
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'c' * 40, restore_missing=True))
        self.assertEqual(reviewer.read_bytes(), source.read_bytes())
        reviewer.unlink()
        source.unlink()
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'd' * 40))
        self.assertNotIn('reviewer', json.loads(self.paths.target('state').read_bytes())['files'])

    def test_the_reviewer_that_another_computer_put_there_stops_no_update(self):
        # ~/.claude/agents may be one folder on two computers.
        self.install(['claude'])
        reviewer, source = self.paths.target('reviewer'), self.source / 'runtime/snippets/reviewer.md'
        source.write_bytes(source.read_bytes() + b'One more rule.\n')
        reviewer.write_bytes(source.read_bytes())  # the other computer was updated first
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'a' * 40))
        state = self.api.load_state(self.paths)
        del state['files']['reviewer']  # installed before the release that brought it, the file came by itself
        self.paths.target('state').write_bytes(self.api.encode(state))
        self.assertIn('once more', self.api.incomplete(self.paths, state))
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'b' * 40))
        self.assertIn('reviewer', self.api.load_state(self.paths)['files'])
        self.paths.target('state').write_bytes(self.api.encode(state))
        reviewer.write_bytes(b'mine')
        with self.assertRaisesRegex(ValueError, 'unmanaged file .*conductor-reviewer.md'):
            self.api.prepare(self.paths, self.source, 'c' * 40)
        advice = self.api.incomplete(self.paths, state)
        self.assertIn(str(reviewer), advice)
        self.assertNotIn('once more', advice, 'that update would refuse')

    def test_an_update_is_rolled_back_though_the_agents_folder_was_linked_since(self):
        self.install(['claude'])
        agents, moved, core = self.paths.config / 'agents', self.root / 'moved', self.paths.target('runtime/core.md')
        before = core.read_bytes()
        for name in ('runtime/snippets/reviewer.md', 'runtime/core.md'):
            (self.source / name).write_bytes((self.source / name).read_bytes() + b'One more rule.\n')
        backup = self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'a' * 40))
        agents.rename(moved)
        self.link(agents, moved)
        kept = (moved / 'conductor-reviewer.md').read_bytes()
        self.api.rollback(self.paths, backup)
        self.assertEqual(core.read_bytes(), before)
        self.assertEqual((moved / 'conductor-reviewer.md').read_bytes(), kept)

    def test_an_update_is_rolled_back_though_the_reviewer_was_deleted_since(self):
        # Deleting that file is how a person declines the light reviewer; it must not cost them the way back.
        self.install(['claude'])
        core, reviewer = self.paths.target('runtime/core.md'), self.paths.target('reviewer')
        before = core.read_bytes()
        for name in ('runtime/snippets/reviewer.md', 'runtime/core.md'):
            (self.source / name).write_bytes((self.source / name).read_bytes() + b'One more rule.\n')
        backup = self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'a' * 40))
        reviewer.unlink()
        self.api.rollback(self.paths, backup)
        self.assertEqual(core.read_bytes(), before)
        self.assertFalse(reviewer.exists(), 'declined stays declined')
        reviewer.write_bytes(b'as the update found it')
        backup = self.api.Transaction(self.paths, {'reviewer': (None, 0o644)}).apply(lambda: None)
        self.api.rollback(self.paths, backup)
        self.assertEqual(reviewer.read_bytes(), b'as the update found it', 'what the update itself took away comes back')

    def test_the_search_command_for_codex_runs_whatever_the_folder_of_python_is_called(self):
        for name in ('R&D (x86)', "it's", 'cash$x', 'plain'):
            with self.subTest(name):
                folder = self.root / name
                subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(folder)], check=True, timeout=60)
                python = folder / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python3')
                special = not re.fullmatch('[A-Za-z0-9_@%+=:,./-]+', python.as_posix())  # GitHub: RUNNER~1
                self.assertTrue(special or name == 'plain')
                self.install(['global'])
                rules = self.api.payload(self.source, self.paths, ['global'], 'English', str(python))['codex'][0].decode()
                line = next(line for line in rules.splitlines() if '--query' in line).strip('`').replace('...', 'save button')
                self.assertEqual((line[0] in '\'"', 'needs `& `' in rules), (special,) * 2, line)
                env = dict(os.environ, CONDUCTOR_LESSONS='')
                env.pop('CONDUCTOR_LESSONS')
                bash = importlib.import_module('installation').bash_command()
                ran = subprocess.run([bash, '-c', line], env=env, capture_output=True, timeout=30)
                self.assertIn(b'"status"', ran.stdout, ran.stderr)
                if shutil.which('powershell'):
                    command = ('& ' * special + line).encode('utf-16-le')
                    ran = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-EncodedCommand',
                                          base64.b64encode(command).decode()], env=env, capture_output=True, timeout=60)
                    self.assertIn(b'"status"', ran.stdout, ran.stderr)

    def test_unknown_file_collision_and_unsupported_source_are_refused(self):
        self.install(['global'])
        new = self.source / 'runtime/memory/new.py'
        new.write_bytes(b'new upstream file')
        collision = self.paths.target('runtime/memory/new.py')
        collision.write_bytes(b'user file')
        with self.assertRaisesRegex(ValueError, 'unmanaged'):
            self.api.prepare(self.paths, self.source, 'd' * 40)
        self.assertEqual(collision.read_bytes(), b'user file')
        new.unlink()
        (self.source / 'runtime/updater/protocol.json').write_text('{"schema":99}')
        with self.assertRaisesRegex(ValueError, 'protocol'):
            self.api.prepare(self.paths, self.source, 'd' * 40)

    def test_a_release_older_than_the_updater_is_refused_with_the_order_that_works(self):
        """Such a release's own installer copies over what is there without a word: to name it alone leads
        to two releases mixed."""
        self.install(['global'])
        before = self.paths.target('codex').read_bytes()
        (self.source / 'runtime/updater/protocol.json').unlink()
        with self.assertRaisesRegex(ValueError, 'conductor uninstall.*bash install.sh'):
            self.api.prepare(self.paths, self.source, 'd' * 40)
        self.assertEqual(self.paths.target('codex').read_bytes(), before)

    def test_a_language_saved_as_a_short_code_still_gives_full_names_in_the_rules(self):
        self.install(['global'])
        for code, name in (('ru', b'Russian'), ('EN', b'English'), ('az', b'Azerbaijani')):
            with self.subTest(code=code):
                self.paths.target('language').write_text(code + '\n', encoding='utf-8')
                self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'c' * 40))
                self.assertIn(b'Answer in ' + name, self.paths.target('codex').read_bytes())

    def test_corrupt_state_or_language_fail_closed(self):
        self.install(['global'])
        state_path = self.paths.target('state')
        original = state_path.read_bytes()
        state_path.write_bytes(b'{bad json')
        with self.assertRaises(ValueError):
            self.api.prepare(self.paths, self.source, 'e' * 40)
        state_path.write_bytes(original)
        incomplete = json.loads(original)
        del incomplete['revision']
        state_path.write_text(json.dumps(incomplete), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'state'):
            self.api.load_state(self.paths)
        state_path.write_bytes(original)
        self.paths.target('language').write_bytes(b'../../bad')
        with self.assertRaisesRegex(ValueError, 'language'):
            self.api.prepare(self.paths, self.source, 'e' * 40)


if __name__ == '__main__':
    unittest.main()
