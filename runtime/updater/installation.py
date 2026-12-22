"""Installation ownership, update preflight and verified transactional publication."""
import importlib.util
import json
import os
import re
import shutil
from pathlib import Path
import subprocess
import sys

from payload import language, payload
from transaction import Paths, Transaction, digest, read, rollback, write
from recovery import unique_object


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def load_state(paths, optional=False):
    raw, _ = read(paths.target('state'))
    if raw is None and optional:
        return {'schema': 1, 'scopes': [], 'files': {}, 'revision': None}
    if raw is None:
        raise ValueError('installation is not registered; run the new installer once')
    try:
        state = json.loads(raw, object_pairs_hook=unique_object)
        if type(state['schema']) is not int or state['schema'] != 1 or not isinstance(state['files'], dict) or len(state['files']) > 2000:
            raise ValueError('invalid installation state')
        if state['revision'] is not None and (not isinstance(state['revision'], str) or
                                              not re.fullmatch(r'[a-f0-9]{40}', state['revision'])):
            raise ValueError('invalid installation state revision')
        scopes = state['scopes']
        if not isinstance(scopes, list) or not scopes or any(s not in ('claude', 'global', 'values') for s in scopes):
            raise ValueError('invalid installed components')
        if 'reviewer' in state['files'] and paths.linked('reviewer'):
            del state['files']['reviewer']  # its folder was moved elsewhere since: no longer ours
        for key, entry in state['files'].items():
            paths.target(key)
            if key in ('state', 'settings', 'language', 'cursor-settings', 'antigravity-settings',
                       'lesson-inbox', 'gitconfig', 'gitconfig-xdg') or key.startswith(('lesson/', 'legacy/')):
                raise ValueError('invalid state ownership')
            if not isinstance(entry['sha256'], str) or not re.fullmatch(r'[a-f0-9]{64}', entry['sha256']):
                raise ValueError('invalid ownership hash')
            if type(entry['mode']) is not int or not 0 <= entry['mode'] <= 0o777:
                raise ValueError('invalid ownership mode')
        return state
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('invalid installation state; nothing updated') from exc


def incomplete(paths, state):
    """What to do about a file that a release puts where the release before it never wrote: the update
    to it is carried out by the older one. None when nothing is missing."""
    if 'claude' not in state['scopes'] or 'reviewer' in state['files'] or paths.linked('reviewer'):
        return None
    place = paths.named('reviewer')
    if read(place)[0] not in (None, read(paths.runtime / 'snippets/reviewer.md')[0]):
        return (f'the light reviewer is not installed: Conductor has no record of writing the file {place}, and '
                'updates stop at it. Rename or move that file, then run `conductor update`')
    return ('run `conductor update` once more: this release adds a light reviewer '
            f'({place}), a place the previous one did not know')


