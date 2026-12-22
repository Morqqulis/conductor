#!/usr/bin/env python3
"""The second duty of the commit guard: whose name a `git commit` would carry.

commit_guard.py asks verdict() about every command that commits. A commit belongs to the person the
session works for (values file, "Commit authorship"); on GitHub an AI author or co-author line also
shows up as a second contributor. Every commit of the command is judged by its own options:
  - its message: the AI lines Claude Code appends (AI_LINE), also as one more -m or a --trailer;
  - its author: from its --author, else what git answers in the folder of the commit, with the
    names that the command and the environment set.
Not judged: a commit that keeps the author of an earlier one (--amend, -C ...), a message that is
not on the command line (-F, an editor), a commit started through `bash -c`, `eval` or a script, a
name or a folder that only a file or another command knows, a repository named by --git-dir, and the
commits git writes by itself for `git merge`, `git pull` and `git revert`. A person who signs as plain
"Claude" turns this part off: CONDUCTOR_COMMIT_IDENTITY=0.
"""
import os
import re
import subprocess

from bash_reader import ASSIGNMENT, CLOSE, OPEN, every_command, subcommand_at

# The AI by name: "Claude" alone, its GitHub app "claude[bot]", a product or a model of that name.
# "Claude Dupont <c@d.fr>" is a person.
CLAUDE = r'claude(?:\[bot\][ \t]*|[ \t]+(?:code|ai|bot|agent|fable|opus|sonnet|haiku)\b[^<\n]*|[ \t]*)'
AI_IDENTITY = re.compile(rf'(?i)^\s*{CLAUDE}(<|\Z)|@anthropic\.com')
# A line that names an AI in a message; with no address at all the name anywhere in it is enough.
AI_LINE = re.compile(r'(?im)^[ \t]*(claude-session[ \t]*[:=]|.*generated with \[claude code\]|co-authored-by[ \t]*[:=]'
                     rf'[ \t]*({CLAUDE}<|.*@anthropic\.com|(?=[^<\n]*$)[^\n]*\b(claude|anthropic)\b))')
# What may stand in front of a command that runs all the same: NAME=value, a keyword, a program
# that starts another one, its options and their values (60, KILL, GIT_AUTHOR_NAME).
IN_FRONT = re.compile(ASSIGNMENT.pattern + r'|(if|then|elif|else|while|until|do|\{\}?|!|time|command|exec|env|nice|'
                      r'xargs|nohup|timeout|\d+[smhd]?|rtk|bypass|proxy|return|param|\(\.\.\.\)|\.|cmd(\.exe)?|/c|-.*|'
                      r'(?-i:[A-Z][A-Z0-9_]*))\Z', re.I | re.S)
# Options of `git commit` whose value is the next word unless "=" joins it to them. Of the short
# ones, -S and -u hold their value or have none.
LONG_VALUES = {'--message', '--file', '--template', '--reuse-message', '--reedit-message', '--author', '--date',
               '--trailer', '--cleanup', '--fixup', '--squash', '--pathspec-from-file', '--unified',
               '--inter-hunk-context'}
SHORT_VALUE = re.compile(r'-[^-mFtCcUSu]*([mFtCcU])(.*)', re.S)  # -m, -am, -CHEAD
SETTING = re.compile(r'(GIT_AUTHOR_(?:NAME|EMAIL)|(?:user|author)\.(?:name|email))=(.*)', re.I | re.S)
VARIABLE = re.compile(r'\$\{?(\w+)\}?')
GONE = '$null'  # a name that is not in the environment; PowerShell takes one away with this word
ASKS_GIT = re.compile(r'(?i)\bgit(\.exe)?\s([^|;&]*\s)?(config|var)\s')  # inside a word PowerShell fills in


