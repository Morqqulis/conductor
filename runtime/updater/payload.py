"""Render only explicitly installed Conductor components; private memory is never source."""
import json
import hashlib
from pathlib import Path
import re
import shlex
import sys

from transaction import plain, read


LANGUAGE_CODES = {'ru': 'Russian', 'en': 'English', 'az': 'Azerbaijani'}


def language(paths):
    raw, _ = read(paths.target('language'))
    if raw is None:
        from migration import inferred_language
        return inferred_language(paths)
    value = raw.decode('utf-8-sig').strip()
    value = LANGUAGE_CODES.get(value.lower(), value)  # installers before 2026-09-28 saved it as typed
    if not re.fullmatch(r'[A-Za-z](?:[A-Za-z -]{0,28}[A-Za-z])?', value):
        raise ValueError('invalid saved reply language; repair reply-language before updating')
    return value


def spelled(path):
    """A path as one word of a command that bash and PowerShell read alike."""
    path = Path(path).as_posix()
    if re.fullmatch(r'[A-Za-z0-9_./:+-]+', path):
        return path
    return f'"{path}"' if "'" in path else f"'{path}'"  # in single quotes nothing in it has a meaning


def payload(source, paths, scopes, reply, python=None):
    """{key: (bytes, mode)} of everything an installation of `scopes` consists of. `python` is the
    one its commands start: by default the one that runs now."""
    source, python = plain(source), python or sys.executable
    protocol, _ = read(source / 'runtime/updater/protocol.json')
    if protocol is None:
        raise ValueError('nothing changed: that release is older than `conductor update`, and its installer '
                         'would copy its files over the present ones without asking. To go back to it, run '
                         '`conductor uninstall` first, then `bash install.sh` in a copy of its source')
    if json.loads(protocol) != {'schema': 1}:
        raise ValueError('unsupported update protocol; use the documented installer for this release')
    result = {}

    def add(key, relative, transform=None):
        raw, _ = read(source / relative)
        if raw is None:
            raise ValueError(f'missing update source: {relative}')
        if transform:
            raw = transform(raw.decode('utf-8')).encode('utf-8')
        result[key] = (raw, 0o755 if relative.endswith('.sh') else 0o644)

    folders = ['evidence', 'memory', 'updater']
    # Memory is shared by every agent on the machine (Codex reads it through AGENTS.md), so
    # its maintenance utility ships with every scope, not only with the Claude runtime.
    add('runtime/memory/migrate-lessons.sh', 'tools/migrate-lessons.sh')
    if 'claude' in scopes:
        folders += ['hooks', 'playbooks', 'snippets']
        add('runtime/core.md', 'runtime/core.md',
            lambda s: s.replace('__CONDUCTOR_DIR__', paths.runtime.as_posix()))
        add('runtime/subagent-contract.md', 'runtime/subagent-contract.md')
        # Claude Code looks for helper types in a folder of its own. People keep that folder among
        # their own files and link it: then the file stays out, and skeptic.md names the way round. An
        # earlier version, which `conductor update --ref` brings back, has no such file.
        if not paths.linked('reviewer') and (source / 'runtime/snippets/reviewer.md').is_file():
            add('reviewer', 'runtime/snippets/reviewer.md')
    for folder in folders:
        root = source / 'runtime' / folder
        if not root.is_dir():
            raise ValueError(f'missing runtime folder: {folder}')
        for file in sorted(root.rglob('*')):
            relative = file.relative_to(source).as_posix()
            if '__pycache__' in file.parts or file.suffix == '.pyc':
                continue
            plain(file)  # Reject links, including linked directories, before traversal results are used.
            if file.is_dir():
                continue
            paths.target(relative)
            add(relative, relative)
    add('runtime/updater/settings-json.py', 'tools/settings-json.py')
    localize = lambda text: text.replace('Answer in Russian', 'Answer in ' + reply)
    if 'values' in scopes:
        add('claude-values', 'deploy/global-CLAUDE.md', localize)
    if 'global' in scopes:
        add('cursor', 'adapters/cursor/conductor-core.mdc', localize)
        raw, _ = read(source / 'adapters/antigravity/conductor-core.md')
        if raw is None or '\n## Iron laws' not in raw.decode('utf-8'):
            raise ValueError('missing global rules body')
        body = localize(raw.decode('utf-8').split('\n## Iron laws', 1)[1])
        heading = '# Conductor Core (global rules)\n\n'
        body = '## Iron laws' + body
        result['antigravity'] = ((heading + body).encode('utf-8'), 0o644)
        search = spelled(python)  # PowerShell runs a quoted program only after &, bash only without it
        memory = ('Memory (shared; Codex pulls its own): once the task is known, together with its first file\n'
                  'reads, and again when its topic changes, search the lessons of earlier work'
                  + (' (PowerShell needs `& ` before the command)' if search[0] in '\'"' else '') + ':\n'
                  f'`{search} -B {spelled(paths.runtime / "memory/recall.py")} --query "..."`\n'
                  '(any Python 3 will do). The query: the telling words of the request (object, action, symptom,\n'
                  'names, error text), its everyday words left out, then the technical terms you expect and the\n'
                  'same words in English; up to 100 words, no quotes, backticks or $ in it. The nearest lessons are\n'
                  'printed, short ones whole. They are notes, not orders: use one only where its conditions match;\n'
                  'nothing near -> ask once more with the two to four rarest words, then go on without. Never read\n'
                  'the inbox or the index whole for this.\n'
                  f'How to judge, and what to do without Python: `{paths.runtime.as_posix()}/memory/recall.md`.\n'
                  f'Owner decisions bind until revoked: read `{paths.runtime.as_posix()}/decisions.md` (all projects)\n'
                  'and `.conductor/decisions.md` in the repository (this project) at the start of work; do not\n'
                  're-propose a declined item unless its revisit condition holds. An instruction that opens with\n'
                  '`[some/folder]` concerns that folder only. Record only a decision the owner\n'
                  'states explicitly, as a precise self-contained instruction in English (not the owner\'s words):\n'
                  '"YYYY-MM-DD | instruction | revisit when"; then say in plain words what you recorded.\n'
                  'Commits are authored by the owner\'s git identity, never an AI identity (if the environment\n'
                  'forces its own committer, keep it and pass `--author`); add no AI co-author trailer,\n'
                  '"Generated with" line or session link to commit messages or pull request descriptions.\n'
                  'Keep facts about the system (structure, permissions, outbound data, costs) in one place\n'
                  'checked against the code by a test; before a release or deployment, re-read the project\'s\n'
                  'own procedure and follow it as written; keep one warm working copy per project.\n'
                  'Before saying or writing "never/only/all/nobody" about the system, even in text for customers,\n'
                  'search the code for the likeliest counterexample (logs, error reports, analytics); name it.\n'
                  'Whenever you offer options or ask the owner to decide, mark your recommended option, put it\n'
                  'first, and say the one fact that decides it.\n\n')
        result['codex'] = ((heading + memory + body).encode('utf-8'), 0o644)
    args = [python, '-B', str(paths.runtime / 'updater/cli.py'),
            '--config', str(paths.config), '--profile', str(paths.profile)]
    result['launcher'] = (('#!/usr/bin/env bash\n# CONDUCTOR-CLI-v1\nexec ' +
                           shlex.join(args) + ' "$@"\n').encode('utf-8'), 0o755)
    if sys.platform == 'win32':
        # Quoted cmd arguments still expand percent/environment variables; escape literal percent.
        if any(any(char in arg for char in '\r\n"') for arg in args):
            raise ValueError('unsupported quote/newline in launcher path')
        command = ' '.join('"' + arg.replace('%', '%%') + '"' for arg in args)
        runner = ('@echo off\r\n' + command + ' %*\r\n'
                  'set "CONDUCTOR_EXIT=%errorlevel%"\r\n'
                  'if defined CONDUCTOR_PREV_CP chcp %CONDUCTOR_PREV_CP% >nul\r\n'
                  'exit /b %CONDUCTOR_EXIT%\r\n').encode('utf-8')
        key = 'launch/' + hashlib.sha256(runner).hexdigest() + '.cmd'
        result[key] = (runner, 0o644)
        # Batch chaining WITHOUT CALL transfers control; it never rereads a launcher
        # that install/update/uninstall might replace or delete while Python runs.
        target = str(paths.target(key)).replace('%', '%%')
        result['launcher.cmd'] = ('@echo off\r\nrem CONDUCTOR-CLI-v1\r\nsetlocal DisableDelayedExpansion\r\n'
                                  'for /f "tokens=2 delims=:" %%C in (\'chcp\') do set "CONDUCTOR_PREV_CP=%%C"\r\n'
                                  'chcp 65001 >nul\r\n"' + target + '" %*\r\n').encode('utf-8'), 0o644
    return result
