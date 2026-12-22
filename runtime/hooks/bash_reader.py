#!/usr/bin/env python3
"""Reads a Bash command line into the simple commands in it, for commit_guard.py and commit_author.py.

It can be read in two ways. `Reader(text).commands()` goes no further than the first `git commit` or
`git push` and gives up (Unreadable) on shell it does not follow, because the caller has to know
exactly what runs before the commit. `every_command(text)` reads the whole line, blocks, subshells
and `$(...)` included, and gives up on nothing; OPEN and CLOSE stand among its commands where a
subshell begins and ends, because `cd` and `export` do not outlive it. Nothing is run or expanded.
"""
import re

GIT_VALUE_OPTIONS = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--exec-path',
                     '--super-prefix', '--config-env'}
ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\+?=')
NUMBERED = re.compile(r'\d+[<>]')                          # the 2> of a redirection
ANSI_QUOTE = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.S)    # $'it\'s'
BACKTICKS = re.compile(r'`((?:[^`\\]|\\.)*)`', re.S)
UNKNOWN = '$(...)'  # what a substitution prints, inside a word
OPEN, CLOSE = ['('], [')']  # told from a command of these words by identity


class Unreadable(Exception):
    """The command uses shell this reader does not follow: it stays out of it."""


def subcommand_at(words, before=ASSIGNMENT):
    """Where git's subcommand stands among the words of a simple command, or None when it is no
    git command. `before` matches a word that may stand in front of `git`."""
    index = 0
    while index < len(words) and before.match(words[index]):
        index += 1
    if index >= len(words):
        return None
    name = words[index].replace('\\', '/').rsplit('/', 1)[-1].lower()
    if name not in ('git', 'git.exe'):
        return None
    index += 1
    while index < len(words) and words[index].startswith('-'):
        index += 2 if words[index] in GIT_VALUE_OPTIONS else 1
    return index if index < len(words) else None


def git_subcommand(words):
    """('commit' | 'push' | another subcommand | None) for a simple command's words so far."""
    index = subcommand_at(words)
    return None if index is None else words[index]


def first_word(words):
    for word in words:
        if not ASSIGNMENT.match(word):
            return word
    return None


class Reader:
    """Splits a command line into simple commands and the operators between them; `lenient`, it
    steps over a substitution instead of giving up at it."""

    def __init__(self, text, lenient=False):
        self.text = text
        self.at = 0
        self.pending = []  # heredoc delimiters whose bodies start at the next newline
        self.lenient = lenient
        self.found = []  # lenient: the words of every command, those of a substitution first

    def word(self):
        """Read one word starting at self.at (quotes and substitutions included)."""
        text, start, out = self.text, self.at, []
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
                    elif inner == '`' or text.startswith('$(', self.at):
                        out.append(self.substitution())
                    else:
                        out.append(inner)
                        self.at += 1
            elif text.startswith("$'", self.at):
                quoted = ANSI_QUOTE.match(text, self.at)
                if not quoted:
                    raise Unreadable('quote')
                out.append(quoted[1])
                self.at = quoted.end()
            elif char == '`' or text.startswith(('$(', '<(', '>('), self.at):
                out.append(self.substitution())
            elif char in ' \t\n;&|<>()':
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

    def tokens(self):
        """Yield (is it a word, the word or the operator) one by one. A newline and the brackets of
        a subshell are operators here; comments, redirections and heredocs are stepped over."""
        text = self.text
        while self.at < len(text):
            char, two = text[self.at], text[self.at:self.at + 2]
            if char in ' \t':
                self.at += 1
            elif two == '\\\n':
                self.at += 2
            elif char == '#' and (self.at == 0 or text[self.at - 1] in ' \t\n;&|()'):
                end = text.find('\n', self.at)
                self.at = len(text) if end < 0 else end
            elif two == '&>' or char in '<>' and two[1:] != '(' or NUMBERED.match(text, self.at):
                self.redirection()
            elif two in ('&&', '||', ';;', '|&'):
                self.at += 2
                yield False, two
            elif char in '\n;&|()':
                self.at += 1
                if char == '\n':
                    self.skip_heredocs()
                yield False, char
            else:
                yield True, self.word()

    def commands(self):
        """Yield (words, operator after the command). The operator is one of
        '&&' '||' '|' ';' '&' or None at the end; a newline counts as ';'. The command that
        is being read when its words first spell `git commit|push` is yielded at once with
        the operator 'HERE' - what follows it is never read."""
        words = []
        for is_word, value in self.tokens():
            if is_word:
                words.append(value)
                if git_subcommand(words) in ('commit', 'push'):
                    yield words, 'HERE'
                    return
            elif value in ('(', ')', ';;') or not (words or value == '\n'):
                raise Unreadable('operator')
            elif words:
                yield words, {'\n': ';', '|&': '|'}.get(value, value)
                words = []
        if words:
            yield words, None

    def read_all(self, inside=False):
        """Put the words of every command from here on into self.found, whatever joins them;
        `inside` a substitution, up to the bracket that closes it."""
        words, depth = [], 0
        try:
            for is_word, value in self.tokens():
                if is_word:
                    words.append(value)
                    continue
                self.found.append(words)
                words = []
                depth += (value == '(') - (value == ')')
                if inside and depth < 0:
                    return
                if value in ('(', ')'):
                    self.found.append(OPEN if value == '(' else CLOSE)
            if inside:
                raise Unreadable('substitution')
        finally:
            self.found.append(words)

    def substitution(self):
        """Step over `$(...)`, `<(...)` or backticks; the commands in them go to self.found."""
        if not self.lenient:
            raise Unreadable('substitution')
        if self.text[self.at] == '`':
            closed = BACKTICKS.match(self.text, self.at)
            if not closed:
                raise Unreadable('substitution')
            self.at = closed.end()
            self.found += [OPEN, *every_command(closed[1].replace('\\`', '`')), CLOSE]
        else:
            self.at += 2
            outer, self.pending = self.pending, []
            self.found.append(OPEN)
            self.read_all(inside=True)
            self.found.append(CLOSE)
            self.pending = outer
        return UNKNOWN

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


def every_command(text):
    """The words of every command of a Bash line. What comes after a place that cannot be read
    is split at blanks: an option there still counts."""
    reader = Reader(text, lenient=True)
    try:
        reader.read_all()
    except (Unreadable, RecursionError):
        reader.found[-1] += text[reader.at:].split()
    return reader.found
