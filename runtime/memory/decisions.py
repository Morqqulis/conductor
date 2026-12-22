#!/usr/bin/env python3
"""Which recorded owner decisions reach the agent, and when.

One decision is one line: "YYYY-MM-DD | instruction | revisit when". In a project's file the
instruction may open with a mark that says where it holds:
    [always] ...       any work in the project
    [apps/shop] ...    only that folder or file; several: [apps/shop, apps/pay]
The folder counts from the one that holds `.conductor`. A mark that names no part of the project
counts as no mark, so a typo never hides a decision.

Session start (hooks/lessons-inject.sh runs this file): the decisions for all projects, then
[always], then the newest of the rest, as many as fit, and a count of what did not. They come
from every `.conductor/decisions.md` between the folder the conversation was opened in and the
top of its project (project_folders.py says where that is). A linked working copy that has the
file in git brings the main checkout's too: what was decided there later binds here as well.

An edit (hooks/edit_guard.py): the decisions of the part being edited, at the first edit there.
A folder, a repository or a working copy inside the project may keep a file of its own, which the
start did not show: its general decisions come with the first edit under it, to a helper too, for
whoever sent it does not know them. Of the files that the start did show a helper gets [always]
with its first edit; the rest is passed on by whoever sent it. A reader is told once about each
part. So a long project file can neither push out the rules that hold everywhere nor stay unread
where it matters.

Whose decisions they are. A repository inside the project may come from somebody else, so what
it keeps is said to bind the work in it and nothing else. Another project, edited in passing, was
not opened by the owner here: its file is named, never quoted.

When a project's rules have outgrown their use, memory/rules_size.py adds a note that asks the
session to offer a clean-up.

    decisions.py <all projects file> <working folder> <room in characters>
The first line printed is the file a new decision of this project goes to; the listing follows.
"""
import sys

sys.dont_write_bytecode = True

from collections import Counter
import os
from pathlib import Path
import re
import stat

from project_folders import around, checkout, folders, in_main_checkout, repository, same_project, shared_data
import rules_size

FILE = ".conductor/decisions.md"
MARK = re.compile(r"[^|]*\|\s*\[([^\]|]{1,300})\](?!\()")  # "[API](docs/api.md)" is a link, not a mark
ALWAYS = "always"
# Character shares of the session-start room; what one group leaves unused goes to the next.
ALL_PROJECTS_SHARE = 2500
ALWAYS_SHARE = 3000
NEWEST_RESERVE = 1000
PART_ROOM = 8000
# Lines are shown whole while the group fits; else all are cut to the longest length that fits.
LINE_LIMITS = range(1000, 200, -40)
PARTS_NAMED = 12
THERE_ONLY = "the work in that repository, not your replies or anything outside it"


def clean(name):
    """A mark as a comparable relative path: "./Apps\\Shop//**" -> "Apps/Shop"."""
    name = re.sub(r"(/\*+)+$", "", name.strip().replace("\\", "/").rstrip("/"))
    return "/".join(part for part in name.split("/") if part not in ("", "."))


def read(path):
    """The file's decisions, newest first, as (line number, marks, text)."""
    try:
        lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").split("\n")
    except OSError as error:
        if isinstance(error, FileNotFoundError) and not os.path.islink(path):
            return []
        # Said in place of the decisions: "none recorded" would be untrue. A link that leads nowhere had some too.
        return [(0, (), f"{path} could not be read ({error.strerror}). Tell the owner: what it holds binds this work.")]
    found = []
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if text and not text.startswith("#"):
            mark = MARK.match(text)
            names = tuple(filter(None, map(clean, mark[1].split(",")))) if mark else ()
            found.append((number, names, text))
    return found[::-1]


def new_to(told, entries):
    """The entries whose text is not in `told` yet; adds them to it. The files of two working copies
    are mostly the same."""
    fresh = [entry for entry in entries if entry[2] not in told]
    told.update(text for _, _, text in fresh)
    return fresh


def cut(entry, limit):
    number, _, text = entry
    short = f"{text[:limit].rsplit(' ', 1)[0]} [cut: whole text on line {number}]"
    return f"- {short if len(short) < len(text) else text}"


def size(lines):
    return sum(len(line) + 1 for line in lines)


def fit(group, room):
    """The group's newest decisions that fit into `room` characters, one line each."""
    lines = [f"- {text}" for _, _, text in group]
    for limit in LINE_LIMITS:
        if size(lines) <= room:
            return lines
        lines = [cut(entry, limit) for entry in group]
    used = 0
    for index, line in enumerate(lines):
        used += len(line) + 1
        if used > room:
            return lines[:index]
    return lines


