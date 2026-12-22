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

Second duty (identity_verdict below): a `git commit` that would name an AI as its author or
co-author is refused too - the commit belongs to the person the session works for. Turn
that part alone off with CONDUCTOR_COMMIT_IDENTITY=0. A command for the PowerShell tool gets
this duty alone (powershell_reader.py finds the commit in it): the other two know Bash only.

Third duty (review_reminder.py): next to a large push to the main branch that nobody
independent has read, one line about the reviewer. It refuses nothing. Turn that part alone
off with CONDUCTOR_REVIEW_REMINDER=0.

Fails OPEN: a command this reader cannot follow (if/for/while, a subshell, a function,
eval, an unfinished quote) is allowed, as is a commit hidden inside `bash -c`, `$(...)` or
a script. This is a net under the common accident, not a wall against intent.
"""
import json
import re
import sys

HARMLESS = {'cd', 'pushd', 'popd', 'export', 'unset', 'echo', 'printf', 'pwd', 'true', ':',
            'sleep', 'mkdir', 'touch', 'ls', 'date', 'set', 'umask', 'wait', 'read', 'local',
            'cat'}
HARMLESS_GIT = {'add', 'status', 'log', 'branch', 'rev-parse', 'config', 'stash', 'checkout',
                'switch', 'fetch', 'remote', 'show', 'tag', 'mv', 'rm', 'restore', 'reset',
                'merge-base', 'ls-files', 'describe', 'worktree', 'update-ref', 'symbolic-ref'}
KEYWORDS = {'if', 'then', 'else', 'elif', 'fi', 'for', 'while', 'until', 'do', 'done', 'case',
            'esac', 'function', 'select', 'time', '!', '{', '}', '[[', 'coproc', 'eval', 'exec'}
GIT_VALUE_OPTIONS = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--exec-path',
                     '--super-prefix', '--config-env'}
ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\+?=')


class Unreadable(Exception):
    """The command uses shell this reader does not follow: the guard stays out of it."""


def git_subcommand(words):
    """('commit' | 'push' | another subcommand | None) for a simple command's words so far."""
    index = 0
    while index < len(words) and ASSIGNMENT.match(words[index]):
        index += 1
    if index >= len(words):
        return None
    name = words[index].replace('\\', '/').rsplit('/', 1)[-1].lower()
    if name not in ('git', 'git.exe'):
        return None
    index += 1
    while index < len(words) and words[index].startswith('-'):
        index += 2 if words[index] in GIT_VALUE_OPTIONS else 1
    return words[index] if index < len(words) else None


def first_word(words):
    for word in words:
        if not ASSIGNMENT.match(word):
            return word
    return None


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


