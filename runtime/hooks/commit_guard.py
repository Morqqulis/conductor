#!/usr/bin/env python3
"""Commit guard: refuse a `git commit` / `git push` that would run after a failed step.

Run by commit-guard.sh before every Bash or PowerShell tool call that mentions git and commit
or push (PreToolUse). It reads only the command line; it runs nothing and knows no project.

Why it exists. Lessons kept recording the same accident: a check went red and the commit
or push in the SAME command ran anyway, because of how the two were joined -

    lint; git commit -m x                  ";" runs the commit whatever lint returned
    lint | tail -3 && git commit -m x      "&&" sees the exit status of tail, not of lint
    set -e; lint && echo ok; git commit    set -e does not stop on a failure inside "&&"
    lint || true; git commit -m x

A rule in the text did not stop it; this does, at the moment of the commit.

What is refused. Reading the command up to its first `git commit` or `git push`: every
step before it that is not plainly harmless (cd, echo, git add ...) must be able to STOP
the commit when it fails. A step can, when
  - it is the last command of its pipeline, or `set -o pipefail` came earlier; and
  - it is joined to the commit by `&&` all the way; or it ends its own line (or `;` part)
    while `set -e` is on.
Anything else is refused with one line naming the step and the reason. The fix is always
the same: run the step on its own and read its result, or join with `&&` and no pipe.

Second duty (commit_author.py): a `git commit` that would name an AI as its author or co-author
is refused too - the commit belongs to the person the session works for. Turn that part alone
off with CONDUCTOR_COMMIT_IDENTITY=0. A command for the PowerShell tool gets this duty alone:
the other two know Bash only.

Third duty (review_reminder.py): next to a large push to the main branch that nobody
independent has read, one line about the reviewer. It refuses nothing. Turn that part alone
off with CONDUCTOR_REVIEW_REMINDER=0.

Fails OPEN: the first duty allows a command it cannot follow (if/for/while, a subshell, a
function, `$(...)`, an unfinished quote), and both allow a commit hidden inside `bash -c`,
`eval` or a script. This is a net under the common accident, not a wall against intent.
"""
import json
import os
import re
import sys

from bash_reader import Reader, Unreadable, first_word, git_subcommand

HARMLESS = {'cd', 'pushd', 'popd', 'export', 'unset', 'echo', 'printf', 'pwd', 'true', ':',
            'sleep', 'mkdir', 'touch', 'ls', 'date', 'set', 'umask', 'wait', 'read', 'local',
            'cat'}
HARMLESS_GIT = {'add', 'status', 'log', 'branch', 'rev-parse', 'config', 'stash', 'checkout',
                'switch', 'fetch', 'remote', 'show', 'tag', 'mv', 'rm', 'restore', 'reset',
                'merge-base', 'ls-files', 'describe', 'worktree', 'update-ref', 'symbolic-ref'}
KEYWORDS = {'if', 'then', 'else', 'elif', 'fi', 'for', 'while', 'until', 'do', 'done', 'case',
            'esac', 'function', 'select', 'time', '!', '{', '}', '[[', 'coproc', 'eval', 'exec'}


def harmless(words):
    name = first_word(words)
    if name is None:  # only assignments: FOO=bar
        return True
    if name in HARMLESS:
        return True
    sub = git_subcommand(words)
    if sub in HARMLESS_GIT:
        return True
    if sub == 'diff':  # a plain diff shows; with these options it is a check
        return not any(word in ('--exit-code', '--check', '--quiet') for word in words)
    return False


