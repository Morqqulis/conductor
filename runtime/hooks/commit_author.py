#!/usr/bin/env python3
"""The second duty of the commit guard: whose name a `git commit` would carry.

commit_guard.py asks verdict() about every command that commits. A commit belongs to the person the
session works for (values file, "Commit authorship"); on GitHub an AI author or co-author line also
shows up as a second contributor. Every commit of the command is judged by its own options:
  - its message: the AI lines Claude Code appends (AI_LINE), also as one more -m or a --trailer;
  - its author: from its --author, else what git answers in the folder of the commit, with the
    names that the command and the environment set.
Not judged: a commit that keeps the author of an earlier one (--amend, -C ...), a message that is
not on the command line (-F, an editor), a commit started through `bash -c`, `eval` or a script, and
the commits git writes by itself for `git merge`, `git pull` and `git revert`. A person who signs as
plain "Claude" turns this part off: CONDUCTOR_COMMIT_IDENTITY=0.
"""
import os
import re
import subprocess

from bash_reader import ASSIGNMENT, every_command, first_word, subcommand_at

# A line that names an AI in a message: the bare name "Claude", an Anthropic address, or its name
# with no address at all. With another address, "Claude Dupont <c@d.fr>" is a person.
AI_LINE = re.compile(r'(?im)^[ \t]*(claude-session[ \t]*[:=]|.*generated with \[claude code\]|co-authored-by[ \t]*[:=]'
                     r'[ \t]*(claude[ \t]*<|.*@anthropic\.com|[^<\n]*\b(claude|anthropic)\b[^<\n]*$))')
AI_IDENTITY = re.compile(r'(?i)^\s*claude\s*(<|\Z)|@anthropic\.com')
# What may stand in front of `git` in a command that commits all the same.
BEFORE_GIT = re.compile(ASSIGNMENT.pattern + r'|(if|then|elif|else|while|until|do|\{|!|time|command|exec|env|'
                        r'nohup|timeout|\d+[smhd]?|rtk|bypass|proxy|return|param|\(\.\.\.\)|\.|cmd(\.exe)?|/c|'
                        r'-.*)\Z', re.I | re.S)
# Options of `git commit` whose value is the next word unless "=" joins it to them. Of the short
# ones, -S and -u hold their value or have none.
LONG_VALUES = {'--message', '--file', '--template', '--reuse-message', '--reedit-message', '--author', '--date',
               '--trailer', '--cleanup', '--fixup', '--squash', '--pathspec-from-file', '--unified',
               '--inter-hunk-context'}
SHORT_VALUE = re.compile(r'-[^-mFtCcUSu]*([mFtCcU])(.*)', re.S)  # -m, -am, -CHEAD
TO_FOLDER = {'cd', 'chdir', 'pushd', 'set-location', 'push-location', 'sl'}
SETTING = re.compile(r'(GIT_AUTHOR_(?:NAME|EMAIL)|(?:user|author)\.(?:name|email))=(.*)', re.I | re.S)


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


def settings_in(words, git):
    """What a command that does not commit leaves set for one that does, as NAME=value words."""
    if git is not None and words[git] == 'config':  # git config --global user.name "Ann Lee"
        return ['='.join(words[-2:])]
    name = first_word(words)
    if name is None:  # NAME=value alone reaches git only when the environment holds that NAME already
        return [word for word in words if word.partition('=')[0] in os.environ]
    return words if name == 'export' else []


def folder_from(folder, path):
    """The folder that `cd path` leads to from `folder`; where that cannot be told, `folder`."""
    if os.name == 'nt':
        path = re.sub(r'^/([A-Za-z])(?=/|\Z)', r'\1:/', path)  # Git Bash writes C:/x as /c/x
    there = os.path.join(folder or '.', os.path.expanduser(path))
    return there if os.path.isdir(there) else folder


def author_from_git(folder, words):
    """`Name <address> date`: what git in `folder` answers about the author of a commit when `words`
    set names for it (GIT_AUTHOR_NAME=..., user.name=...), or '' when it has none."""
    options, environment = [], dict(os.environ)
    for found in filter(None, map(SETTING.fullmatch, words)):
        if '.' in found[1]:
            options += ['-c', found[0]]
        else:
            environment[found[1].upper()] = found[2]
    try:
        done = subprocess.run(['git', *options, 'var', 'GIT_AUTHOR_IDENT'], cwd=folder or None, env=environment,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=3)
    except (OSError, ValueError, subprocess.SubprocessError):
        return ''
    return done.stdout.decode('utf-8', 'replace') if done.returncode == 0 else ''


def verdict(command, cwd, shell='Bash'):
    """None, or why a `git commit` in this command would name an AI as author or co-author."""
    if shell == 'PowerShell':
        from powershell_reader import commands
    else:
        commands = every_command
    text = command.replace('`n' if shell == 'PowerShell' else '\\n', '\n')
    settings, folder = [], cwd
    for words in commands(command):
        git = subcommand_at(words, BEFORE_GIT)
        if git is None or words[git] != 'commit':
            settings += settings_in(words, git)
            if (first_word(words) or '').lower() in TO_FOLDER:
                folder = folder_from(folder, words[-1])
            continue
        author, kept, lines = commit_options(words[git + 1:])
        if any(AI_LINE.search(part) for part in (text, *lines)):
            return ('its message carries an AI attribution line (Co-Authored-By for an AI, a '
                    '"Generated with" line or a session link): remove those lines')
        if author is None and not kept:
            place = folder
            for option, value in zip(words[:git], words[1:git]):
                place = folder_from(place, value) if option == '-C' else place
            author = author_from_git(place, settings + words[:git])
        if author and AI_IDENTITY.search(author):
            return (f'its author would be an AI identity ({author.strip()[:80]}): pass '
                    f'--author="Name <email>" of the person this session works for to every commit of this '
                    f'command (earlier commits in `git log` name them; ask once if nothing does)')
    return None
