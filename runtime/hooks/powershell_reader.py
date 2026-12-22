#!/usr/bin/env python3
"""Reads a PowerShell command line into the words of each command in it.

For commit_author.py, which asks of a command given to the PowerShell tool under whose name it
commits. PowerShell differs from Bash where it matters for that: quotes ('' and `"
inside them, curly ones too), here-strings (@'...'@), comments (<# #>), `$env:NAME = 'value'`
instead of NAME=value, and a value in brackets - `git commit -m (Get-Content note.txt)`. Nothing is
run or expanded, so these stay unseen: what a variable holds, a commit inside "$(...)", one started
through Invoke-Expression or Start-Process, a name set through Set-Item or [Environment].
"""
import re

BREAKS = '\n;|&(){}'  # a new command may start after any of these
END_OF_WORD = BREAKS + ' \t\r<>'
BETWEEN_WORDS = re.compile(r'<#.*?(?:#>|\Z)|#[^\n]*|`\r?\n|[*\d]?>&\d|(?:[ \t\r>]|<(?!#))+', re.S)
# [string]$out =, $script:out =, $env:NAME =, ${env:NAME} =, $all +=, $row.name =, $row["name"] =
ASSIGNMENT = re.compile(r'(?:\[[^\]\n]*\][ \t]*)*\$\{?(?:(\w+):)?(\w+)\}?(?:\.\w+|\[[^\]\n]*\])*'
                        r'[ \t]*\+?=[ \t]*')
HERE_STRING = re.compile(r'@([\'"])[ \t]*\r?\n(?:(.*?)\r?\n)??\1@', re.S)
SINGLE = re.compile(r"'((?:[^']|'')*)(?:'|\Z)")
DOUBLE = re.compile(r'"((?:[^"`]|`.|`\Z|"")*)(?:"|\Z)', re.S)
CURLY = str.maketrans({**dict.fromkeys('‘’‚‛', "'"), **dict.fromkeys('“”„', '"')})  # quotes to PowerShell
BRACED = re.compile(r'\$\{[^}\n]*\}')
EQUALS = re.compile(r'\+?=')
UNKNOWN = '(...)'  # the word for a value in brackets: what it comes to is not known here


def word_at(text, at):
    """The word that starts at `at`, without its quotes, and the place after it. A word that opens
    with a quote ends with it: `"a b"-C` is two words."""
    whole = HERE_STRING.match(text, at)
    if whole:
        return whole[2] or '', whole.end()
    out, start = [], at
    while at < len(text) and text[at] not in END_OF_WORD:
        quoted = SINGLE.match(text, at) or DOUBLE.match(text, at)
        variable = BRACED.match(text, at)
        if quoted:
            inner = quoted[1]
            out.append(inner.replace("''", "'") if text[at] == "'" else re.sub(r'[`"](.)', r'\1', inner, flags=re.S))
            at = quoted.end()
            if quoted.start() == start:
                break
        elif variable:
            out.append(variable[0])
            at = variable.end()
        elif text[at] == '`':
            out.append(text[at + 1:at + 2])
            at += 2
        else:
            out.append(text[at])
            at += 1
    return ''.join(out), at


def commands(text):
    """Yield the words of every command in the text. Setting an environment variable reads as Bash
    writes it, export NAME=value. What stands in brackets is read as commands of its own, and the
    command around it goes on behind them."""
    text = text.translate(CURLY)
    at, words, names, around = 0, [], [], []
    while at < len(text):
        between = BETWEEN_WORDS.match(text, at)
        if between:
            at = between.end()
            continue
        assignment = None if words else ASSIGNMENT.match(text, at)
        if assignment:  # what follows is its value, or a command whose output it keeps
            if (assignment[1] or '').lower() == 'env':
                names.append(assignment[2])
            at = assignment.end()
            continue
        target = words and (len(words) == 1 or words[0].startswith(('$', '[')))
        equals = EQUALS.match(text, at) if target else None
        if equals:  # `$out, $err = git commit`, `@{ said = git commit }`: a command of its own again
            at, words = equals.end(), []
            continue
        char, value = text[at], UNKNOWN
        if char in BREAKS:
            at += 1
        else:
            value, at = word_at(text, at)
        if names:
            yield ['export', *(f'{name}={value}' for name in names)]
            names = []
        if char == '(':
            around.append(words)
            words = []
        elif char in BREAKS:
            yield words
            words = [*around.pop(), UNKNOWN] if char == ')' and around else []
        else:
            words.append(value)
    yield from (*around, words)