def set_flags(words, errexit, pipefail):
    """errexit / pipefail after a `set ...` command."""
    index = 1
    while index < len(words):
        word = words[index]
        if word in ('-o', '+o') and index + 1 < len(words):
            name, on = words[index + 1], word == '-o'
            errexit = on if name == 'errexit' else errexit
            pipefail = on if name == 'pipefail' else pipefail
            index += 2
            continue
        if re.fullmatch(r'[-+][A-Za-z]+', word):
            if 'e' in word:
                errexit = word[0] == '-'
            if word.endswith('o') and index + 1 < len(words):
                name, on = words[index + 1], word[0] == '-'
                errexit = on if name == 'errexit' else errexit
                pipefail = on if name == 'pipefail' else pipefail
                index += 1
        index += 1
    return errexit, pipefail


def verdict(command):
    """None when the commit may run, else one sentence naming the step that cannot stop it."""
    try:
        parts = list(Reader(command).commands())
    except Unreadable:
        return None
    if not parts or parts[-1][1] != 'HERE':
        return None  # no commit or push at command position
    target = parts[-1][0]
    action = git_subcommand(target)
    prefix = parts[:-1]
    if any(first_word(words) in KEYWORDS for words, _ in prefix):
        return None
    errexit = pipefail = False
    # Walk the prefix list by list (a list ends at ';' or '&'); the last list holds the commit.
    index = 0
    while index < len(prefix):
        end = index
        while end < len(prefix) and prefix[end][1] not in (';', '&'):
            end += 1
        final = end >= len(prefix)          # this list runs into the commit itself
        members = prefix[index:end + (0 if final else 1)]
        for position, (words, operator) in enumerate(members):
            if first_word(words) == 'set':
                errexit, pipefail = set_flags(words, errexit, pipefail)
            if harmless(words):
                continue
            shown = ' '.join(words)[:80]
            later = [op for _, op in members[position:]]
            if operator == '|' and not pipefail:
                return (f'`{shown}` feeds a pipe, so what "&&" or the shell sees is the exit status '
                        f'of the command after the pipe, not of this one')
            if final:
                broken = [op for op in later if op not in ('&&', '|')]
                if broken:
                    return f'`{shown}` is joined by "{broken[0]}", which runs the {action} whether it failed or not'
                continue
            tail = [op for op in later[:-1] if op != '|']
            closing = later[-1]
            if closing == '&':
                return f'`{shown}` runs in the background ("&"): the {action} does not wait for its result'
            if tail:
                return (f'`{shown}` is followed by "{tail[0]}" inside its own line, so its failure does '
                        f'not end the command' + (' - "set -e" does not act there' if errexit else ''))
            if not errexit:
                return (f'`{shown}` is followed by ";" or a new line, which runs the {action} '
                        f'whether it failed or not')
        index = end + 1
    return None


def deny(reason):
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': f'Conductor commit guard: nothing was run. {reason}'}}))


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read() or b'{}')  # bytes: UTF-8 whatever the system code page
        shell = payload.get('tool_name')
        if shell not in ('Bash', 'PowerShell'):
            return 0
        command = (payload.get('tool_input') or {}).get('command')
        if not isinstance(command, str) or len(command) > 200000:
            return 0
        reason = verdict(command) if shell == 'Bash' else None
        if reason:
            deny(f'{reason}. Run that step as its own command and read its result first, or join '
                 f'every step to the git command with "&&" and no pipe (or after "set -o pipefail").')
            return 0
        if os.environ.get('CONDUCTOR_COMMIT_IDENTITY', '1') != '0':
            import commit_author
            cwd = payload.get('cwd') if isinstance(payload.get('cwd'), str) else None
            reason = commit_author.verdict(command, cwd, shell)
            if reason:
                deny(f'This commit is refused because {reason}.')
                return 0
        if shell == 'Bash' and os.environ.get('CONDUCTOR_REVIEW_REMINDER', '1') != '0' and 'push' in command:
            import review_reminder
            line = review_reminder.reminder(command, payload)
            if line:
                print(json.dumps({'hookSpecificOutput': {
                    'hookEventName': 'PreToolUse', 'additionalContext': line}}))
    except Exception:  # noqa: BLE001 - this helper never blocks a command by breaking
        pass
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
