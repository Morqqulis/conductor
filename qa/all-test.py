#!/usr/bin/env python3
"""Self-test of qa/all.py on made-up checks in a throwaway copy: a check that it does not find, or that it
takes for passed, would stay silent for good."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAIN = 'if __name__ == "__main__":\n    unittest.main()\n'
PASSES = 'import unittest\nclass T(unittest.TestCase):\n    def test_fine(self): pass\n' + MAIN


class AllTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='all-test-', ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tree = Path(folder.name).resolve() / 'tree'
        (self.tree / 'qa/made_up').mkdir(parents=True)
        shutil.copytree(ROOT / 'runtime/updater', self.tree / 'runtime/updater',
                        ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copyfile(ROOT / 'qa/no-warnings.sh', self.tree / 'qa/no-warnings.sh')
        self.runner = self.tree / 'qa/all.py'
        shutil.copyfile(ROOT / 'qa/all.py', self.runner)

    def add(self, name, text):
        (self.tree / 'qa' / name).write_text(text, encoding='utf-8')

    def run_all(self, *options, **environment):
        done = subprocess.run([sys.executable, '-B', str(self.runner), '-k', 'made', *options],
                              env=os.environ | {'GITHUB_ACTIONS': ''} | environment,
                              stdin=subprocess.DEVNULL, capture_output=True,
                              encoding='utf-8', errors='replace', timeout=120)
        return done.returncode, done.stdout + done.stderr

    def test_a_program_without_test_methods_runs_and_its_failure_counts(self):
        self.add('made-test.py', 'raise SystemExit("the guarded thing is broken")\n')
        code, text = self.run_all()
        self.assertEqual(code, 1, text)
        self.assertIn('the guarded thing is broken', text)
        self.add('made-test.py', 'print("fine")\n')
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn('1 checks: 0 failed', text)

    def test_every_method_that_python_would_run_is_run(self):
        self.add('made-test.py', (
            'import unittest\n'
            'class Base(unittest.TestCase):\n'
            '    def test_inherited(self): self.fail("in " + type(self).__name__)\n'
            'class Child(Base):\n'
            '    if True:\n'
            '        def test_inside_if(self): self.fail("inside if")\n'
            'class Waits(unittest.IsolatedAsyncioTestCase):\n'
            '    async def test_async(self): self.fail("async")\n' + MAIN))
        code, text = self.run_all()
        self.assertEqual(code, 1, text)
        for name in ('Base.test_inherited', 'Child.test_inherited', 'Child.test_inside_if', 'Waits.test_async'):
            self.assertIn(f'  failed: qa/made-test.py {name}', text)

    def test_a_broken_or_empty_file_is_no_success(self):
        self.add('made-test.py', 'import no_such_module\n')
        self.add('made_up/test_empty.py', 'import unittest\n')
        code, text = self.run_all()
        self.assertEqual(code, 1, text)
        self.assertIn('  failed: qa/made-test.py', text)
        self.assertIn('  failed: qa/made_up/test_empty.py', text)

    def test_a_check_that_hangs_is_stopped_and_named(self):
        source = self.runner.read_text(encoding='utf-8')
        self.assertRegex(source, r'(?m)^LIMIT = \d+')
        self.runner.write_text(re.sub(r'(?m)^LIMIT = \d+', 'LIMIT = 3', source), encoding='utf-8')
        beats = self.tree / 'beats'
        # The one that hangs is a grandchild: stopping the check alone would leave it running.
        inner = f'import time\nfor _ in range(200):\n    open({str(beats)!r}, "a").write(".")\n    time.sleep(.1)'
        self.add('made-test.py', f'import subprocess, sys\nsubprocess.run([sys.executable, "-c", {inner!r}])\n')
        code, text = self.run_all()
        before = beats.stat().st_size
        time.sleep(1)
        self.assertEqual(beats.stat().st_size, before, 'it is still running')
        self.assertEqual(code, 1, text)
        self.assertRegex(text, r'no end after 3 s')
        self.assertIn('  failed: qa/made-test.py', text)

    def test_a_check_that_fails_only_among_the_others_is_named_not_counted(self):
        seen = self.tree / 'seen'
        self.add('made-up-test.py', PASSES)
        self.add('made-test.py', f'import os, sys\npath = {str(seen)!r}\n'
                                 'if __name__ == "__main__" and not os.path.exists(path):\n'
                                 '    open(path, "w").close()\n    sys.exit("too slow")\n')
        code, text = self.run_all()
        self.assertEqual(code, 0, text)
        self.assertIn('  failed among the others, passed alone: qa/made-test.py', text)
        seen.unlink()
        self.assertIn('::warning::failed among the others, passed alone: qa/made-test.py',  # GitHub shows it on the page
                      self.run_all(GITHUB_ACTIONS='true')[1])

    def test_checks_run_with_the_encoding_a_user_has(self):
        self.add('made-test.py', 'import os\nraise SystemExit(f"forced: {sorted(set(os.environ) & '
                                 '{\'PYTHONIOENCODING\', \'PYTHONUTF8\'})}")\n')
        _, text = self.run_all(PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
        self.assertIn('forced: []', text)

    def test_the_parts_together_are_all_of_them_each_once(self):
        for number in range(7):
            self.add(f'made-{number}-test.py', PASSES)
        shares = []
        for part in ('1/3', '2/3', '3/3'):
            code, text = self.run_all('--part', part)
            self.assertEqual(code, 0, text)
            shares.append(int(re.search(r'^(\d+) checks: 0 failed', text, re.M)[1]))
        self.assertEqual(sorted(shares), [2, 2, 3])
        code, text = self.run_all('--part', '4/3')
        self.assertEqual(code, 2, text)

    def test_a_file_that_could_not_be_listed_fails_whatever_the_share(self):
        # Every machine makes the list for itself and takes its places from it. One that did not learn what a
        # file holds had other places than the rest: 245 checks were run by nobody, and all three were green.
        self.add('made-test.py', 'if __name__ != "__main__":\n    raise SystemExit("too busy to answer")\nprint("fine")\n')
        for number in range(3):
            self.add(f'made-{number}-test.py', PASSES)
        for part in ('1/3', '2/3', '3/3'):
            code, text = self.run_all('--part', part)
            self.assertEqual(code, 1, f'{part}: {text}')
            self.assertIn('  failed: qa/made-test.py', text)
            self.assertIn('too busy to answer', text)

    def test_a_name_that_nothing_holds_is_an_error(self):
        code, text = self.run_all('-k', 'nothing-is-called-this')
        self.assertEqual(code, 2, text)


if __name__ == '__main__':
    unittest.main()
