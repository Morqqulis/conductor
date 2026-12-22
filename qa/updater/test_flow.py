"""Whole update command over real local Git transport, plus process locking."""
import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_installation as fixtures


class FlowTests(unittest.TestCase):
    setUp = fixtures.InstallationTests.setUp
    install = fixtures.InstallationTests.install

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull, '-c', 'core.autocrlf=false',
                                 '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args],
                                cwd=self.source, env=env, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode().strip()

    def test_check_update_repeat_and_failed_smoke_restore_via_real_git(self):
        self.install(['global'])
        self.git('init', '-b', 'main')
        candidate = self.source / 'runtime/memory/recall.md'
        candidate.write_bytes(candidate.read_bytes() + b'\nUpdated release note.\n')
        self.git('add', '.')
        self.git('commit', '-m', 'fixture')
        commit = self.git('rev-parse', 'HEAD')
        cli = importlib.import_module('cli')
        fetch = importlib.import_module('source').fetch
        args = ['--config', str(self.paths.config), '--profile', str(self.paths.profile), 'update', '--skip-companions']
        before = self.paths.target('state').read_bytes()
        with patch.object(cli, 'fetch', side_effect=lambda dst, ref: fetch(dst, ref, remote=str(self.source))):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(args + ['--check']), 0)
            self.assertIn('CHECK ONLY', out.getvalue())
            self.assertEqual(self.paths.target('state').read_bytes(), before)
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(self.api.load_state(self.paths)['revision'], commit)
            self.assertEqual(self.paths.target('runtime/memory/recall.md').read_bytes(), candidate.read_bytes())
            backups = list(self.paths.backups.iterdir())
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(list(self.paths.backups.iterdir()), backups)
            saved = self.paths.target('runtime/memory/recall.py').read_bytes()
            (self.source / 'runtime/memory/recall.py').write_bytes(b'raise SystemExit(23)\n')
            self.git('add', '.')
            self.git('commit', '-m', 'broken executable')
            with contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(cli.main(args), 1)
            self.assertIn('restored previous files', error.getvalue())
            self.assertEqual(self.api.load_state(self.paths)['revision'], commit)
            self.assertEqual(self.paths.target('runtime/memory/recall.py').read_bytes(), saved)

    def test_second_process_refuses_lock_then_succeeds_after_release(self):
        self.install(['global'])
        locking = importlib.import_module('lock')
        code = ('import sys; sys.path.insert(0, sys.argv[1]); from transaction import Paths; '
                'from lock import exclusive;\nwith exclusive(Paths(sys.argv[2],sys.argv[3])): print("acquired")')
        argv = [sys.executable, '-B', '-c', code, str(Path(self.api.__file__).parent),
                str(self.paths.config), str(self.paths.profile)]
        with locking.exclusive(self.paths):
            result = subprocess.run(argv, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'another Conductor', result.stderr)
        result = subprocess.run(argv, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'acquired', result.stdout)

    def test_current_conductor_still_syncs_companions_and_check_writes_nothing(self):
        self.install(['global'])
        cli = importlib.import_module('cli')
        self.api.apply_update(self.paths, self.api.prepare(self.paths, self.source, 'a' * 40))
        args = ['--config', str(self.paths.config), '--profile', str(self.paths.profile), 'update']
        before = {p: p.read_bytes() for p in self.paths.profile.rglob('*') if p.is_file()}
        with patch.object(cli, 'fetch', return_value={'source': self.source, 'commit': 'a' * 40}), \
             patch.object(cli, 'sync', create=True, return_value=[]) as sync:
            self.assertEqual(cli.main(args + ['--check']), 0)
            self.assertEqual(sync.call_count, 1)
            self.assertEqual(sync.call_args.args[1], 'check')
            self.assertEqual({p: p.read_bytes() for p in self.paths.profile.rglob('*') if p.is_file()}, before)
            sync.reset_mock()
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(sync.call_count, 1)
            self.assertEqual(sync.call_args.args[1], 'update')

    def test_applied_update_runs_companions_with_the_newly_installed_code(self):
        # The running process imported the companion modules before the update replaced
        # them; syncing in-process ran the previous release's code (RTK fix seen only on the
        # second run). After an applied update a fresh process must do it.
        self.install(['global'])
        candidate = self.source / 'runtime/memory/recall.md'
        candidate.write_bytes(candidate.read_bytes() + b'\nNew release note.\n')
        cli = importlib.import_module('cli')
        args = ['--config', str(self.paths.config), '--profile', str(self.paths.profile), 'update']
        with patch.object(cli, 'fetch', return_value={'source': self.source, 'commit': 'b' * 40}), \
             patch.object(cli, 'sync', create=True, return_value=[]) as sync, \
             patch.object(cli, 'fresh_companions', return_value=0) as fresh:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(args), 0)
        self.assertEqual(sync.call_count, 0)
        self.assertEqual(fresh.call_count, 1)
        # The fresh step starts the INSTALLED CLI's hidden companion command.
        with patch.object(cli.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as child:
            self.assertEqual(cli.fresh_companions(self.paths), 0)
        command = child.call_args.args[0]
        self.assertEqual(Path(command[2]), self.paths.runtime / 'updater/cli.py')
        self.assertEqual(command[-3:], ['sync-companions', '--mode', 'update'])
        with patch.object(cli.subprocess, 'run', return_value=subprocess.CompletedProcess([], 7)):
            self.assertEqual(cli.fresh_companions(self.paths), 3)
        with patch.object(cli, 'sync', create=True, return_value=[]) as sync:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['--config', str(self.paths.config), '--profile',
                                           str(self.paths.profile), 'sync-companions', '--mode', 'update']), 0)
        self.assertEqual(sync.call_args.args[1], 'update')

    def test_an_update_by_an_older_release_ends_with_the_way_to_the_file_it_did_not_know(self):
        self.install(['claude'])
        cli = importlib.import_module('cli')
        args = ['--config', str(self.paths.config), '--profile', str(self.paths.profile)]

        def said(*command):
            with patch.object(cli, 'sync', create=True, return_value=[]), \
                 contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main([*args, *command]), 0)
            return out.getvalue()

        def doctor():  # it inspects the installation it runs from
            done = subprocess.run([sys.executable, '-B', str(self.paths.runtime / 'updater/cli.py'), *args, 'doctor'],
                                  capture_output=True, encoding='utf-8', errors='replace', timeout=30)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            return done.stdout
        companions = ('sync-companions', '--mode', 'update')  # the new code's part of such an update
        self.assertNotIn('once more', said(*companions) + doctor())
        self.paths.target('reviewer').unlink()
        state = self.api.load_state(self.paths)
        del state['files']['reviewer']
        self.paths.target('state').write_bytes(self.api.encode(state))
        self.assertIn('`conductor update` once more', said(*companions))
        self.assertIn('`conductor update` once more', doctor())
        with patch.object(cli, 'fetch', return_value={'source': self.source, 'commit': 'a' * 40}), \
             patch.object(cli, 'fresh_companions', return_value=0):
            said('update')
        self.assertTrue(self.paths.target('reviewer').is_file())
        self.assertNotIn('once more', said(*companions) + doctor())

    def test_companion_failure_preserves_verified_conductor(self):
        self.install(['global'])
        cli = importlib.import_module('cli')
        result = [dict(tool='graphify', status='FAILED', before='1', after='1', latest='2', detail='fixture failure')]
        # An applied update hands the companion step to a fresh process; its failure code
        # (3) must reach the caller while the verified Conductor update stays in place.
        with patch.object(cli, 'fetch', return_value={'source': self.source, 'commit': 'a' * 40}), \
             patch.object(cli, 'sync', create=True, return_value=result), \
             patch.object(cli, 'fresh_companions', side_effect=lambda paths: cli.report_companions(paths, 'update', False)):
            code = cli.main(['--config', str(self.paths.config), '--profile', str(self.paths.profile), 'update'])
        self.assertEqual(code, 3)
        self.assertEqual(self.api.load_state(self.paths)['revision'], 'a' * 40)
        self.api.verify(self.paths)