class Reader:
    """Splits a command line into simple commands and the operators between them, far enough
    to reach the first `git commit` / `git push` at command position."""

    def __init__(self, text):
        self.text = text
        self.at = 0
        self.pending = []  # heredoc delimiters whose bodies start at the next newline

    def word(self):
        """Read one word starting at self.at (quotes and substitutions included)."""
        text, start, depth = self.text, self.at, 0
        out = []
        while self.at < len(text):
            char = text[self.at]
            if char == '\\':
                if text[self.at + 1:self.at + 2] == '\n':
                    self.at += 2
                    continue
                out.append(text[self.at + 1:self.at + 2])
                self.at += 2
            elif char == "'":
                end = text.find("'", self.at + 1)
                if end < 0:
                    raise Unreadable('quote')
                out.append(text[self.at + 1:end])
                self.at = end + 1
            elif char == '"':
                self.at += 1
                while True:
                    if self.at >= len(text):
                        raise Unreadable('quote')
                    inner = text[self.at]
                    if inner == '\\':
                        out.append(text[self.at + 1:self.at + 2])
                        self.at += 2
                    elif inner == '"':
                        self.at += 1
                        break
                    elif inner in '`' or text.startswith('$(', self.at):
                        raise Unreadable('substitution')
                    else:
                        out.append(inner)
                        self.at += 1
            elif char == '`' or text.startswith('$(', self.at) or text.startswith('<(', self.at) \
                    or text.startswith('>(', self.at):
                raise Unreadable('substitution')
            elif depth == 0 and (char in ' \t\n;&|<>()' ):
                break
            else:
                out.append(char)
                self.at += 1
        if self.at == start:
            raise Unreadable('empty word')
        return ''.join(out)

    def skip_heredocs(self):
        """At a newline: jump over the bodies of the heredocs opened on this line."""
        text = self.text
        for strip_tabs, delimiter in self.pending:
            while True:
                if self.at >= len(text):
                    raise Unreadable('heredoc')
                end = text.find('\n', self.at)
                line = text[self.at:] if end < 0 else text[self.at:end]
                self.at = len(text) if end < 0 else end + 1
                if (line.lstrip('\t') if strip_tabs else line) == delimiter:
                    break
        self.pending = []

    def commands(self):
        """Yield (words, operator after the command). The operator is one of
        '&&' '||' '|' ';' '&' or None at the end; a newline counts as ';'. The command that
        is being read when its words first spell `git commit|push` is yielded at once with
        the operator 'HERE' - what follows it is never read."""
        text, words = self.text, []
        while True:
            while self.at < len(text) and text[self.at] in ' \t':
                self.at += 1
            if text.startswith('\\\n', self.at):
                self.at += 2
                continue
            if self.at >= len(text):
                if words:
                    yield words, None
                return
            char = text[self.at]
            if char == '#' and (self.at == 0 or text[self.at - 1] in ' \t\n;&|('):
                end = text.find('\n', self.at)
                self.at = len(text) if end < 0 else end
                continue
            if char == '\n':
                self.at += 1
                self.skip_heredocs()
                if words:
                    yield words, ';'
                    words = []
                continue
            if char in '()':
                raise Unreadable('subshell')
            two = text[self.at:self.at + 2]
            if two == '&>':
                self.redirection()
                continue
            if two in ('&&', '||', ';;', '|&'):
                self.at += 2
                if two == ';;' or not words:
                    raise Unreadable('operator')
                yield words, '|' if two == '|&' else two
                words = []
                continue
            if char in ';&|':
                self.at += 1
                if not words:
                    raise Unreadable('operator')
                yield words, char
                words = []
                continue
            if char in '<>' or (char.isdigit() and re.match(r'\d+[<>]', text[self.at:])):
                self.redirection()
                continue
            words.append(self.word())
            if git_subcommand(words) in ('commit', 'push'):
                yield words, 'HERE'
                return

    def redirection(self):
        text = self.text
        match = re.match(r'\d*(<<<|<<-|<<|<>|>>|>\||>&|<&|&>>|&>|>|<)', text[self.at:])
        if not match:
            raise Unreadable('redirection')
        operator = match.group(1)
        self.at += match.end()
        while self.at < len(text) and text[self.at] in ' \t':
            self.at += 1
        if operator in ('<<', '<<-'):
            quoted = text[self.at:self.at + 1] in ('"', "'", '\\')
            delimiter = self.word()
            if not quoted and not re.fullmatch(r'[A-Za-z0-9_.-]+', delimiter):
                raise Unreadable('heredoc')
            self.pending.append((operator == '<<-', delimiter))
            return
        if operator in ('>&', '<&') and re.match(r'(\d+|-)', text[self.at:]):
            self.at += re.match(r'(\d+|-)', text[self.at:]).end()
            return
        self.word()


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


# A line that names an AI: at the start of a line, or given whole as one more -m or --trailer. There
# it needs an address or a link, so that a message which only talks about such a line passes.
AI_TRAILER = re.compile(r'(?im)^[ \t]*(co-authored-by:.*(claude|anthropic)|claude-session:|'
                        r'.*generated with \[claude code\])'
                        r'''|(["']|--trailer[ =])(co-authored-by\s*[:=](?=.*<[^<>\s]+@).*(claude|anthropic)|'''
                        r'claude-session:\s*http)')
