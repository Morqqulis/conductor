"""Remove verified Conductor payload, not the directory containing private memory."""
import os
from pathlib import Path
import re
import shlex

from deployment import settings_module, settings_object
from installation import UpdatePlan, encode, load_state
from legacy import plan_legacy
from migration import LANGUAGE_TOKEN
from payload import payload
from transaction import LIMIT, Transaction, digest, plain, read

SOURCE = Path(__file__).resolve().parents[2]
OUTSIDE = ('launcher', 'launcher.cmd', 'codex', 'antigravity')  # installed outside the Conductor folder
MARKS = (b'CONDUCTOR-CLI-v1', b'# Conductor Core')  # a file to name; no proof of who wrote the rest of it
PROGRAMS = ('core.md', 'subagent-contract.md', 'hooks', 'playbooks', 'snippets', 'evidence', 'memory',
            'updater', 'adapters')


def programs_in(runtime):
    """Whether the folder holds program files of some Conductor copy. An earlier removal leaves
    the private files there, and its own emptied folders."""
    found = (file for name in PROGRAMS for file in (runtime / name, *(runtime / name).rglob('*')))
    return any(os.path.lexists(file) and not file.is_dir() and '__pycache__' not in file.parts for file in found)


def gone(script, profile):
    """Whether a script registered in some settings is not there any more. A path that only the
    shell can read counts as there."""
    script = re.sub(r'^(?:~|\$HOME|\$\{HOME\})(?=/)', lambda _: profile.as_posix(), script)
    if os.name == 'nt':  # Git Bash writes C:/x as /c/x
        script = re.sub(r'^/([A-Za-z])/', r'\1:/', script)
    return not re.search('[$%`]', script) and Path(script).is_absolute() and not os.path.lexists(script)


def look(path, unread):
    """(bytes, mode, whether it may be changed) where Conductor may never have been. People keep
    such files in a folder of their own and link them: a link is looked through, never changed. A
    file that cannot be opened stops nothing: it goes to `unread`, to be named."""
    try:
        try:
            return *read(path), True
        except ValueError:
            with open(path, 'rb') as stream:
                return stream.read(LIMIT), 0o644, False
    except FileNotFoundError:  # a link that leads nowhere
        return None, 0o644, False
    except OSError as exc:
        unread.append(f'{path} ({exc.strerror})')
        return None, 0o644, False


def python_of(launcher):
    """The Python that an installed command starts; it need not be the one that runs now."""
    line = re.search(rb'^exec (.+)$', launcher or b'', re.M)
    try:
        return shlex.split(line[1].decode('utf-8'))[0] if line else None
    except (IndexError, ValueError):  # not a line that we wrote
        return None


def plan_outside(paths, changes):
    """The installation's folder was deleted by hand, its record with it: what it had put elsewhere
    goes when it is provably untouched, and is named in `changes.left` when it is not."""
    current = {key: look(paths.named(key), changes.unread) for key in OUTSIDE}
    python, installed = python_of(current['launcher'][0]), {}

    def untouched(key):
        """Whether the file is byte for byte what this source installs, in the language it names."""
        data = current[key][0]
        reply = LANGUAGE_TOKEN.search((data or b'').decode('utf-8', 'replace'))
        reply = reply[1] if reply else 'Russian'
        if reply not in installed:
            try:
                installed[reply] = payload(SOURCE, paths, ['claude', 'global'], reply, python)
            except (OSError, ValueError):  # not run from a complete source
                installed[reply] = {}
        return data is not None and installed[reply].get(key, (None,))[0] == data

    # The command and the Codex rules name the very folder they belong to. Without that proof the
    # files beside them may be in use by a living installation in another folder.
    ours = untouched('launcher') or untouched('codex')
    for key, (data, mode, free) in current.items():
        if data is None:
            continue
        if free and ours and untouched(key):
            changes.expected[key] = (data, mode)
            changes[key] = (None, 0o644)
        elif any(mark in data for mark in MARKS):
            changes.left.append(paths.named(key))


