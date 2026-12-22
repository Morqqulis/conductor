"""Installed, used and removed on computers unlike the author's.

People's folders are called O'Brien, ~work or cash$x. Git Bash hands a path of that kind to a Windows program as
it is, /c/Users/..., and takes an apostrophe in one that a Windows program hands to it for a quote. And Python
from python.org, installed without the tick "Add to PATH", answers to the name `py` alone. The installation did
not finish there, or the snapshots, the commit guard and the search for lessons did nothing, without a word."""
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'runtime/updater'))
from installation import bash_command


class OtherComputerTests(unittest.TestCase):
    def run_bash(self, command, *args, data=None, code=0):
        """What it printed, and what it complained of."""
        done = subprocess.run([self.shell, '-c', command, *args], env=self.env, cwd=self.home, input=data or b'',
                              capture_output=True, timeout=90)
        texts = [part.decode('utf-8', 'replace') for part in (done.stdout, done.stderr)]
        self.assertEqual(done.returncode, code, ''.join(texts))
        return texts

    def bash(self, command, *args, **options):
        return ''.join(self.run_bash(command, *args, **options))

    def powershell(self, command):
        # With this computer's own PATH: PowerShell would open a stand-in without .exe in a dialog, not run it.
        env = dict(self.env, PATH=os.environ['PATH'])
        done = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-EncodedCommand',
                               base64.b64encode(command.encode('utf-16-le')).decode('ascii')],
                              env=env, cwd=self.home, stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
        return (done.stdout + done.stderr).decode('utf-8', 'replace')

    def hooks(self, event, matcher=None, **payload):
        """The registered commands, run the way Claude Code runs them: a line for Git Bash."""
        settings = json.loads((self.config / 'settings.json').read_text(encoding='utf-8'))
        data = json.dumps({'session_id': 'odd', 'cwd': str(self.project), 'hook_event_name': event, **payload},
                          ensure_ascii=False).encode('utf-8')
        texts = [self.run_bash(hook['command'], data=data)[0] for entry in settings['hooks'][event]
                 if matcher is None or matcher in entry['matcher'] for hook in entry['hooks']]
        return [json.loads(text)['hookSpecificOutput'] for text in texts if text]

    def everything_works_in(self, name, only_py=False):
        temporary = tempfile.TemporaryDirectory(prefix='conductor-odd-', ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.shell = bash_command()
        self.home = Path(temporary.name).resolve() / name
        self.config, self.project = self.home / '.claude', self.home / 'project'
        self.project.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_NOSYSTEM='1', CLAUDE_CONFIG_DIR=str(self.config), GIT_AUTHOR_NAME='Dee',
                        GIT_AUTHOR_EMAIL='dee@example.com')
        for key in ('BASH_ENV', 'CLAUDE_PROJECT_DIR', 'CONDUCTOR_HOME', 'CONDUCTOR_LESSONS'):
            self.env.pop(key, None)
        if only_py:
            tools = self.home / 'tools'
            tools.mkdir()
            for tool, text in (('python3', 'exit 9'), ('python', 'exit 9'),  # the Microsoft Store's placeholders
                               ('py', f'[ "$1" != -3 ] || shift\nexec "{Path(sys.executable).as_posix()}" "$@"')):
                (tools / tool).write_text(f'#!/usr/bin/env bash\n{text}\n', encoding='utf-8', newline='\n')
                (tools / tool).chmod(0o755)
            self.env['PATH'] = str(tools) + os.pathsep + self.env['PATH']
        conductor = self.config / 'conductor'

        text = self.bash('exec bash "$0" "$@"', (ROOT / 'install.sh').as_posix(), '--language', 'Russian',
                         '--skip-companions')
        self.assertIn('Conductor installed and verified', text)

        file = self.project / 'app.py'
        file.write_bytes(b'x = 1\n')
        self.hooks('PreToolUse', 'Edit', tool_name='Edit', tool_input={'file_path': str(file)})
        self.assertEqual([copy.read_bytes() for copy in (conductor / 'snapshots/odd').glob('*.orig')], [b'x = 1\n'])

        denied = self.hooks('PreToolUse', 'Bash', tool_name='Bash',
                            tool_input={'command': 'bash qa/lint.sh | tail -1 && git commit -m x'})
        self.assertEqual([reply['permissionDecision'] for reply in denied], ['deny'])

        (conductor / 'lessons.md').write_text('2026-12-01 | promo codes in two alphabets | Compare promo codes\n',
                                              encoding='utf-8')
        text = self.bash('exec bash "$0"/.claude/conductor/memory/migrate-lessons.sh', self.home.as_posix())
        self.assertIn('filed 1 lessons', text)
        self.assertIn('like earlier ones: 0 of 1', text)  # Python has compared them

        block = '\n'.join(reply['additionalContext'] for reply in self.hooks('SessionStart', source='startup'))
        rules = (self.home / '.codex/AGENTS.md').read_text(encoding='utf-8')
        for place, text in (('session start', block), ('Codex', rules)):
            line = next(line for line in text.splitlines() if 'memory/recall.py' in line and '--query' in line)
            line = line.replace('"..."', '"promo codes"').split('` (')[0].strip('`')
            with self.subTest(place, line=line):
                self.assertIn('promo-codes-in-two-alphabets.md', self.bash(line))
                if shutil.which('powershell') and (shutil.which('py') or not line.startswith('py ')):
                    answer = self.powershell(line if line[0] not in '\'"' else f'& {line}')
                    self.assertIn('promo-codes-in-two-alphabets.md', answer)

        self.assertIn('0 WARN', self.bash('exec "$HOME/.local/bin/conductor" doctor'))
        self.assertIn('nothing changed', self.bash('exec bash "$0" --dry-run', (ROOT / 'uninstall.sh').as_posix()))
        self.assertIn('hook registrations structurally exact',
                      self.bash('bash "$0"; true', (ROOT / 'tools/doctor.sh').as_posix()))
        self.assertIn('conductor-core', self.bash('exec bash "$0" --repo "$1" --dry-run',
                                                  (ROOT / 'install-project.sh').as_posix(), self.project.as_posix()))
        self.assertIn('Conductor removed.', self.bash('exec "$HOME/.local/bin/conductor" uninstall'))
        self.assertFalse((conductor / 'hooks').exists() and any((conductor / 'hooks').iterdir()))

    def test_an_apostrophe_an_ampersand_and_brackets(self):
        self.everything_works_in("O'Brien & Анна [1]")

    def test_a_tilde_a_dollar_sign_and_a_semicolon(self):
        self.everything_works_in('~cash$x;y')

    def test_a_windows_where_python_is_called_py_and_nothing_else(self):
        self.everything_works_in('only py', only_py=True)
        # The one-line installation of README: it gets past the search for Python, and no further without a network.
        self.env |= {'HTTPS_PROXY': 'http://127.0.0.1:9', 'https_proxy': 'http://127.0.0.1:9'}
        self.assertIn('download failed', self.bash('exec bash "$0"', (ROOT / 'bootstrap.sh').as_posix(), code=1))

    def test_every_script_that_looks_for_python_knows_py_and_lets_no_probe_install_one(self):
        # Without that setting the newer `py` and `python` of python.org download a Python when none is there.
        found = 0
        for script in (*ROOT.glob('*.sh'), *(ROOT / 'tools').glob('*.sh'), *(ROOT / 'runtime').rglob('*.sh')):
            text = script.read_text(encoding='utf-8')
            for line in re.findall(r'^.*\bpython3 python\b.*$', text, re.M):
                found += 1
                with self.subTest(script.name):
                    self.assertRegex(line, r"python3 python (py\b|'py -3')")
                    self.assertIn('PYTHON_MANAGER_AUTOMATIC_INSTALL=false', text)
        self.assertGreaterEqual(found, 9)


if __name__ == '__main__':
    unittest.main()