# The bare name "Claude" with nothing after it, or an Anthropic address. A person whose first
# name is Claude ("Claude Dupont <c@d.fr>") is a person.
AI_IDENTITY = re.compile(r'(?i)(^\s*claude\s*<|@anthropic\.com)')
AUTHOR_OPTION = re.compile(r'''--author(?:=|\s+)(?:"([^"]*)"|'([^']*)'|(\S+))''')
AUTHOR_KEEPERS = ('--amend', '-C', '-c', '--reuse-message', '--reedit-message', '--fixup', '--squash')


def configured_author(cwd):
    """What `git var GIT_AUTHOR_IDENT` says in cwd, or '' when it cannot be asked."""
    import subprocess
    try:
        done = subprocess.run(['git', 'var', 'GIT_AUTHOR_IDENT'], cwd=cwd or None, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.decode('utf-8', 'replace') if done.returncode == 0 else ''


def commit_in(command, shell):
    """(the commands up to the first `git commit`, that one included, as lists of words; the
    text after it), or None when there is none this reader can see."""
    if shell == 'PowerShell':
        from powershell_reader import steps_to
        return steps_to(command, lambda words: git_subcommand(words) == 'commit')
    reader = Reader(command)
    try:
        parts = list(reader.commands())
    except Unreadable:
        return None
    if not parts or parts[-1][1] != 'HERE' or git_subcommand(parts[-1][0]) != 'commit':
        return None
    return [words for words, _ in parts], command[reader.at:]


def author_without_option(steps, cwd, ask):
    """`Name <address>` of a commit that has no --author: each half from the strongest place
    that sets it - GIT_AUTHOR_*, then `git -c author.*`, then `git -c user.*`, then git's own."""
    given = {}
    for key, places in (('user.', steps[-1:]), ('author.', steps[-1:]), ('GIT_AUTHOR_', steps)):
        for word in (word for words in places for word in words):
            found = re.match(re.escape(key) + r'(name|email)=(.*)', word, re.I | re.S)
            if found:
                given[found.group(1).lower()] = found.group(2)
    if len(given) < 2:
        own = re.match(r'(.*?)\s*<(.*?)>', ask(cwd))
        given = {**({'name': own.group(1), 'email': own.group(2)} if own else {}), **given}
    return f'{given.get("name", "")} <{given.get("email", "")}>'


def identity_verdict(command, cwd, ask=configured_author, shell='Bash'):
    """None, or why this `git commit` would name an AI as author or co-author.

    A commit belongs to the person the session works for (values file, "Commit
    authorship"); on GitHub an AI author or co-author line also shows up as a second
    contributor. Checked: the AI lines Claude Code appends to a message, and the author
    the commit would get - from --author, from what the command sets, else from git itself,
    asked in the session's folder. A commit that keeps an earlier commit's author (--amend,
    -C ...) and one whose message is not on the command line (-F, an editor) are not judged."""
    found = commit_in(command, shell)
    if not found:
        return None
    steps, rest = found
    if AI_TRAILER.search(command.replace('`n' if shell == 'PowerShell' else '\\n', '\n')):
        return ('its message carries an AI attribution line (Co-Authored-By for an AI, a '
                '"Generated with" line or a session link): remove those lines')
    option, words = AUTHOR_OPTION.search(rest), rest.split()
    if option:
        author = next(group for group in option.groups() if group is not None)
    elif any(word in AUTHOR_KEEPERS for word in words) and '--reset-author' not in words:
        return None
    else:
        author = author_without_option(steps, cwd, ask)
    if AI_IDENTITY.search(author):
        return (f'its author would be an AI identity ({author.strip()[:80]}): pass '
                f'--author="Name <email>" of the person this session works for (earlier commits '
                f'in `git log` name them; ask once if nothing does)')
    return None


def deny(reason):
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': f'Conductor commit guard: nothing was run. {reason}'}}))


def main():
    import os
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
            cwd = payload.get('cwd') if isinstance(payload.get('cwd'), str) else None
            reason = identity_verdict(command, cwd, shell=shell)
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
