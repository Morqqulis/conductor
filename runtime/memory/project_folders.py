#!/usr/bin/env python3
"""Which folders on the disk belong to one project.

One answer for everything that asks: the owner's decisions (decisions.py) and the size of the
project's own rules (rules_size.py).

The project of a folder reaches up to the top of its git repository; without git it is that
folder alone. A submodule belongs to the project around it, for its own `.git` file says so (one
that keeps git's data itself does not say it). A repository that merely lies inside another folder
does not, and neither does everything in a home folder, or on a disk, that is itself kept in git.
Whatever lies above the project is never read: on a shared computer anybody can put a file into
C:\\ or /tmp. So a `.git` counts only when git finds its data there, and one above the folder that
was opened only when it is ours: git too refuses to work in somebody else's repository.
"""
import os
from pathlib import Path
import re

HOME = {Path(name(os.path.expanduser("~"))) for name in (os.path.abspath, os.path.realpath)}


def git_data(folder):
    """Where git keeps the data of the checkout in `folder`: its `.git`, or what that file names."""
    git = folder / ".git"
    try:
        pointer = git.read_text(encoding="utf-8", errors="replace") if git.is_file() else ""
    except OSError:
        pointer = ""
    target = pointer.partition("gitdir:")[2].strip()
    return Path(os.path.abspath(folder / target)) if target else git


def shared_data(folder):
    """The same for the whole repository: every working copy of it names this one place."""
    data = git_data(folder)
    return data.parent.parent if data.parent.name == "worktrees" else data


def checkout(folder):
    """Whether `folder` is the top of a working copy. An empty `.git` makes none, nor does a `.git`
    file whose data is gone."""
    return os.path.lexists(git_data(folder) / "HEAD")


def owner(path):
    """The number of the user it belongs to. Python on Windows does not know it and says 0."""
    return os.stat(path).st_uid


def folders(folder):
    """`folder` and the ones above it that belong to its project, the nearest first."""
    chain, top = [folder, *folder.parents], None
    # Ours: made by this user, by the owner of the folder we start from (in a container the program
    # often runs as another user) or by the administrator.
    ours = {0, os.getuid() if hasattr(os, "getuid") else 0, owner(next(filter(os.path.exists, chain)))}
    for place in chain:
        if not checkout(place) or place != folder and (
                place in (*HOME, chain[-1]) or owner(place / ".git") not in ours):
            continue
        if top is not None and not git_data(top).is_relative_to(git_data(place) / "modules"):
            break
        top = place
    return chain[:chain.index(top) + 1] if top is not None else chain[:1]


def around(folder):
    """The same and, for a linked working copy, the folders around its main checkout: a copy of a
    submodule belongs to the project around that submodule, wherever the copy lies."""
    chain = folders(folder)
    main = in_main_checkout(chain[-1])
    return chain if main == chain[-1] else chain + folders(main)[1:]


def same_project(one, other):
    """Whether two folders belong to one project, be it in different working copies of it."""
    return shared_data(around(one)[-1]) == shared_data(around(other)[-1])


def repository(folder):
    """The nearest checkout of the project that `folder` lies in; None without git."""
    return next(filter(checkout, folders(folder)), None)


def in_main_checkout(folder):
    """The same folder in the main checkout when `folder` lies in a linked working copy; else itself."""
    for copy in folders(folder):
        main = main_checkout(copy) if (copy / ".git").is_file() else copy
        if main != copy:
            return main / folder.relative_to(copy)
    return folder


def main_checkout(folder):
    """The main checkout that a linked working copy in `folder` belongs to; else `folder` itself:
    also when there is none (the repository is bare), git does not know it (its data was moved
    out with --separate-git-dir) or it is gone."""
    data = git_data(folder)
    if data.parent.name != "worktrees":
        return folder
    repository = shared_data(folder)  # <main checkout>/.git
    if repository.name == ".git":
        main = repository.parent
    else:  # a submodule's data lies in the repository around it; the config says where its files are
        try:
            config = (repository / "config").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return folder
        files = re.search(r"^\s*worktree\s*=\s*(.+?)\s*$", config, re.M)
        main = Path(os.path.abspath(repository / files[1].strip('"'))) if files else folder
    return main if main.is_dir() else folder
