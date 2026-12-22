#!/usr/bin/env python3
"""Reads a PowerShell command far enough to reach the first `git commit` in it.

For commit_guard.py, which asks one thing of a command given to the PowerShell tool: under whose
name does it commit. PowerShell differs from Bash where it matters for that: quotes ('' and `"
inside them), here-strings (@'...'@), comments (<# #>), `$env:NAME = 'value'` instead of
NAME=value, and blocks - `if ($?) { git commit }` is an ordinary way to commit there. Nothing is
run or expanded: a name held in another variable, or a commit inside "$(...)", stays unseen.
"""
import re

BREAKS = '\n;|&(){}'  # a new command may start after any of these
END_OF_WORD = BREAKS + ' \t\r<>'
BETWEEN_WORDS = re.compile(r'<#.*?(?:#>|\Z)|#[^\n]*|`\r?\n|[ \t\r<>]+', re.S)
ASSIGNMENT = re.compile(r'\$(env:)?(\w+)[ \t]*=[ \t]*', re.I)
HERE_STRING = re.compile(r'@([\'"])[ \t]*\r?\n(.*?)\r?\n\1@', re.S)
SINGLE = re.compile(r"'((?:[^']|'')*)(?:'|\Z)")
DOUBLE = re.compile(r'"((?:[^"`]|`.|`\Z|"")*)(?:"|\Z)', re.S)


def word_at(text, at):
    """The word that starts at `at`, without its quotes, and the place after it."""
    whole = HERE_STRING.match(text, at)
    if whole:
        return whole[2], whole.end()
    out = []
    while at < len(text) and text[at] not in END_OF_WORD:
        quoted = SINGLE.match(text, at) or DOUBLE.match(text, at)
        if quoted:
            inner = quoted[1]
            out.append(inner.replace("''", "'") if text[at] == "'" else re.sub(r'[`"](.)', r'\1', inner, flags=re.S))
            at = quoted.end()
        elif text[at] == '`':
            out.append(text[at + 1:at + 2])
            at += 2
        else:
            out.append(text[at])
            at += 1
    return ''.join(out), at


def steps_to(text, wanted):
    """(the commands up to the first one for which `wanted(its words so far)` holds, the text after
    those words), or None when there is none. An assignment to the environment is a command of one
    word, NAME=value, the way Bash writes it."""
    steps, words, at, name = [], [], 0, None
    while at < len(text):
        between = BETWEEN_WORDS.match(text, at)
        if between:
            at = between.end()
            continue
        if text[at] in BREAKS:
            steps.append(words)
            words, name = [], None
            at += 1
            continue
        assignment = None if words else ASSIGNMENT.match(text, at)
        if assignment:  # what follows is its value, or a command whose output it keeps
            name = assignment[2] if assignment[1] else None
            at = assignment.end()
            continue
        word, at = word_at(text, at)
        if name:
            steps.append([f'{name}={word}'])
            name = None
        words.append(word)
        if wanted(words):
            return steps + [words], text[at:]
    return None
