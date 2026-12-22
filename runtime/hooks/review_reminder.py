#!/usr/bin/env python3
"""One line about the independent reviewer, next to a large push to the main branch.

commit_guard.py calls reminder() for a `git push` it lets through. Nothing is refused: the
agent reads the line together with the result of the push. It appears when at least LINES
lines of code go to the main branch and this conversation holds no independent review at
all, or most of those lines were written after the last one.

Why it exists. One independent review of the finished work is the rule that keeps defects
away from the owner (core.md), and by the time of the push that rule is far behind in the
conversation: 27 of 142 large pushes in two months had no review in the day before them.

How it counts. Going out: the difference from the remote main branch (with the working tree
when the same command also commits), without tests, lock files and generated files. Written
after the review: the edits in the conversation's own record, helpers included. A review is
recognised by the helper type conductor-reviewer, by the title of the helper's task, by the line
"Conductor preset: review" in its prompt, by the name or the opening of a workflow script, or by a
review skill or command; other words inside a prompt do not count. So a task merely titled like one
silences the line.
Whatever cannot be read - a folder held in a variable, a push written in an unusual way, no such
remote branch, no record, more than SECONDS - ends in silence; edits made from the shell are not
in the record and are not counted as written after the review.

Off: CONDUCTOR_REVIEW_REMINDER=0.
"""
import json
import os
import re
import subprocess
import time

LINES = 300
SECONDS = 6   # for everything it reads, git included; Claude Code stops the whole hook at 10
BLOCK = 16 << 20
MAX_FILE = 2 << 20

CODE = re.compile(r'\.(tsx?|jsx?|mjs|cjs|rs|py|sh|ps1|psm1|sql|s?css|html|json|ya?ml|toml|bicep|tf|vue|svelte'
                  r'|go|java|kt|cs|rb|php|swift|dart|scala|lua|c|h|cc|cpp|hpp)$|(^|/)(Dockerfile|Makefile)$', re.I)
NOT_REVIEWED = re.compile(
    r'(^|/)(package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|composer\.lock)$|\.(min\.(js|css)|map|snap)$'
    r'|(^|/)(node_modules|dist|build|vendor|generated|__snapshots__)/|\.generated\.'
    r'|\.(test|spec)\.|_test\.|(^|/)(test_[^/]*|tests?|__tests__|e2e|fixtures?)(/|$|\.)', re.I)

# What only mentions a command: a comment, an escaped character, a quoted text.
SKIPPED = r'(?<![^\s;&|(])#[^\n]*|\\[\s\S]|"(?:[^"\\]|\\[\s\S])*"' + r"|'[^']*'"
WORD = r'''(?:"[^"\n]*"|'[^'\n]*'|[^\s;&|<>()"'])+'''
START = r'(?:^|[\n;&|(])\s*(?:[A-Za-z_]\w*=' + WORD + r'\s+)*'  # where the shell expects a command
STEP = re.compile(
    '(?P<skipped>' + SKIPPED + ')|' + START + r'(?:cd\s+(?P<folder>' + WORD + r')'
    r'|git(?:\.exe)?(?P<options>(?:\s+-[cC]\s+' + WORD + r'|\s+--?[\w-]+(?:=' + WORD + r')?)*)'
    r'\s+(?P<action>commit|push)(?![\w-])(?P<rest>(?:[ \t]+(?!#|\d*[<>])' + WORD + r')*))')
HEREDOC = re.compile(r'<<-?\s*(["\']?)(\w+)\1.*?\n\s*\2(?=\s|$)', re.S)
SENDS_NO_BRANCH = {'-d', '--delete', '-n', '--dry-run', '--mirror', '--all', '--branches'}
TAKES_A_VALUE = {'-o', '--push-option', '--receive-pack', '--exec', '--repo'}

REVIEW = re.compile(r'(?<!p)review|skeptic|refut|audit|провер|скептик|ревью|рецензи|опроверг|yoxla', re.I)
REVIEW_COMMAND = re.compile(rb'<command-name>/[\w:-]*(?<!p)review')
EDITS = ('Edit', 'Write', 'MultiEdit')
TOOLS = re.compile(rb'"name":\s*"(?:Agent|Task|Skill|Workflow|Edit|Write|MultiEdit)"')


_over = float('inf')  # set by reminder(): the moment by which all the reading has to be done