def prepare_removal(paths, *, keep_lessons=True):
    state = load_state(paths, optional=True)
    recorded = bool(state['scopes'])
    observed = {key: read(paths.target(key)) for key in ('state', 'language')}
    changes = UpdatePlan(observed)
    changes.scopes, changes.left, changes.unread = state['scopes'], [], []
    if not recorded:
        # No installation here at all, the private files an earlier removal kept, or a folder deleted
        # by hand: what is left to do is remove hooks whose files are gone, what the installation put
        # outside its folder, and the lessons when asked. Program files without a record are
        # somebody's unknown copy: they are named, never touched.
        if programs_in(paths.runtime):
            raise ValueError('installation is not registered; unknown files preserved. Use the matching installer/source to recover registration first')
        plan_outside(paths, changes)
    for key, entry in state['files'].items():
        current = read(paths.target(key))
        observed[key] = current
        if key == 'claude-values' or key.startswith('launch/'):
            continue  # Personal values may have gained RTK/Graphify additions; never delete.
        if current[0] is None:
            # Already gone (deleted by hand, or the record came from another computer):
            # nothing to remove and nothing of the user's to protect.
            changes[key] = (None, 0o644)
            continue
        if digest(current[0]) != entry['sha256'] or (os.name != 'nt' and current[1] != entry['mode']):
            raise ValueError(f'locally modified managed file: {key} ({paths.target(key)}); nothing removed. '
                             'Restore it or delete it yourself, or run the installer with '
                             '--replace-modified first, then remove again')
        changes[key] = (None, 0o644)
    helper = settings_module(SOURCE)

    def ours(hook):
        """Every Conductor hook of a recorded installation; else only one whose script is gone: the
        others belong to another copy, in use."""
        return helper.owns_hook(hook) and (recorded or gone(helper.owned_script(hook['command']), paths.profile))

    for key in ('settings', 'cursor-settings', 'antigravity-settings'):
        file = paths.named(key)
        raw, mode, free = (*read(file), True) if recorded else look(file, changes.unread)
        if raw is None or b'conductor' not in raw.lower():
            continue  # nothing of Conductor's in it, whatever it holds
        try:
            value = settings_object(raw)
        except ValueError as exc:
            raise ValueError(f'{file} is not readable as JSON ({exc}); nothing removed') from exc
        changed = helper.strip(value, ours)
        gate = value.get('conductor-commit-gate')
        if key == 'antigravity-settings' and isinstance(gate, dict) and ours(gate):
            del value['conductor-commit-gate']
            changed += 1
        if changed:
            observed[key] = (raw, mode) if free else read(file)  # refuses a link by name
            changes[key] = (encode(value), mode)
    if not keep_lessons:
        keys = ['lesson-inbox']
        store = plain(paths.runtime / 'lessons')
        if store.exists():
            if not store.is_dir():
                raise ValueError('lesson store is not a directory; preserved')
            for file in sorted(store.rglob('*')):
                plain(file)
                if not file.is_dir():
                    keys.append('lesson/' + file.relative_to(store).as_posix())
        for key in keys:
            value = read(paths.target(key))
            observed[key] = value
            if value[0] is not None:
                changes[key] = (None, 0o644)
    if not recorded:
        # The first versions pointed a setting of git at the folder; git complains about it now.
        texts = [look(paths.named(key), changes.unread)[0] or b'' for key in ('gitconfig', 'gitconfig-xdg')]
        if any(re.search(rb'(?i)conductor[/\\]+git-template', text) for text in texts):
            plan_legacy(paths, changes)
        return changes
    if observed['language'][0] is not None:
        changes['language'] = (None, 0o644)
    changes['state'] = (None, 0o600)
    plan_legacy(paths, changes)
    return changes


def apply_removal(paths, plan):
    def verify():
        for key, (data, mode) in plan.items():
            if key != 'state' and read(paths.target(key))[0] != data:
                raise ValueError(f'uninstall verification failed: {key}')
    return Transaction(paths, plan, expected=plan.expected).apply(verify)