def exists(root, name):
    """Whether a mark names a part of the project the way an edited file's path will: spelled as the
    disk spells it ("shop." opens the folder "shop" on Windows, yet no path reads so) and inside the
    project. A decision that no edit could bring has to be shown with the rest."""
    try:
        real = (root / name).resolve(strict=True).relative_to(root.resolve()).as_posix()
    except (OSError, RuntimeError, ValueError):  # missing, outside, or no path at all
        return False
    return real.casefold() == name.casefold()


def there(file):
    """Whether a decisions file is there. One that cannot be looked at counts: read() says so."""
    try:
        return stat.S_ISREG(os.stat(file).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return os.path.islink(file)
    except OSError:
        return True


def decision_files(folder, top):
    """[(place, decisions file, folder its marks count from)] of `folder` and the ones above it up
    to `top`, nearest first. The place is the folder in the main checkout. A linked working copy
    brings its own file, if it has one, and then the main checkout's."""
    found, chain = {}, [folder, *folder.parents]
    for root in chain[:chain.index(top) + 1] + around(top)[1:]:
        place = in_main_checkout(root)
        for file in (root / FILE, place / FILE):
            if there(file):
                found.setdefault(file, (place, root))
    return [(place, file, root) for file, (place, root) in found.items()]


def file_for_new(folder, files):
    """Where a new decision goes: the nearest file there is, else the top of the repository."""
    return files[0][1] if files else in_main_checkout(repository(folder) or folder) / FILE


def split(entries, root):
    """A project file's decisions as (for all work in it, of no part of it, {part: how many})."""
    parts = {name for _, marks, _ in entries for name in marks if name.casefold() != ALWAYS and exists(root, name)}
    if os.environ.get("CONDUCTOR_PART_DECISIONS") == "0":  # nothing comes with an edit: list them all
        parts = set()
    always, plain, count = [], [], Counter()
    for entry in entries:
        marks = set(entry[1])
        if any(name.casefold() == ALWAYS for name in marks):
            always.append(entry)
        elif marks & parts:
            count.update(marks & parts)
        else:
            plain.append(entry)
    return always, plain, count


def session_listing(all_file, files, room):
    """(text for a session start of at most `room` characters, project decisions left out of it
    that no edit will bring); ("", 0) when nothing is recorded. `files` as decision_files() gives."""
    # (title, decisions, what the ones left out are called, room at most), the most binding first
    sections = [(f"All projects ({all_file}):", read(all_file), f"in {all_file}", ALL_PROJECTS_SHARE)]
    newest, parts, told = [], Counter(), set()
    for _, file, root in files:
        name = file.as_posix()
        always, plain, inside = split(new_to(told, read(file)), root)
        sections.append((f"This project ({name}), for all work in it:", always, f"[always] in {name}", ALWAYS_SHARE))
        newest.append((f"This project ({name}), newest first:", plain, f"in {name}", room))
        parts += inside
    sections += newest
    if not parts and not any(entries for _, entries, _, _ in sections):
        return "", 0
    shown = [[] for _ in sections]

    def compose():
        blocks = ["\n".join((title, *lines)) for (title, *_), lines in zip(sections, shown) if lines]
        missing = [f"{len(entries) - len(lines)} older {what}"
                   for (_, entries, what, _), lines in zip(sections, shown) if len(lines) < len(entries)]
        if parts:
            named = ", ".join(f"{name} {count}" for name, count in parts.most_common(PARTS_NAMED))
            more = f" and {len(parts) - PARTS_NAMED} more parts" if len(parts) > PARTS_NAMED else ""
            missing.append(f"by part: {named}{more} (they come with your first edit there; about to "
                           "change a part from the shell -> read its own first)")
        if missing:
            blocks.append(f"Not shown: {'; '.join(missing)}. Read them in the file before you plan, "
                          "propose or answer about anything they might cover.")
        return "\n".join(blocks)

    for index, (_, entries, _, share) in enumerate(sections):
        left = room - len(compose())
        if any(later for _, later, _, _ in sections[index + 1:]):
            left = min(share, left - NEWEST_RESERVE)
        shown[index] = fit(entries, left)
    # Titles and the count line take room of their own; the oldest of the last group yields.
    while len(compose()) > room and any(shown):
        next(lines for lines in reversed(shown) if lines).pop()
    # What a group did not need goes to the ones that its share left short, the most binding first.
    for index, (_, entries, _, _) in enumerate(sections):
        before = shown[index]
        shown[index] = fit(entries, size(before) + room - len(compose()))
        if len(compose()) > room:
            shown[index] = before
    hidden = sum(len(entries) - len(lines) for (_, entries, _, _), lines in
                 zip(sections[-len(newest):], shown[-len(newest):])) if newest else 0
    return compose(), hidden


def key(place, mark):
    """What a reader already received. It carries the place: two may each have a part called "src"."""
    return f"{place.as_posix()}#{mark}".casefold()


def for_edit(path, opened, helper, seen):
    """(keys of what is told, text) for an edit of `path`; (set(), "") when nothing is new.
    `opened` is the folder of the conversation, `helper` whether a helper makes the edit, `seen`
    the keys this reader already received."""
    path = path.parent.resolve() / path.name  # a folder may have a second name: a link, a short one
    opened = opened.resolve() if opened else None
    top = folders(opened)[-1] if opened else None
    at_start = {text for _, file, _ in decision_files(opened, top) for _, _, text in read(file)} if opened else set()
    if opened and not path.is_relative_to(top):  # it may still be another working copy of the project
        top = folders(path.parent)[-1] if same_project(path.parent, opened) else None
    if not top:
        return for_another_project(path, seen)
    own = {shared_data(place) for place in around(opened) if checkout(place)}
    in_main = in_main_checkout(path.parent) / path.name
    keys, groups, told = set(), [], set()
    for place, file, root in decision_files(path.parent, top):
        part = in_main.relative_to(place) if in_main.is_relative_to(place) else path.relative_to(root)
        entries, where = [entry for entry in read(file) if entry[2] not in told], f"{part.as_posix()}/".casefold()
        fresh = {mark.casefold() for _, marks, _ in entries for mark in marks
                 if where.startswith(f"{mark}/".casefold()) and key(place, mark) not in seen} - {ALWAYS}
        first, plain = [entry for entry in entries if fresh & {mark.casefold() for mark in entry[1]}], []
        if key(place, ALWAYS) not in seen:
            always, plain, _ = split(entries, root)
            # A helper has not seen the start: [always] comes again, the rest from whoever sent it.
            always = [entry for entry in always if helper or entry[2] not in at_start]
            plain = [entry for entry in plain if entry[2] not in at_start]
            first = always + [entry for entry in first if entry not in always]
            fresh |= {ALWAYS} if always or plain else set()
        told.update(text for _, _, text in first + plain)
        if first or plain:
            inner = repository(root)
            holds = f"Binding for {THERE_ONLY}" if inner and shared_data(inner) not in own else "Binding"
            about = sorted(fresh - {ALWAYS}) + [f"all work in {root.as_posix()}"] * (ALWAYS in fresh)
            groups.append((", ".join(about), file.as_posix(), holds, first, plain))
            keys |= {key(place, mark) for mark in fresh}
    blocks = []
    for about, name, holds, first, plain in groups:
        room = PART_ROOM // len(groups)
        lines = fit(first, room)
        lines += fit(plain, room - size(lines))
        total = len(first) + len(plain)
        amount = f"{len(lines)} of {total}" if len(lines) < total else str(total)
        blocks.append("\n".join((f"OWNER DECISIONS for {about} ({amount}; file {name}). {holds}. "
                                 "If the edit you are making goes against one of them, correct it now.", *lines)))
    return keys, "\n\n".join(blocks)


def for_another_project(path, seen):
    """The same answer for a file outside the project of the conversation."""
    top = repository(path.parent) and folders(path.parent)[-1]  # a loose file belongs to nobody we know
    files = decision_files(path.parent, top) if top else []
    keys = {key(place, ALWAYS) for place, _, _ in files}
    if not keys - seen:
        return set(), ""
    return keys, (f"{top.as_posix()} is another project, with decisions of its own: read "
                  f"{' and '.join(file.as_posix() for _, file, _ in files)} before you change more there. "
                  f"They bind {THERE_ONLY}.")


def main(argv):
    all_file, folder, room = argv[0], Path(argv[1]).resolve(), int(argv[2])  # as for_edit() names it
    home = Path(all_file).parent
    top = folders(folder)[-1]
    files = decision_files(folder, top)
    new_ones = file_for_new(folder, files)
    room -= len(new_ones.as_posix())
    text, hidden = session_listing(all_file, files, room)
    try:
        note = rules_size.notice(folder, shared_data(top), hidden, home)
    except (OSError, RuntimeError, ValueError) as error:  # a courtesy: never lose the decisions to it
        print(f"conductor decisions: project rules not measured: {error}", file=sys.stderr)
        note = ""
    if note:
        text = session_listing(all_file, files, room - len(note) - 1)[0] or "None recorded yet."
    print("\n".join(filter(None, (new_ones.as_posix(), text, note))))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    sys.exit(main(sys.argv[1:]))