def git(folder, *args):
    """git's answer in `folder`, or '' when it gives none in time."""
    try:
        done = subprocess.run(['git', *args], cwd=folder, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=max(0, _over - time.monotonic()))
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.decode('utf-8', 'replace').strip('\n') if done.returncode == 0 else ''


# --- what the command sends -----------------------------------------------------------------
def folder_from(base, word):
    """The folder a shell word names, seen from `base`; None when only the shell knows it."""
    name = re.sub('["\']', '', word)
    if not name or re.search(r'[$`*?]', name):
        return None
    name = os.path.expanduser(name)
    if os.name == 'nt':
        name = re.sub(r'^/([A-Za-z])(?=/|$)', r'\1:/', name)  # Git Bash writes C:/x as /c/x
    if not os.path.isabs(name) and base is None:
        return None
    return os.path.normpath(os.path.join(base or '', name))


def pushes(command, cwd):
    """(folder, words after `push`, the same command commits there first) for each push."""
    folder, committed = cwd, set()
    for step in STEP.finditer(HEREDOC.sub('\n', command.replace('\\\n', ' '))):
        if step['skipped'] is not None:
            continue
        if step['folder'] is not None:
            folder = folder_from(folder, step['folder'])
            continue
        place = folder
        for word in re.findall(r'\s-C\s+(' + WORD + ')', step['options']):
            place = folder_from(place, word)
        if place is None:
            continue
        if step['action'] == 'commit':
            committed.add(place)
        else:
            yield place, [re.sub('["\']', '', word) for word in step['rest'].split()], place in committed


def destination(folder, words):
    """(what is sent, the main branch it goes to, the remote), or None for any other push."""
    names, value = [], False
    for word in words:
        if value:
            value = False
        elif word in SENDS_NO_BRANCH:
            return None
        elif word in TAKES_A_VALUE:
            value = True
        elif not word.startswith('-'):
            names.append(word)
    if '--tags' in words and not names[1:]:
        return None
    current = git(folder, 'symbolic-ref', '--short', '-q', 'HEAD')
    remote = names[0] if names else git(folder, 'config', f'branch.{current}.remote') or 'origin'
    default = git(folder, 'symbolic-ref', '--short', '-q', f'refs/remotes/{remote}/HEAD')
    main = {'main', 'master', default.removeprefix(remote + '/')} - {''}
    for ref in names[1:] or ['HEAD']:
        source, colon, target = ref.lstrip('+').partition(':')
        target = (target if colon else source).removeprefix('refs/heads/')
        if target == 'HEAD':
            target = current
        if target in main:  # `:main` deletes it: nothing goes out, and git finds no source
            return source, target, remote
    return None


def counts(name):
    return bool(CODE.search(name)) and not NOT_REVIEWED.search(name)


def going_out(folder, source, branch, remote, with_tree):
    """{file: changed lines} of the code this push brings to the remote branch."""
    base = git(folder, 'merge-base', f'refs/remotes/{remote}/{branch}', source)
    if not base:
        return {}
    files = {}
    listing = git(folder, 'diff', '--numstat', '--no-renames', '--no-ext-diff', '-z',
                  base, *([] if with_tree else [source]))
    for entry in listing.split('\0'):
        added, removed, name = (entry.split('\t', 2) + ['', ''])[:3]
        if added.isdigit() and removed.isdigit() and counts(name):
            files[name] = int(added) + int(removed)
    if with_tree:  # new files the commit in this command is about to add
        root = git(folder, 'rev-parse', '--show-toplevel')
        for name in git(root or folder, 'ls-files', '-z', '--others', '--exclude-standard').split('\0')[:500]:
            path = os.path.join(root, name)
            if counts(name) and os.path.isfile(path) and os.path.getsize(path) <= MAX_FILE:
                with open(path, 'rb') as handle:
                    files[name] = handle.read().count(b'\n')
    return files


# --- what the conversation's record says ----------------------------------------------------
def lines_from_the_end(path):
    """The lines of a file, last first, without loading it whole. Raises TimeoutError."""
    with open(path, 'rb') as handle:
        at, rest = handle.seek(0, os.SEEK_END), b''
        while at > 0:
            if time.monotonic() > _over:
                raise TimeoutError
            size = min(BLOCK, at)
            at -= size
            handle.seek(at)
            rest, *whole = (handle.read(size) + rest).split(b'\n')
            yield from reversed(whole)
        yield rest