def settings_audit(paths):
    helper = paths.runtime / 'updater/settings-json.py'
    spec = importlib.util.spec_from_file_location('conductor_settings', helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    raw, _ = read(paths.target('settings'))
    data = json.loads(raw, object_pairs_hook=unique_object) if raw else {}
    errors = module.audit(data, paths.runtime.as_posix(), 'bash') if isinstance(data, dict) else ['not an object']
    if errors:
        raise ValueError('Conductor hook settings differ; preserve them for manual review: ' + '; '.join(errors))


def moved_registration(paths, source, raw):
    """The old Conductor folder when the hook registrations are complete and untouched but
    point somewhere else, else None. Decided by the SOURCE module: the installed copy may
    predate this check."""
    from deployment import settings_module, settings_object
    helper = settings_module(source)
    if raw is None or not hasattr(helper, 'relocated'):
        return None
    try:
        return helper.relocated(settings_object(raw), paths.runtime.as_posix(), 'bash')
    except (ValueError, TypeError):
        return None


def unmanaged(paths, key):
    """The refusal to write over a file that Conductor has no record of, with the way out of it."""
    return ValueError(f'unmanaged file would be overwritten: {key} ({paths.target(key)}); nothing changed. '
                      'Conductor has no record of writing it. Move it away, or run the installer with '
                      '--replace-modified (PowerShell: -ReplaceModified), which saves it as a copy first')


def record(payload_files):
    return {key: {'sha256': digest(value[0]), 'mode': value[1]} for key, value in payload_files.items()}


class UpdatePlan(dict):
    """Changes plus the exact observations that authorized them."""
    def __init__(self, expected):
        super().__init__()
        self.expected = expected
        self.replaced = []  # changed managed files the user asked to replace
        self.released = []  # changed personal files left alone and no longer recorded
        self.moved_from = None  # folder the copied hook registrations pointed to


def register(paths, source, scopes):
    """Called by an explicit installer AFTER it has deployed and checked its component."""
    previous = load_state(paths, optional=True)
    desired = payload(source, paths, scopes, language(paths))
    delivery = {}
    for key, value in desired.items():
        actual, _ = read(paths.target(key))
        if key.startswith(('runtime/updater/', 'launcher', 'launch/')):
            old = previous['files'].get(key)
            if key.startswith('launcher') and actual is not None and (
                    old is None or digest(actual) != old['sha256']):
                raise ValueError(f'existing unmanaged or modified command: {key}')
            delivery[key] = value
        elif actual != value[0]:
            raise ValueError(f'installer did not deploy expected content: {key}')
    previous['scopes'] = sorted(set(previous['scopes']) | set(scopes))
    registered = record(desired)
    for key in registered.keys() - delivery.keys():
        registered[key]['mode'] = read(paths.target(key))[1]
    previous['files'].update(registered)
    previous['revision'] = None  # Local source, possibly dirty: never label it a published commit.
    delivery['state'] = (encode(previous), 0o600)
    Transaction(paths, delivery).apply(lambda: None)


def prepare(paths, source, revision, *, restore_missing=False, replace_modified=False, keep_values=False):
    """An update calls this with no options: any managed file that is missing or differs from
    the record stops it, and nothing is written. Two things do not: a file that holds what this
    update would write there (a folder shared with a computer that was updated first), and a
    deleted reviewer. The user left that one out: it stays recorded and away until an explicit
    install puts it back. An explicit install may pass:

    restore_missing   put back what the record lists but the disk lacks (a Conductor folder
                      copied to another computer brings the record without the files outside
                      that folder). Nothing is overwritten by it.
    replace_modified  the user asked to replace managed files they changed; the plan lists
                      them in .replaced so the caller can save readable copies.
    keep_values       the user keeps their changed personal CLAUDE.md. It is never replaced,
                      not even by replace_modified: it is released from the record (.released)
                      and later updates neither touch it nor stop because of it.
    """
    state = load_state(paths)
    reply = language(paths)
    desired = payload(source, paths, state['scopes'], reply)
    observed = {key: read(paths.target(key)) for key in ('state', 'language', 'settings')}
    replaced, released, left_out = [], [], {}
    for key, entry in state['files'].items():
        current = read(paths.target(key))
        observed[key] = current
        if current[0] is None:
            if restore_missing:
                continue
            if key == 'reviewer':
                if desired.pop(key, None):
                    left_out[key] = entry
                continue
            raise ValueError(f'missing managed file: {key} ({paths.target(key)}); no files updated. '
                             'Run the installer again to restore it')
        if digest(current[0]) != entry['sha256'] or (os.name != 'nt' and current[1] != entry['mode']):
            wanted = desired.get(key)
            if wanted and current[0] == wanted[0] and (os.name == 'nt' or current[1] == wanted[1]):
                continue
            if key == 'claude-values':
                if keep_values or replace_modified:
                    released.append(key)
                    continue
                raise ValueError(f'locally modified managed file: {key} ({paths.target(key)}); no files '
                                 'updated. It is your personal CLAUDE.md and is never replaced: run the '
                                 'installer again with --skip-global-md (PowerShell: -SkipGlobalMd) to keep it')
            if replace_modified:
                replaced.append(key)
                continue
            raise ValueError(f'locally modified managed file: {key} ({paths.target(key)}); no files '
                             'updated. To save your version as a copy and install the current file, run '
                             'the installer again with --replace-modified (PowerShell: -ReplaceModified)')
    for key in released:
        desired.pop(key, None)
    moved_from = None
    if 'claude' in state['scopes'] and not (restore_missing and observed['settings'][0] is None):
        # A missing settings file has no registration to protect; the installer writes one.
        try:
            settings_audit(paths)
        except ValueError:
            # A settings file copied from another computer or profile registers the same
            # hooks under the old folder. That is a move, not a user's edit: an explicit
            # install re-registers them. Any other difference still stops here.
            moved_from = restore_missing and moved_registration(paths, source, observed['settings'][0])
            if not moved_from:
                raise
    changes = UpdatePlan(observed)
    if 'claude' in state['scopes']:
        # The installed module has just confirmed the registration is ours and intact. A new
        # release may change its shape (a new SessionStart source, a new event); verify()
        # audits with the NEW module after apply, so re-render with it here. Already-correct
        # settings stay byte-for-byte untouched.
        from deployment import drop_strays, settings_module, settings_object
        helper = settings_module(source)
        raw, mode = observed['settings']
        value = settings_object(raw)
        strays = drop_strays(value, desired)
        try:
            stale = helper.audit(value, paths.runtime.as_posix(), 'bash', exact=True)
        except TypeError:  # an older source module (explicit --ref) has no exact audit
            stale = helper.audit(value, paths.runtime.as_posix(), 'bash')
        if stale:
            try:
                helper.install(value, paths.runtime.as_posix(), 'bash')
            except SystemExit as exc:
                raise ValueError(str(exc)) from exc
        if stale or strays:
            changes['settings'] = (encode(value), mode)
    for key, value in desired.items():
        current = observed.get(key, read(paths.target(key)))
        if key not in state['files'] and current[0] not in (None, value[0]):
            if not replace_modified:
                raise unmanaged(paths, key)
            replaced.append(key)
        observed[key] = current
        if current[0] != value[0] or (os.name != 'nt' and current[1] != value[1]):
            changes[key] = value
    for key in state['files'].keys() - desired.keys():
        if not key.startswith('launch/') and key not in released and key not in left_out:
            changes[key] = (None, 0o644)
    new_state = dict(state, files=record(desired) | left_out, revision=revision)
    if released:
        new_state['scopes'] = [scope for scope in state['scopes'] if scope != 'values']
    changes.replaced, changes.released, changes.moved_from = replaced, released, moved_from
    if new_state != state:
        changes['state'] = (encode(new_state), 0o600)
    from legacy import plan_legacy
    plan_legacy(paths, changes)
    return changes


def verify(paths, scopes=None):
    """Execute installed public entrypoints, not merely syntax/marker checks."""
    for relative, args in (('updater/cli.py', ['--help']), ('memory/recall.py', ['--help']),
                           ('evidence/cli.py', ['--help'])):
        result = subprocess.run([sys.executable, '-B', str(paths.runtime / relative), *args],
                                capture_output=True, timeout=20)
        if result.returncode != 0 or b'usage:' not in result.stdout.lower():
            raise ValueError(f'installed command smoke test failed: {relative} (exit {result.returncode})')
    if scopes is None:
        scopes = load_state(paths)['scopes']
    if 'claude' in scopes:
        settings_audit(paths)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(paths.config))
        result = run_script(paths.runtime / 'hooks/session-start.sh', env=env, capture_output=True, timeout=20)
        if result.returncode or b'CONDUCTOR-CORE-v1-7f3a' not in result.stdout:
            raise ValueError(f'installed session hook smoke test failed (exit {result.returncode})')