def commit_options(words):
    """(the value of --author or None, whether the author of an earlier commit is kept, the
    messages and trailers) from the words after `git commit`. What an option takes as its value
    is no option: `-m --amend` is a message."""
    author, kept, renewed, lines = None, False, False, []
    words = iter(words)
    for word in words:
        if word == '--':
            break  # paths from here on
        short = SHORT_VALUE.match(word)
        if short:
            name, value = f'-{short[1]}', short[2] or next(words, '')
        else:
            name, joined, value = word.partition('=')
            if name in LONG_VALUES and not joined:
                value = next(words, '')
        if name in ('-m', '--message', '--trailer'):
            lines.append(value)
        author = value if name == '--author' else author
        kept = kept or name in ('-C', '-c', '--reuse-message', '--reedit-message', '--amend')
        renewed = renewed or name == '--reset-author'
    return author, kept and not renewed, lines


def ask_git(folder, *arguments, environment=None):
    """What git prints in `folder`, or '' when it cannot be asked or has no answer."""
    try:
        done = subprocess.run(['git', *arguments], cwd=folder, env=environment, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=3)
    except (OSError, ValueError, subprocess.SubprocessError):
        return ''
    return done.stdout.decode('utf-8', 'replace') if done.returncode == 0 else ''


def repository(folder):
    """Where the settings of the repository around `folder` are kept: the same for all its folders."""
    return os.path.realpath(os.path.join(folder, ask_git(folder, 'rev-parse', '--git-common-dir').strip()))


class Before:
    """What the commands in front of a commit leave for it: the folder it runs in, the names they
    set for git, the variables an --author may be put together from."""

    def __init__(self, folder, shell):
        self.bash = shell != 'PowerShell'  # there a $NAME is no variable of the environment
        self.folder = self.last = folder   # `cd -` goes to the last one
        self.pushed, self.variables, self.exported = [], {}, {}
        self.settings = []  # (the folder of a `git config`, None for --global; 'user.name=Ann Lee')
        self.asked = None   # the folder in which a command asked git for the name in its settings
        self.outside = []   # what each subshell gives back at its end; settings are on the disk by then

    def enter(self):
        self.outside.append((self.folder, self.last, self.pushed[:], dict(self.variables), dict(self.exported)))

    def leave(self):
        if self.outside:
            self.folder, self.last, self.pushed, self.variables, self.exported = self.outside.pop()

    def expand(self, word):
        """The word with the variables filled in that this command line or the environment sets."""
        known = os.environ if self.bash else {}
        return VARIABLE.sub(lambda found: self.variables.get(found[1], known.get(found[1], found[0])), word)

    def find(self, path, start=None):
        """The folder that `cd path` leads to, or None where that cannot be told."""
        path = self.expand(path)
        if os.name == 'nt':
            path = re.sub(r'^/([A-Za-z])(?=/|\Z)', r'\1:/', path)  # Git Bash writes C:/x as /c/x
        there = os.path.join(start or self.folder, os.path.expanduser(path))
        return there if path and os.path.isdir(there) else None

    def place(self, options):
        """The folder git works in: this one, or the one its -C names."""
        folder = self.folder
        for option, value in zip(options, options[1:]):
            folder = option == '-C' and self.find(value, folder) or folder
        return folder

    def follow(self, words, git):
        """Take note of a command that is no commit."""
        if git is not None:
            return self.follow_git(words, self.place(words[:git]), words[git], words[git + 1:])
        start = next((at for at, word in enumerate(words) if not IN_FRONT.match(word)), len(words))
        name, rest = words[start].lower() if start < len(words) else '', words[start + 1:]
        if name in ('', 'export'):
            for word in rest if name else words:
                variable, given, value = word.partition('=')
                if given:
                    self.variables[variable] = self.expand(value)[:1000]  # A=$A$A over and over grows without end
                if name or given and self.exported.get(variable, os.environ.get(variable, GONE)) != GONE:
                    self.exported[variable] = self.variables.get(variable)  # None: the value comes later
        elif name in ('unset', 'remove-item', 'ri', 'rm', 'del'):
            # unset NAME; Remove-Item Env:NAME, Env:OTHER
            for taken in re.findall(r'(?<!-)\b\w+' if name == 'unset' else r'(?i)\benv:[\\/]?(\w+)', ' '.join(rest)):
                self.variables[taken], self.exported[taken] = '', GONE
        elif name in ('popd', 'pop-location') and self.pushed:
            self.last, self.folder = self.folder, self.pushed.pop()
        elif name in ('cd', 'chdir', 'sl', 'set-location', 'pushd', 'push-location'):
            there = self.last if rest[-1:] == ['-'] else next(filter(None, map(self.find, rest)), None)
            if name.startswith('push') and (there or not rest):
                self.pushed.append(self.folder)
            if there:
                self.last, self.folder = self.folder, there

    def follow_git(self, words, place, subcommand, rest):
        named = [word for word in rest if not word.startswith('-')]
        setting = SETTING.fullmatch('='.join(named[-2:]))
        if subcommand == 'config' and setting:  # git config --global user.name "Ann Lee"
            wide = '--global' in rest or '--system' in rest
            self.settings.append((None if wide else place, self.expand(setting[0])))
        elif self.outside or not self.bash:  # Bash keeps the answer of $(...) only
            if subcommand == 'var' or subcommand == 'config' and SETTING.match(''.join(named[-1:]) + '='):
                self.asked = place

    def author(self, words, given):
        """The author a commit gets: `given` by its --author where that can be read, else
        `Name <address> date` as git answers with the names set for it, or '' when it has none."""
        place, environment = self.place(words), dict(os.environ)
        if given is not None:
            given = self.expand(given)
            asked = place if ASKS_GIT.search(given) else self.asked
            if not asked or not re.search(r'\$|\(\.\.\.\)', given):
                return given
            place, words = asked, []  # --author="$(git config user.name) <...>": the settings alone answer
            for name in ('GIT_AUTHOR_NAME', 'GIT_AUTHOR_EMAIL'):
                environment.pop(name, None)
        else:
            environment.update({name.upper(): value or GONE for name, value in self.exported.items()
                                if value is not None and SETTING.match(f'{name}=')})
            environment.update({name: GONE for option, name in zip(words, words[1:]) if option == '-u'})  # env -u NAME
            environment = {name: value for name, value in environment.items() if value != GONE}
        wide = [setting for folder, setting in self.settings if folder is None
                and not ask_git(place, 'config', '--local', '--get', setting.partition('=')[0])]
        here = [setting for folder, setting in self.settings if folder
                and (folder == place or repository(folder) == repository(place))]
        options = []
        for setting in filter(SETTING.fullmatch, (*wide, *here, *map(self.expand, words))):
            name, _, value = setting.partition('=')
            if '.' in name:
                options += ['-c', setting]
            else:
                environment[name.upper()] = value
        return ask_git(place, *options, 'var', 'GIT_AUTHOR_IDENT', environment=environment)