def calls(line):
    """(time, tool, input) for each tool call on one line of the record, last first."""
    if b'"type":"assistant"' not in line or not TOOLS.search(line):
        return
    try:
        entry = json.loads(line)
    except ValueError:
        return
    for block in reversed(entry['message']['content']):
        if isinstance(block, dict) and block.get('type') == 'tool_use' and isinstance(block.get('input'), dict):
            yield str(entry.get('timestamp') or ''), block.get('name'), block['input']


def changed(old, new):
    """How many lines an edit really touched: equal lines at both ends do not count."""
    old, new = str(old or '').split('\n'), str(new or '').split('\n')
    while old and new and old[0] == new[0]:
        del old[0], new[0]
    while old and new and old[-1] == new[-1]:
        del old[-1], new[-1]
    return max(len(old), len(new))


def written(tool, given):
    if tool == 'Write':
        return len(str(given.get('content') or '').splitlines())
    edits = given.get('edits') if tool == 'MultiEdit' else [given]
    return sum(changed(edit.get('old_string'), edit.get('new_string'))
               for edit in edits or [] if isinstance(edit, dict))


def is_review(tool, given):
    if tool in ('Agent', 'Task'):
        return given.get('subagent_type') == 'conductor-reviewer' \
            or bool(REVIEW.search(str(given.get('description') or ''))) \
            or 'Conductor preset: review' in str(given.get('prompt') or '')
    if tool == 'Skill':
        name = str(given.get('skill') or '')
        return 'review' in name.replace('preview', '') and 'receiving' not in name
    if tool == 'Workflow':
        return bool(REVIEW.search(str(given.get('name') or '') + str(given.get('script') or '')[:600]))
    return False


def since_review(record, files):
    """(lines this conversation wrote into `files` after its last review, was there a review)."""
    ends = {name.lower() for name in files}

    def going(given):
        parts = str(given.get('file_path') or '').replace('\\', '/').lower().split('/')
        return any('/'.join(parts[index:]) in ends for index in range(len(parts)))

    total, review = 0, None
    for line in lines_from_the_end(record):
        if b'"type":"user"' in line and REVIEW_COMMAND.search(line) and b'"tool_result"' not in line:
            review = json.loads(line).get('timestamp') or ''
        for when, tool, given in calls(line):
            if tool in EDITS:
                total += written(tool, given) if going(given) else 0
            elif is_review(tool, given):
                review = when
                break
        if review is not None:
            break
    for folder, _, names in os.walk(os.path.splitext(record)[0] + '/subagents'):
        for name in names:
            path = os.path.join(folder, name)
            if not name.endswith('.jsonl') or (review and time.strftime(
                    '%Y-%m-%dT%H:%M:%S', time.gmtime(os.path.getmtime(path))) < review[:19]):
                continue
            for line in lines_from_the_end(path):
                total += sum(written(tool, given) for when, tool, given in calls(line)
                             if tool in EDITS and when > (review or '') and going(given))
    return total, review is not None


def reminder(command, payload):
    """The line for the agent, or '' when there is nothing to say."""
    global _over
    _over = time.monotonic() + SECONDS
    cwd, record = payload.get('cwd'), payload.get('transcript_path')
    if not isinstance(cwd, str) or not isinstance(record, str) or not os.path.isfile(record):
        return ''
    for folder, words, with_tree in pushes(command, cwd):
        goal = destination(folder, words)
        files = going_out(folder, *goal, with_tree) if goal else {}
        total = sum(files.values())
        if total < LINES:
            continue
        late, reviewed = since_review(record, files)
        late = min(late, total)
        if reviewed and (late < LINES or late * 2 <= total):
            continue
        what = (f'about {late} of them were written after its last independent review' if reviewed
                else 'this conversation holds no independent review of them')
        return (f'Conductor reviewer reminder (nothing is blocked): about {total} changed lines of code go to '
                f'{goal[1]}, and {what}. A finished large change gets ONE independent reviewer before the owner '
                f'hears that it is done (playbooks/skeptic.md, with the owner\'s request word for word). Finished '
                f'and not reviewed -> start it now, and tell the owner the change went out before the review. '
                f'Reviewed elsewhere, only moved or generated code, or more steps of the same work still to '
                f'come -> carry on; this needs no answer.')
    return ''