def bash_command():
    if os.name == 'nt':
        git = shutil.which('git')
        if git:
            executable = Path(git).resolve()
            for folder in executable.parents[:3]:
                candidate = folder / 'bin/bash.exe'
                if (folder / 'cmd/git.exe').is_file() and candidate.is_file():
                    return str(candidate)
        raise ValueError('Git for Windows with Git Bash is required; WSL bash is not supported')
    shell = shutil.which('bash')
    if shell is None:
        raise ValueError('Bash is required to verify the installed Claude hooks')
    return shell


def run_script(script, *args, env, **options):
    """A shell script, started by its path. Git Bash takes a ' in an argument that a Windows program hands to
    it for a quote (a user called O'Brien), so the path travels in the environment."""
    env = {key: value for key, value in env.items() if key != 'BASH_ENV'} | {'CONDUCTOR_SCRIPT': Path(script).as_posix()}
    return subprocess.run([bash_command(), '--noprofile', '--norc', '-c',
                           'exec "$BASH" --noprofile --norc "$CONDUCTOR_SCRIPT" "$@"', 'bash', *args], env=env, **options)


def apply_update(paths, changes):
    return Transaction(paths, changes, expected=changes.expected).apply(lambda: verify(paths))


def remove_launchers(paths, dry_run=False):
    state = load_state(paths, optional=True)
    for key in ('launcher', 'launcher.cmd'):
        old = state['files'].get(key)
        current = read(paths.target(key))
        if current[0] is None:
            continue
        if old is None or digest(current[0]) != old['sha256']:
            print(f'Preserved unrecognized or modified command: {paths.target(key)}')
            continue
        if not dry_run:
            if read(paths.target(key)) != current:
                raise ValueError(f'command changed during removal: {key}')
            paths.target(key).unlink()
        print(f'{"Would remove" if dry_run else "Removed"} managed command: {paths.target(key)}')
