#!/usr/bin/env python3
"""Have this project's own rules outgrown what an agent can follow?

Every conversation loads the project's rule files whole, and long files are followed less well
(Claude Code's own guide asks for under 200 lines). The same goes for decisions that no longer
fit the session start.
memory/decisions.py asks this module at a session start; the answer is a short note telling the
session to offer the owner a clean-up (playbooks/project-rules.md) after the current task. The
note only offers: nothing is read into the conversation, nothing in the project is changed.

A project gets it at most once a week. The mark that remembers this is
CONDUCTOR_HOME/.rules-notice-<project>. Off: CONDUCTOR_RULES_NOTICE=0.
"""
import hashlib
from itertools import islice
import os
from pathlib import Path
import re
import time

from project_folders import folders

LIMIT = 40_000          # characters in every conversation: about 500 lines, clearly past the guide
HIDDEN_DECISIONS = 20   # decisions that did not fit the session start and that no edit will bring
QUIET_SECONDS = 7 * 24 * 3600
IMPORT_DEPTH = 4        # Claude Code follows an @import this many files deep
MANY = 500              # more rule files in a folder, or imports in a file, are counted in part
CLAUDE_FILES = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")
AGENTS_FILES = ("AGENTS.md", ".claude/AGENTS.md")
CODE = re.compile(r"^ {0,3}(```|~~~).*?^ {0,3}\1[^\n]*$|(`+)(?!`).+?(?<!`)\2(?!`)", re.M | re.S)
IMPORT = re.compile(r"(?:^|(?<=\s))@((?:\\ |[^\s\\])+)")
FRONT_MATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)


def text_of(path):
    """The file's text; None when it is missing or cannot be read."""
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return None


def add(path, sizes, depth=0):
    """Count `path` and everything it imports into `sizes` ({resolved path: characters})."""
    try:
        path = path.resolve()
    except (OSError, RuntimeError, ValueError):  # a link loop, or a name no file system accepts
        return
    text = None if path in sizes else text_of(path)
    if text is None:
        return
    sizes[path] = len(text)
    if depth < IMPORT_DEPTH:
        for name in islice(dict.fromkeys(IMPORT.findall(CODE.sub("", text))), MANY):
            if name.startswith("//"):  # a server that does not answer would hold the start up
                continue
            try:
                target = Path(name.replace("\\ ", " ").rstrip(".,;:)")).expanduser()
            except RuntimeError:  # "@~60fps" is no import: there is no such user
                continue
            add(path.parent / target, sizes, depth + 1)


def loaded(project, config):
    """{file: characters} of the project's own rules that every conversation there loads. The
    owner's personal rules in `config` are not the project's, even for a session in their home."""
    sizes = {}
    chain = [folder for folder in folders(project) if folder / ".claude" != config]
    for folder in chain:
        for name in CLAUDE_FILES:
            add(folder / name, sizes)
    if not sizes:  # AGENTS.md is read only where there is no CLAUDE.md
        for folder in chain:
            for name in AGENTS_FILES:
                add(folder / name, sizes)
    for folder in chain:
        for count, path in enumerate((folder / ".claude/rules").rglob("*.md")):
            if count == MANY:
                break
            head = FRONT_MATTER.match(text_of(path) or "")
            if not (head and re.search(r"^paths\s*:", head[1], re.M)):  # those load by need
                add(path, sizes)
    return sizes


def first_this_week(project, home):
    """True when this project may get the note now; remembers that it did."""
    name = hashlib.sha256(str(project).casefold().encode("utf-8", "replace")).hexdigest()[:16]
    mark = home / f".rules-notice-{name}"
    try:
        if time.time() - mark.stat().st_mtime < QUIET_SECONDS:
            return False
    except OSError:  # no mark yet
        pass
    try:
        mark.write_text(f"{project}\n", encoding="utf-8", errors="replace")
    except OSError:  # nowhere to remember it: silence beats a note at every start
        return False
    return True


def notice(project, identity, hidden, home):
    """The note for this session start, or "". `project` is the folder the session works in,
    `identity` what all working copies of the project share, `hidden` the decisions that nothing
    will bring."""
    if os.environ.get("CONDUCTOR_RULES_NOTICE") == "0":
        return ""
    sizes = loaded(project, home.parent)
    total = sum(sizes.values())
    found = []
    if total > LIMIT:
        largest = max(sizes, key=sizes.get)
        found.append(f"every conversation loads {total:,} characters of project rules in {len(sizes)} "
                     f"file(s), the largest {largest.as_posix()} ({sizes[largest]:,}); the longer they "
                     "are, the fewer of them get followed")
    if hidden > HIDDEN_DECISIONS:
        # No exact count: this note takes room itself, so the listing's own number is the true one.
        found.append(f"more than {HIDDEN_DECISIONS} project decisions do not fit the listing above")
    if not found or not first_this_week(identity, home):
        return ""
    guide = (home / "playbooks/project-rules.md").as_posix()
    return (f"PROJECT RULES HAVE OUTGROWN THEIR USE: {'; '.join(found)}. First finish what the owner asked "
            "for. Then, once in this conversation, offer in plain words in their language to put the rules "
            f"in order ({guide}: how to offer and how to do it). Change nothing without their yes. A no -> "
            "record it as a decision of this project; one that already declines this -> say nothing.")
