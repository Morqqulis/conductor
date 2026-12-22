#!/usr/bin/env python3
"""Every check of .github/workflows/ci.yml at the same time: the quick full look before a push.

    python qa/all.py              all of them; exit 0 only when nothing failed
    python qa/all.py -k TEXT      only the ones whose name holds TEXT; -k may be repeated
    python qa/all.py -j 6         at most 6 processes at a time

GitHub runs the same list one after another: 20 to 28 minutes in November 2026. Here every test
method is a process of its own, so a slow one holds nobody up: half a minute on Linux (the one
inside Windows will do) and 4 minutes on Windows, measured on a computer with 32 threads. The list
is read from ci.yml, so a check added there runs here too. The home folder is an empty throwaway
one: nothing of yours is read or changed. Not covered: the smoke install and shellcheck, which
only GitHub runs.
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True  # leave no __pycache__ among the files that ship
sys.path.insert(0, str(ROOT / 'runtime/updater'))
from installation import bash_command  # Git Bash: in PowerShell the word "bash" may be another Linux

LINE = re.compile(r'^\s*(?:run:\s*)?(LC_ALL=C )?bash (qa/\S+)(.*)$', re.M)
SHOWN = 3000  # characters of a failed check's output


def test_names(file):
    for node in ast.parse(file.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name.startswith('test'):
                    yield f'{node.name}.{item.name}'


def checks(bash):
    """(name, command, folder, environment additions) for every check that ci.yml lists."""
    scripts = [path.relative_to(ROOT).as_posix() for path in sorted(ROOT.rglob('*.sh')) if '.git' not in path.parts]
    yield 'bash-syntax', [bash, '-c', 'for f; do bash -n "$f" || exit 1; done', 'bash', *scripts], ROOT, {}
    guard = [bash, 'qa/no-warnings.sh']
    for locale, script, rest in LINE.findall((ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')):
        words = rest.split()
        if script == guard[1] and not any(word.startswith('qa/') for word in words):
            continue  # the smoke install's own step
        if script != guard[1] or words[0] == 'bash':
            name = script if script != guard[1] else words[1]
            # The core's size depends on the install path: measured with GitHub's Windows one.
            extra = {'CLAUDE_CONFIG_DIR': '/c/Users/runneradmin/.claude'} if 'lint' in name else {}
            command = [bash, script] if script != guard[1] else [*guard, bash, *words[1:]]
            yield name + (' (C locale)' if locale else ''), command, ROOT, extra | ({'LC_ALL': 'C'} if locale else {})
            continue
        folder = words[words.index('-s') + 1] if '-s' in words else None
        files = sorted((ROOT / folder).glob('test_*.py')) if folder else [
            ROOT / next(word for word in words if word.endswith('.py'))]
        for file in files:
            for test in test_names(file):
                run = ['-m', 'unittest', f'{file.stem}.{test}'] if folder else [str(file), test]
                yield (f'{file.relative_to(ROOT).as_posix()} {test}',
                       [bash, str(ROOT / guard[1]), sys.executable, '-B', *run], file.parent if folder else ROOT, {})


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument('-k', dest='texts', metavar='TEXT', action='append', default=[],
                         help='only checks whose name holds this text; may be repeated')
    options.add_argument('-j', dest='jobs', type=int, default=min(12, max(4, (os.cpu_count() or 4) // 2)))
    options = options.parse_args()
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='conductor-checks-', ignore_cleanup_errors=True) as home:
        clean = {key: value for key, value in os.environ.items()
                 if not key.startswith(('CONDUCTOR_', 'CLAUDE'))} | {
            'HOME': home, 'USERPROFILE': home, 'CLAUDE_CONFIG_DIR': str(Path(home) / '.claude'),
            'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        if not shutil.which('python'):  # a plain Linux has only python3; the scripts say python, as on GitHub
            os.symlink(sys.executable, Path(home) / 'python')
            clean['PATH'] = f'{home}{os.pathsep}{clean["PATH"]}'

        def run(check):
            name, command, folder, extra = check
            start = time.monotonic()
            done = subprocess.run(command, cwd=folder, env=clean | extra, stdin=subprocess.DEVNULL,
                                  capture_output=True, encoding='utf-8', errors='replace')
            text = done.stdout + done.stderr
            alone = ' ' not in name or name.endswith(')') or 'Ran 1 test' in text  # a misspelt name runs none
            return name, done.returncode or int(not alone), text, time.monotonic() - start

        listed = list(checks(bash_command()))
        unknown = [text for text in options.texts if not any(text in name for name, *_ in listed)]
        if unknown or not listed:
            print(f'no check holds {" or ".join(unknown)} in its name' if unknown else 'ci.yml lists no checks')
            return 2
        chosen = [check for check in listed if not options.texts or any(text in check[0] for text in options.texts)]
        chosen.sort(key=lambda check: ' ' in check[0])  # whole scripts take longest: they start first
        failed, skipped, times = [], 0, []
        with ThreadPoolExecutor(options.jobs) as pool:
            for name, code, text, seconds in pool.map(run, chosen):
                times.append((seconds, name))
                skipped += 'skipped=' in text
                if code:
                    failed.append(name)
                    print(f'FAILED {name} (exit {code})\n{text[-SHOWN:]}\n', flush=True)
    slowest = ', '.join(f'{name} {seconds:.0f} s' for seconds, name in sorted(times)[:-4:-1])
    print(f'{len(chosen)} checks: {len(failed)} failed, {skipped} skipped, {time.monotonic() - began:.0f} s '
          f'(slowest: {slowest})')
    for name in failed:
        print(f'  failed: {name}')
    return int(bool(failed))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
