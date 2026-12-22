"""Installed commands remove only owned files; all tests use private temporary profiles."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_installation as fixtures

ROOT = Path(__file__).resolve().parents[2]


class RemovalTests(unittest.TestCase):
    setUp = fixtures.InstallationTests.setUp
    install = fixtures.InstallationTests.install
    link = fixtures.InstallationTests.link

    def remove(self, *flags, code=0, cmd=False, standalone=False):
        env = dict(os.environ, HOME=str(self.paths.profile), USERPROFILE=str(self.paths.profile),
                   CLAUDE_CONFIG_DIR=str(self.paths.config), CONDUCTOR_PYTHON=sys.executable,
                   PYTHONIOENCODING='utf-8')
        if cmd:
            argv = [os.environ['COMSPEC'], '/d', '/c', str(self.paths.target('launcher.cmd')), 'uninstall', *flags]
        elif standalone:
            argv = [self.api.bash_command(), str(ROOT / 'uninstall.sh'), *flags]
        else:
            argv = [sys.executable, '-B', str(self.paths.runtime / 'updater/cli.py'),
                    '--config', str(self.paths.config), '--profile', str(self.paths.profile), 'uninstall', *flags]
        result = subprocess.run(argv, env=env, cwd=self.root, capture_output=True,
                                encoding='utf-8', errors='replace', timeout=30)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def private(self):
        lesson = self.paths.runtime / 'lessons.md'
        lesson.write_bytes(b'private experience')
        evidence = self.paths.runtime / 'personal-record.json'
        evidence.write_bytes(b'private evidence')
        companions = self.paths.profile / '.local/share/conductor-companions/keep.txt'
        companions.parent.mkdir(parents=True)
        companions.write_bytes(b'independent tool')
        return lesson, evidence, companions

    def test_uninstall_without_checkout_keeps_private_data_by_default(self):
        self.install(['claude', 'global', 'values'])
        private = self.private()
        other_agent = self.paths.config / 'agents/of-the-user.md'
        other_agent.write_bytes(b'my own agent')
        self.source.rename(self.root / 'unavailable-source')
        self.remove()
        self.assertEqual([file.name for file in other_agent.parent.iterdir()], [other_agent.name])
        self.assertFalse(self.paths.target('launcher').exists())
        self.assertFalse(self.paths.target('state').exists())
        self.assertFalse(self.paths.target('codex').exists())
        self.assertTrue(self.paths.target('claude-values').is_file())
        self.assertEqual([p.read_bytes() for p in private],
                         [b'private experience', b'private evidence', b'independent tool'])

    def test_explicit_lesson_removal_keeps_recoverable_snapshot(self):
        self.install(['global'])
        lesson, evidence, _ = self.private()
        store = self.paths.runtime / 'lessons/important.md'
        store.parent.mkdir()
        store.write_bytes(b'curated knowledge')
        self.remove('--remove-lessons')
        self.assertFalse(lesson.exists())
        self.assertFalse(store.exists())
        self.assertEqual(evidence.read_bytes(), b'private evidence')
        snapshots = [json.loads(p.read_bytes()) for p in self.paths.backups.glob('*/snapshot.json')]
        before = [base64.b64decode(e['before']) for s in snapshots for e in s['files'].values()
                  if e['before'] is not None]
        self.assertIn(b'curated knowledge', before)

    def test_modified_owned_file_refuses(self):
        self.install(['global'])
        rules = self.paths.target('codex')
        rules.write_bytes(b'personal modified rules')
        state = self.paths.target('state').read_bytes()
        self.remove(code=1)
        self.assertEqual(rules.read_bytes(), b'personal modified rules')
        self.assertEqual(self.paths.target('state').read_bytes(), state)

    def test_missing_state_preserves_unknown_files(self):
        self.install(['global'])
        self.paths.target('state').unlink()
        rules = self.paths.target('codex')
        rules.write_bytes(b'# Conductor Core (global rules)\nNot owned\n')
        self.remove(code=1)
        self.assertEqual(rules.read_bytes(), b'# Conductor Core (global rules)\nNot owned\n')

    def test_backup_failure_writes_nothing(self):
        self.install(['global'])
        # Existing registration backup stays; force the NEXT snapshot mkdir to fail.
        folder = self.paths.backups
        folder.rename(folder.with_name('earlier-backups'))
        folder.write_bytes(b'blocked')
        before = self.paths.target('codex').read_bytes()
        self.remove(code=1)
        self.assertEqual(self.paths.target('codex').read_bytes(), before)
        self.assertTrue(self.paths.target('launcher').is_file())

    def test_uninstall_can_be_restored_from_source_snapshot(self):
        self.install(['global'])
        before = self.paths.target('codex').read_bytes()
        result = self.remove()
        backup = Path(result.stdout.split('Backup: ', 1)[1].splitlines()[0])
        restore = subprocess.run([sys.executable, '-B', str(ROOT / 'runtime/updater/cli.py'),
                                  '--config', str(self.paths.config), '--profile', str(self.paths.profile),
                                  'rollback', '--backup', str(backup)], capture_output=True, timeout=30)
        self.assertEqual(restore.returncode, 0, restore.stderr)
        self.assertEqual(self.paths.target('codex').read_bytes(), before)
        self.assertTrue(self.paths.target('launcher').is_file())

    def test_dry_run_and_standalone_are_safe(self):
        self.install(['claude', 'global'])
        private = self.private()
        state = self.paths.target('state').read_bytes()
        self.remove('--dry-run', standalone=True)
        self.assertEqual(self.paths.target('state').read_bytes(), state)
        self.remove('--keep-lessons', standalone=True)
        self.assertFalse(self.paths.target('state').exists())
        self.assertTrue(all(p.is_file() for p in private))

    def test_nothing_to_remove_names_the_folder_and_the_wrong_shell(self):
        empty = self.root.resolve() / 'other home'  # GitHub's temporary folder has a short second name
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'runtime/updater/cli.py'), '--config',
                                 str(empty / '.claude'), '--profile', str(empty), 'uninstall'],
                                capture_output=True, encoding='utf-8', timeout=30,
                                env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'Nothing removed: Conductor is not installed in {empty / ".claude"}.', result.stdout)
        import cli
        self.assertNotIn('PowerShell', cli.nothing_installed('/home/me/.claude', '6.8.0-45-generic'))
        said = cli.nothing_installed('/home/me/.claude', '5.15.167.4-microsoft-standard-WSL2')
        self.assertIn('run in PowerShell: conductor uninstall', said)
        self.assertIn('Git Bash', said, 'that command cannot start once its folder was deleted by hand')

    def test_a_second_removal_says_there_is_nothing_left(self):
        self.install(['claude', 'global', 'values'])
        private = self.private()
        self.remove()
        cli = [sys.executable, '-B', str(ROOT / 'runtime/updater/cli.py'),
               '--config', str(self.paths.config), '--profile', str(self.paths.profile), 'uninstall']
        again = subprocess.run(cli, capture_output=True, encoding='utf-8', errors='replace', timeout=30)
        self.assertEqual((again.returncode, again.stderr), (0, ''), again.stdout)
        self.assertIn(f'not installed in {self.paths.config}', again.stdout)
        self.assertEqual([p.read_bytes() for p in private],
                         [b'private experience', b'private evidence', b'independent tool'])
        # Program files without a record are still nobody's: they stop the removal.
        for name in ('core.md', 'playbooks/debugging.md', 'adapters/cursor/conductor-core.mdc'):
            with self.subTest(left=name):
                file = self.paths.runtime / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b'whose is this')
                stray = subprocess.run(cli, capture_output=True, encoding='utf-8', errors='replace', timeout=30)
                self.assertEqual(stray.returncode, 1, stray.stdout)
                self.assertIn('unknown files preserved', stray.stderr)
                file.unlink()

    def leftover(self, *flags, code=0, config=None):
        """Uninstall run from the sources, as when the installed command is gone already."""
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'runtime/updater/cli.py'), '--config',
                               str(config or self.paths.config), '--profile', str(self.paths.profile),
                               'uninstall', *flags],
                              capture_output=True, encoding='utf-8', errors='replace', timeout=30,
                              env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertEqual(bool(done.stderr), bool(code), done.stderr)
        return done.stdout + done.stderr

    def test_lessons_left_by_a_removal_are_named_and_can_still_be_removed(self):
        self.install(['claude', 'global', 'values'])
        lesson, evidence, _ = self.private()
        curated = self.paths.runtime / 'lessons/area/one.md'
        curated.parent.mkdir(parents=True)
        curated.write_bytes(b'curated knowledge')
        self.remove()
        said = self.leftover()
        self.assertIn('lessons.md, lessons', said)
        self.assertIn('--remove-lessons', said)
        self.assertTrue(lesson.exists() and curated.exists())
        said = self.leftover('--remove-lessons')
        self.assertIn('Backup: ', said)
        self.assertNotIn('Conductor removed', said, 'it had been removed before')
        self.assertNotIn('Lessons kept', said)
        self.assertFalse(lesson.exists() or curated.exists())
        self.assertEqual(evidence.read_bytes(), b'private evidence')
        for flags in ((), ('--remove-lessons',)):
            self.assertNotIn('essons', self.leftover(*flags), 'only empty folders are left: nothing to name')
        lesson.write_bytes(b'# Lessons inbox: one line per lesson\n\n')
        self.assertNotIn('essons', self.leftover(), 'a heading is not a lesson')

    def test_hooks_of_a_folder_deleted_by_hand_are_removed_and_live_ones_are_not(self):
        settings = self.paths.target('settings')
        settings.parent.mkdir(parents=True, exist_ok=True)
        live = self.root / 'other/conductor/hooks/user-prompt.sh'
        live.parent.mkdir(parents=True)
        live.write_bytes(b'#!/usr/bin/env bash\n')

        def registered(script):
            settings.write_text(json.dumps({'model': 'opus', 'hooks': {'UserPromptSubmit': [{'hooks': [
                {'type': 'command', 'command': f'bash "{script}"', 'timeout': 10}]}]}}), encoding='utf-8')
        for script in ((self.paths.runtime / 'hooks/user-prompt.sh').as_posix(),
                       '$HOME/gone/conductor/hooks/user-prompt.sh', '~/gone/conductor/hooks/user-prompt.sh'):
            with self.subTest(gone=script):
                registered(script)
                said = self.leftover()
                self.assertIn('Backup: ', said)
                self.assertNotIn('Lessons kept', said, 'there are none')
                self.assertEqual(json.loads(settings.read_text(encoding='utf-8')), {'model': 'opus'})
        at_home = self.paths.profile / 'other/conductor/hooks/user-prompt.sh'
        at_home.parent.mkdir(parents=True)
        at_home.write_bytes(b'#!/usr/bin/env bash\n')
        for script in (live.as_posix(), '/' + live.drive[:1].lower() + live.as_posix()[2:] if os.name == 'nt'
                       else live.as_posix(), '$HOME/other/conductor/hooks/user-prompt.sh',
                       '${HOME}/other/conductor/hooks/user-prompt.sh', '~/other/conductor/hooks/user-prompt.sh',
                       '$ONLY_THE_SHELL_KNOWS/conductor/hooks/user-prompt.sh'):
            with self.subTest(live=script):
                registered(script)
                before = settings.read_bytes()
                self.assertIn('Nothing removed', self.leftover())
                self.assertEqual(settings.read_bytes(), before)

    def test_a_real_installation_whose_folder_was_deleted_by_hand_is_removed_to_the_end(self):
        self.install(['claude', 'global', 'values'], 'Azerbaijani')
        settings = self.paths.target('settings')
        self.assertIn('conductor/hooks', settings.read_text(encoding='utf-8'))
        shutil.rmtree(self.paths.runtime)
        mine = self.paths.target('antigravity')
        mine.write_bytes(mine.read_bytes() + b'\nMy own rule\n')
        said = self.leftover('--dry-run')
        self.assertIn('nothing changed', said)
        self.assertTrue(self.paths.target('launcher').exists())
        said = self.leftover()
        self.assertNotIn('conductor/hooks', settings.read_text(encoding='utf-8'))
        for key in ('launcher', 'launcher.cmd', 'codex', 'reviewer'):
            self.assertFalse(self.paths.target(key).exists(), key)
        self.assertIn(b'My own rule', mine.read_bytes())
        self.assertTrue(self.paths.target('claude-values').is_file())
        self.assertIn(str(mine), said, 'a changed file is named, not deleted')
        self.assertNotIn('What was left of Conductor is removed', said, 'not all of it')
        self.assertNotIn('Lessons kept', said)
        python = 'python' if os.name == 'nt' else 'python3'  # Ubuntu has no "python"
        self.assertRegex(said, rf'(?m)^{python} runtime/updater/cli\.py .* rollback --backup ')
        again = self.leftover()
        self.assertIn('Nothing removed', again)
        self.assertIn(str(mine), again)

    def test_it_is_removed_to_the_end_whatever_python_installed_it_and_without_the_command(self):
        outside = ('launcher', 'launcher.cmd', 'codex', 'antigravity', 'reviewer')
        for python, command in (('old python/python', True), ('', False), ('old python/python', False)):
            with self.subTest(python=python or 'the same', command=command):
                self.paths.runtime.mkdir(parents=True, exist_ok=True)
                self.install(['claude', 'global'])
                if python:  # updated since, or a virtual environment is active now
                    with patch.object(sys, 'executable', str(self.root / python)):
                        files = self.api.payload(self.source, self.paths, ['claude', 'global'], 'Russian')
                    for key in set(outside) & set(files):
                        self.api.write(self.paths.target(key), *files[key])
                if not command:
                    for key in outside[:2]:
                        self.paths.target(key).unlink(missing_ok=True)
                shutil.rmtree(self.paths.runtime)
                said = self.leftover()
                self.assertEqual([key for key in outside if self.paths.target(key).exists()], [], said)
                self.assertIn('What was left of Conductor is removed', said)

    @unittest.skipUnless(os.name == 'nt', 'only Windows has the second command file')
    def test_the_windows_command_alone_proves_whose_the_rest_is(self):
        self.install(['claude', 'global'])
        with patch.object(sys, 'executable', str(self.root / 'old python 100%/python')):
            files = self.api.payload(self.source, self.paths, ['claude', 'global'], 'Russian')
        for key in files:
            if key in ('launcher.cmd', 'codex') or key.startswith('launch/'):
                self.api.write(self.paths.target(key), *files[key])
        for key in ('launcher', 'codex'):
            self.paths.target(key).unlink()
        shutil.rmtree(self.paths.runtime)
        said = self.leftover()
        self.assertIn('What was left of Conductor is removed', said)
        self.assertEqual([key for key in ('launcher.cmd', 'antigravity', 'reviewer') if self.paths.target(key).exists()], [])

    def test_what_nothing_proves_to_be_ours_is_named_with_the_true_reason(self):
        self.install(['claude', 'global'])
        for key in ('launcher', 'launcher.cmd', 'codex'):
            self.paths.target(key).unlink(missing_ok=True)
        shutil.rmtree(self.paths.runtime)
        said = self.leftover()
        self.assertIn(str(self.paths.target('antigravity')), said)
        self.assertIn('nothing proves', said.lower())

    def test_rules_of_another_version_are_named_with_the_true_reason(self):
        self.install(['claude', 'global'])
        shutil.rmtree(self.paths.runtime)
        for key in ('codex', 'antigravity'):
            rules = self.paths.target(key)
            rules.write_bytes(rules.read_bytes().replace(b'## Iron laws', b'## Iron laws of an earlier version'))
        reviewer = self.paths.target('reviewer')
        reviewer.write_bytes(reviewer.read_bytes() + b'A rule of an earlier version.\n')
        said = self.leftover()
        self.assertFalse(self.paths.target('launcher').exists())
        for key in ('codex', 'antigravity', 'reviewer'):
            self.assertIn(str(self.paths.target(key)), said)
        self.assertIn('another version', said.lower())
        self.assertNotIn('this installation wrote', said, 'it was this very installation that wrote them')

    def test_dead_hooks_go_from_a_file_that_also_has_live_ones(self):
        settings = self.paths.target('settings')
        settings.parent.mkdir(parents=True, exist_ok=True)
        live = self.root / 'other/conductor/hooks/user-prompt.sh'
        live.parent.mkdir(parents=True)
        live.write_bytes(b'#!/usr/bin/env bash\n')
        hooks = [{'type': 'command', 'command': f'bash "{script}"', 'timeout': 10}
                 for script in (live.as_posix(), (self.paths.runtime / 'hooks/user-prompt.sh').as_posix())]
        settings.write_text(json.dumps({'hooks': {'UserPromptSubmit': [{'hooks': hooks}]}}), encoding='utf-8')
        self.assertIn('Backup: ', self.leftover())
        self.assertEqual(json.loads(settings.read_text(encoding='utf-8')),
                         {'hooks': {'UserPromptSubmit': [{'hooks': hooks[:1]}]}})

    def test_the_git_setting_of_the_first_versions_goes_too(self):
        config = self.paths.profile / '.gitconfig'
        config.parent.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, HOME=str(self.paths.profile), USERPROFILE=str(self.paths.profile),
                   GIT_CONFIG_GLOBAL=str(config))
        template = (self.paths.runtime / 'git-template').as_posix()
        subprocess.run(['git', 'config', '--global', 'init.templateDir', template], env=env, check=True, timeout=30)
        subprocess.run(['git', 'config', '--global', 'user.name', 'Somebody'], env=env, check=True, timeout=30)
        shutil.rmtree(self.paths.runtime)
        with patch.dict(os.environ, env):
            self.assertIn('Backup: ', self.leftover())
            self.assertNotIn('git-template', config.read_text(encoding='utf-8'))
            self.assertIn('Somebody', config.read_text(encoding='utf-8'))
            self.assertIn('Nothing removed', self.leftover())

    def test_a_settings_file_that_cannot_be_read_is_named_and_the_rest_is_removed(self):
        self.install(['claude', 'global'])
        shutil.rmtree(self.paths.runtime)
        import removal
        foreign = self.paths.target('cursor-settings')
        read = removal.read

        def denied(path, *rest):
            if Path(path) == foreign:
                raise PermissionError(13, 'Permission denied')
            return read(path, *rest)
        with patch.object(removal, 'read', denied):
            plan = removal.prepare_removal(self.paths)
        self.assertIn('settings', plan)
        self.assertIn('launcher', plan)
        self.assertEqual(plan.unread, [f'{foreign} (Permission denied)'])

    def test_a_living_installation_beside_an_empty_folder_is_not_touched(self):
        self.install(['claude', 'global', 'values'])
        files = [file for folder in (self.paths.config, self.paths.profile) for file in folder.rglob('*')
                 if file.is_file() and file.name != 'operation.lock']
        before = {file: file.read_bytes() for file in files}
        said = self.leftover(config=self.root / 'another config')
        self.assertIn('Nothing removed', said)
        self.assertIn(str(self.paths.target('codex')), said)
        self.assertEqual({file: file.read_bytes() for file in files if file.exists()}, before)

    def test_the_old_commit_gate_of_a_live_copy_stays(self):
        file = self.paths.target('antigravity-settings')
        file.parent.mkdir(parents=True)
        script = self.root / 'other/conductor/adapters/antigravity/gate.ps1'
        gate = {'type': 'command', 'command': f'pwsh -NoProfile -File "{script.as_posix()}"'}
        content = json.dumps({'mine': 1, 'conductor-commit-gate': gate}).encode()
        script.parent.mkdir(parents=True)
        script.write_bytes(b'exit 0')
        file.write_bytes(content)
        self.assertIn('Nothing removed', self.leftover())
        self.assertEqual(file.read_bytes(), content)
        script.unlink()
        self.assertIn('Backup: ', self.leftover())
        self.assertEqual(json.loads(file.read_bytes()), {'mine': 1})

    def test_settings_of_other_programs_do_not_stop_a_removal(self):
        for key, content in (('settings', b'// my comment\n{"model": "opus"}'), ('cursor-settings', b''),
                             ('antigravity-settings', b' \n')):
            file = self.paths.target(key)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        self.assertIn('Nothing removed', self.leftover())
        self.assertEqual(self.paths.target('settings').read_bytes(), b'// my comment\n{"model": "opus"}')
        self.paths.target('settings').write_bytes(b'// conductor/hooks\n{')
        self.assertIn(str(self.paths.target('settings')), self.leftover(code=1), 'the message names the file')

    def test_an_agents_folder_moved_and_linked_since_the_installation_is_named(self):
        self.install(['claude', 'global'])
        agents, moved = self.paths.config / 'agents', self.root / 'my own files'
        agents.rename(moved)
        self.link(agents, moved)
        said = self.remove().stdout
        self.assertIn('Conductor removed.', said)
        self.assertIn(f"  {agents / 'conductor-reviewer.md'}\n", said, 'left where its owner keeps it, and named')
        self.assertIn('a link', said)
        self.assertTrue((moved / 'conductor-reviewer.md').is_file())

    def test_a_reviewer_that_another_computer_put_there_is_named(self):
        # ~/.claude/agents may be one folder on two computers, and the other one uses the file.
        self.install(['claude', 'global'])
        state = self.api.load_state(self.paths)
        del state['files']['reviewer']
        self.paths.target('state').write_bytes(self.api.encode(state))
        said = self.remove().stdout
        self.assertIn('Conductor removed.', said)
        self.assertIn(f"  {self.paths.target('reviewer')}\n", said)
        self.assertIn('nothing proves', said)
        self.assertTrue(self.paths.target('reviewer').is_file())

    @unittest.skipIf(os.name == 'nt', 'links need special rights on Windows')
    def test_files_kept_elsewhere_and_linked_do_not_stop_a_removal(self):
        elsewhere = self.root / 'dotfiles'
        elsewhere.mkdir()
        own = {'settings': b'{"model": "opus"}', 'codex': b'# My rules\n', 'cursor-settings': None}
        for key, content in own.items():
            self.paths.named(key).parent.mkdir(parents=True, exist_ok=True)
            if content is not None:
                (elsewhere / key).write_bytes(content)
            self.paths.named(key).symlink_to(elsewhere / key)  # the last one leads nowhere
        self.assertIn('Nothing removed', self.leftover())
        (elsewhere / 'codex').write_bytes(b'# Conductor Core\nand mine\n')
        said = self.leftover()
        self.assertIn('Nothing removed', said)
        self.assertIn(f"  {self.paths.named('codex')}\n", said, 'named, not touched')
        (elsewhere / 'settings').write_bytes(json.dumps({'hooks': {'Stop': [{'hooks': [{
            'type': 'command', 'command': f'bash "{self.paths.runtime.as_posix()}/hooks/user-prompt.sh"'}]}]}}).encode())
        before = (elsewhere / 'settings').read_bytes()
        (elsewhere / 'cursor-settings').write_bytes(before)
        self.paths.named('cursor-settings').unlink()
        self.paths.named('cursor-settings').write_bytes(before)
        said = self.leftover()
        self.assertEqual((elsewhere / 'settings').read_bytes(), before, 'named, not touched')
        self.assertRegex(said, f"  {self.paths.named('settings')}\n.*link.*hooks")
        self.assertNotIn(b'hooks/user-prompt.sh', self.paths.named('cursor-settings').read_bytes(), 'the rest went')

    @unittest.skipUnless(os.name == 'nt', 'Windows cmd self-removal')
    def test_cmd_self_removal_preserves_exit(self):
        self.install(['global'])
        self.remove(cmd=True)
        self.assertFalse(self.paths.target('launcher.cmd').exists())
