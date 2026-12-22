#!/usr/bin/env python3
"""Every check of this repository, several at a time: before a push and on GitHub (ci.yml runs this file).

    python qa/all.py              all of them; exit 0 only when nothing failed
    python qa/all.py -k TEXT      only the ones whose name holds TEXT; -k may be repeated
    python qa/all.py -j 6         at most 6 processes at a time
    python qa/all.py --part 2/3   the second third of them: GitHub shares them out among its machines

Checks are found, no list needs a line for a new one: qa/*-test.sh, qa/*-selftest.sh, qa/*-test.py and
qa/*/test_*.py. Of a Python file every test method is a process of its own, so a slow one holds nobody up;
Python itself is asked which there are. A file without any runs as the program it is.
One after another they took GitHub 20 to 28 minutes in November 2026; like this it is five or six, with three
machines for the Windows half. On a computer with 32 threads it is half a minute on Linux (the one inside
Windows will do) and three to five minutes on Windows. The home folder is an empty throwaway one: nothing of
yours is read or changed, and nothing stays behind. Not covered: the smoke install and shellcheck,
which only GitHub runs, and the tests with the real Graphify engine where it is not installed.

A check that fails among the others runs once more when they are done: the hooks cut a slow step off after
a few seconds, and here it may be slow only because of the other checks. The last lines name every check
that passed only then; GitHub shows them as warnings on the page of the run.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import locale
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True  # leave no __pycache__ among the files that ship
sys.path.insert(0, str(ROOT / 'runtime/updater'))
from installation import bash_command  # Git Bash: in PowerShell the word "bash" may be another Linux

GUARD = 'qa/no-warnings.sh'  # a check that prints a warning has failed, too
UNGUARDED = ('qa/lint-selftest.sh', 'qa/no-warnings-test.sh')  # they print warnings on purpose
PARTS = 4  # of qa/lint-selftest.sh, the longest check
SHOWN = 3000  # characters of a failed check's output
AGAIN = 10  # failures get a second go; more of them are no matter of speed
LIMIT = 600  # seconds for one check; the slowest takes GitHub's Windows under four minutes
# What the Graphify engine needs. The other checks do without: a user's Python has no such setting, and with
# it nobody would see a program that prints Russian letters wrong.
ENGINE = {'PYTHONHASHSEED': '0', 'PYTHONIOENCODING': 'utf-8'}
NAMES = '''
import importlib.util, os, sys, unittest
sys.path.insert(0, os.path.dirname(sys.argv[1]))
spec = importlib.util.spec_from_file_location("listed", sys.argv[1])
module = sys.modules["listed"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
suites = [unittest.defaultTestLoader.loadTestsFromModule(module)]
for suite in suites:
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            suites.append(test)
        else:
            print("TEST", ".".join(test.id().split(".")[-2:]))
'''


def test_names(file, env):
    """(exit code, what it printed, ["Class.method", ...] as unittest would run them, inherited and async ones,
    too). Code 0 and no names: a program that checks without test methods."""
    code, text = finished([sys.executable, '-B', '-c', NAMES, str(file)], file.parent, env, min(60, LIMIT))
    return code, text, re.findall(r'^TEST (\S+)$', text, re.M)


def checks(bash, pool, env):
    """(name, command, folder, environment additions) for every check. A file that would not say what is in it
    has no command, and what it printed is in the place of the folder."""
    def named(*patterns):
        return sorted(path.relative_to(ROOT).as_posix() for pattern in patterns for path in ROOT.glob(pattern))
    scripts = [path.relative_to(ROOT).as_posix() for path in sorted(ROOT.rglob('*.sh')) if '.git' not in path.parts]
    yield 'bash-syntax', [bash, '-c', 'for f; do bash -n "$f" || exit 1; done', 'bash', *scripts], ROOT, {}
    # The core's size depends on the install path: measured with GitHub's Windows one.
    path = {'CLAUDE_CONFIG_DIR': '/c/Users/runneradmin/.claude'}
    yield 'qa/lint.sh', [bash, 'qa/lint.sh'], ROOT, path
    yield 'qa/lint.sh (C locale)', [bash, 'qa/lint.sh'], ROOT, path | {'LC_ALL': 'C'}
    for script in named('qa/*-test.sh', 'qa/*-selftest.sh'):
        command = [bash, script] if script in UNGUARDED else [bash, GUARD, bash, script]
        if script == 'qa/lint-selftest.sh':
            for part in range(1, PARTS + 1):
                yield f'{script} (part {part})', [*command, f'{part}/{PARTS}'], ROOT, path
        else:
            yield script, command, ROOT, {}
    files = named('qa/*-test.py', 'qa/*/test_*.py')
    for name, (code, text, tests) in zip(files, list(pool.map(lambda name: test_names(ROOT / name, env), files))):
        file = ROOT / name
        if code:  # too busy, perhaps: once more, now that the others have answered
            code, text, tests = test_names(file, env)
        if code:
            yield name, None, text, {}
            continue
        alone = file.parent.name == 'qa'  # a script; the others are modules of a unittest folder
        start = [bash, str(ROOT / GUARD), sys.executable, '-B', *([str(file)] if alone else ['-m', 'unittest'])]
        folder, extra = ROOT if alone else file.parent, ENGINE if name.startswith('qa/graph_refresh/') else {}
        if not tests:
            yield name, start if alone else [*start, file.stem], folder, extra
        for test in tests:
            yield f'{name} {test}', [*start, test if alone else f'{file.stem}.{test}'], folder, extra


def whole(name):
    """A whole script, not one test method: those are named "file Class.method"."""
    return ' ' not in name or name.endswith(')')


def decoded(output):
    """What a program printed, in UTF-8 or in the encoding that this computer gives a program by default."""
    try:
        return output.decode('utf-8')
    except UnicodeDecodeError:
        return output.decode(locale.getpreferredencoding(False), 'replace')


def finished(command, folder, env, limit=LIMIT):
    """(exit code, output) of a check. One that hangs is stopped with everything it has started."""
    with tempfile.TemporaryFile() as output:  # a pipe would stay open in whatever outlives the check
        child = subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                 stderr=subprocess.STDOUT, start_new_session=os.name != 'nt')
        try:
            code, note = child.wait(limit), ''
        except subprocess.TimeoutExpired:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(child.pid)], capture_output=True)
            else:
                os.killpg(child.pid, signal.SIGKILL)
            child.kill()
            code, note = child.wait() or 1, f'\nno end after {limit} s: stopped'
        output.seek(0)
        return code, decoded(output.read()).replace('\r\n', '\n') + note


def share(text):
    number, _, of = text.partition('/')
    if not (number.isdigit() and of.isdigit() and 1 <= int(number) <= int(of)):
        raise argparse.ArgumentTypeError(f'{text} is not like 2/3')
    return int(number), int(of)


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument('-k', dest='texts', metavar='TEXT', action='append', default=[],
                         help='only checks whose name holds this text; may be repeated')
    options.add_argument('-j', dest='jobs', type=int, default=min(12, max(4, (os.cpu_count() or 4) // 2)))
    options.add_argument('--part', type=share, default=(1, 1), metavar='N/OF', help='only this share of them')
    options = options.parse_args()
    began = time.monotonic()
    with (tempfile.TemporaryDirectory(prefix='conductor-qa-', ignore_cleanup_errors=True) as own,
          ThreadPoolExecutor(options.jobs) as pool):
        # What a check leaves in its temporary folder goes with the whole of it when the run is over.
        home, temporary = Path(own) / 'home', Path(own) / ('t~1' if os.name == 'nt' else 't')
        home.mkdir()
        temporary.mkdir()
        clean = {key: value for key, value in os.environ.items()
                 if not key.startswith(('CONDUCTOR_', 'CLAUDE')) and key not in ('PYTHONIOENCODING', 'PYTHONUTF8')} | {
            'HOME': str(home), 'USERPROFILE': str(home), 'CLAUDE_CONFIG_DIR': str(home / '.claude'),
            'TMPDIR': str(temporary), 'PYTHONDONTWRITEBYTECODE': '1'}
        if os.name == 'nt':
            # A folder may have two names there: GitHub's temporary one is both RUNNER~1 and runneradmin. Ours
            # has such a sign in it, and a second name, too, its letters in the wrong case: a check that compares
            # names as text, or takes that path for a plain one, fails here, not on GitHub twenty minutes later.
            drive, folders = os.path.splitdrive(temporary)
            second_name = drive + re.sub('[A-Za-z]', lambda letter: letter[0].swapcase(), folders)
            clean |= {'TEMP': second_name, 'TMP': second_name}
            del clean['TMPDIR']  # Git Bash and Python look at TEMP there
        if not shutil.which('python'):  # a plain Linux has only python3; the scripts say python, as on GitHub
            os.symlink(sys.executable, home / 'python')
            clean['PATH'] = f'{home}{os.pathsep}{clean["PATH"]}'

        def run(check):
            name, command, folder, extra = check
            if command is None:
                return name, 1, folder, 0
            start = time.monotonic()
            code, text = finished(command, folder, clean | extra)
            ran = 'Ran 0 tests' not in text if whole(name) else 'Ran 1 test' in text  # a misspelt name runs none
            return name, code or int(not ran), text, time.monotonic() - start

        listed = list(checks(bash_command(), pool, clean))
        unknown = [text for text in options.texts if not any(text in name for name, *_ in listed)]
        if unknown or not listed:
            print(f'no check holds {" or ".join(unknown)} in its name' if unknown else 'no checks found')
            return 2
        chosen = [check for check in listed if not options.texts or any(text in check[0] for text in options.texts)]
        chosen.sort(key=lambda check: not whole(check[0]))  # whole scripts take longest: they start first
        # Every machine makes the list for itself. Where a file did not say what is in it, the places of the others
        # are not those of the other machines, and some checks would be nobody's: such a file fails every share.
        silent = [check for check in chosen if check[1] is None]
        chosen = silent + [check for check in chosen if check[1]][options.part[0] - 1::options.part[1]]
        failed, skipped, times, alone = [], 0, [], []
        for check, (name, code, text, seconds) in zip(chosen, pool.map(run, chosen)):
            times.append((seconds, name))
            skipped += 'skipped=' in text
            if code:
                failed.append(check)
                print(f'FAILED {name} (exit {code})\n{text[-SHOWN:]}\n', flush=True)
        if len(chosen) > 1 and len(failed) <= AGAIN:
            alone = [check for check in failed if not run(check)[1]]
            failed = [check for check in failed if check not in alone]
    slowest = ', '.join(f'{name} {seconds:.0f} s' for seconds, name in sorted(times)[:-4:-1])
    print(f'{len(chosen)} checks: {len(failed)} failed, {skipped} skipped, {time.monotonic() - began:.0f} s '
          f'(slowest: {slowest})')
    note = '::warning::' if os.environ.get('GITHUB_ACTIONS') == 'true' else '  '
    for name, *_ in alone:
        print(f'{note}failed among the others, passed alone: {name}')
    for name, *_ in failed:
        print(f'  failed: {name}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