def verdict(command, cwd, shell='Bash'):
    """None, or why a `git commit` in this command would name an AI as author or co-author."""
    if shell == 'PowerShell':
        from powershell_reader import commands
    else:
        commands = every_command
    text = command.replace('`n' if shell == 'PowerShell' else '\\n', '\n')
    before = Before(cwd or '.', shell)
    for words in commands(command):
        if words is OPEN or words is CLOSE:
            before.enter() if words is OPEN else before.leave()
            continue
        words = words[2:] if words[:1] == ['function'] else words
        git = subcommand_at(words, IN_FRONT)
        if git is None or words[git] != 'commit':
            before.follow(words, git)
            continue
        given, kept, lines = commit_options(words[git + 1:])
        if any(AI_LINE.search(part) for part in (text, *map(before.expand, lines))):
            return ('its message carries an AI attribution line (Co-Authored-By for an AI, a '
                    '"Generated with" line or a session link): remove those lines')
        author = '' if kept and given is None else before.author(words[:git], given)
        if AI_IDENTITY.search(author):
            return (f'its author would be an AI identity ({author.strip()[:80]}): pass '
                    f'--author="Name <email>" of the person this session works for to every commit of this '
                    f'command (earlier commits in `git log` name them; ask once if nothing does)')
    return None
