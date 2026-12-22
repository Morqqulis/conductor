#!/usr/bin/env python3
"""What Conductor does before a file edit (PreToolUse on Edit/Write/MultiEdit/NotebookEdit).

Snapshot: before the FIRST edit of a file in a session, keep its exact bytes, or record that
it did not exist yet. This is the pre-task snapshot SAFE UNDO asks for, taken by the machine
instead of by the agent's memory.
Store: $CONDUCTOR_HOME/snapshots/<session>/index.tsv with one line per file:
    <state>\t<sha256 or ->\t<absolute path>      state = ORIG | ABSENT | TOOBIG
and ORIG copies at <sha256 of the path>.orig. Sessions older than 14 days, or beyond the 40
newest, are removed when a new session starts recording.

Decisions: with the first edit in a part of the project, the owner's decisions recorded for that
part, and those the start of the conversation did not show (memory/decisions.py has the rule).
Off: CONDUCTOR_PART_DECISIONS=0.

Fails open: any problem in this helper prints nothing and exits 0, so an edit is never
blocked by Conductor's own machinery.
"""
import sys

sys.dont_write_bytecode = True

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

MAX_BYTES = 2 * 1024 * 1024
KEEP_DAYS = 14
KEEP_SESSIONS = 40
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def conductor_home():
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(os.environ.get("CONDUCTOR_HOME") or os.path.join(config, "conductor"))


def target(payload):
    """The edited file as an absolute path, or None when the payload names no file."""
    tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
    if not isinstance(tool_input, dict):
        return None
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(raw, str) or not raw or "\0" in raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not cwd:
            return None
        path = Path(cwd) / path
    return Path(os.path.abspath(path))


def prune(root, keep):
    """Drop session folders older than KEEP_DAYS or beyond the KEEP_SESSIONS newest."""
    sessions = [entry for entry in root.iterdir() if entry.is_dir() and not entry.is_symlink() and entry != keep]
    sessions.sort(key=lambda entry: entry.stat().st_mtime, reverse=True)
    cutoff = time.time() - KEEP_DAYS * 86400
    for index, entry in enumerate(sessions):
        if index >= KEEP_SESSIONS - 1 or entry.stat().st_mtime < cutoff:
            shutil.rmtree(entry, ignore_errors=True)


def snapshot(payload):
    path = target(payload)
    session = payload.get("session_id") if isinstance(payload, dict) else None
    if path is None or not isinstance(session, str) or not SESSION_ID.fullmatch(session):
        return
    root = conductor_home() / "snapshots"
    store = root / session
    index = store / "index.tsv"
    if store.is_symlink() or root.is_symlink():
        return
    fresh = not store.exists()
    store.mkdir(parents=True, exist_ok=True)
    if fresh:
        prune(root, store)
    text = str(path)
    if index.exists():
        for line in index.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.split("\t", 2)[-1] == text:
                return  # only the state before the session's FIRST edit matters
    if not path.exists() and not path.is_symlink():
        state, digest = "ABSENT", "-"
    elif path.is_file() and not path.is_symlink():
        size = path.stat().st_size
        if size > MAX_BYTES:
            state, digest = "TOOBIG", "-"
        else:
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            copy = store / (hashlib.sha256(text.encode("utf-8")).hexdigest() + ".orig")
            with tempfile.NamedTemporaryFile(dir=store, delete=False) as handle:
                handle.write(data)
            os.replace(handle.name, copy)
            state = "ORIG"
    else:
        return
    with index.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{state}\t{digest}\t{text}\n")


def part_decisions(payload):
    """Hand over the owner's decisions that this edit is the first to need, once per conversation
    and once per helper."""
    path = target(payload)
    session = payload.get("session_id") if isinstance(payload, dict) else None
    if (path is None or not isinstance(session, str) or not SESSION_ID.fullmatch(session)
            or os.environ.get("CONDUCTOR_PART_DECISIONS") == "0"):
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "memory"))
    import decisions
    agent = payload.get("agent_id")
    agent = agent if isinstance(agent, str) and SESSION_ID.fullmatch(agent) else "-"
    record = conductor_home() / "snapshots" / session / "parts.tsv"
    rows = record.read_text(encoding="utf-8").splitlines() if record.exists() else []
    seen = {row.partition("\t")[2] for row in rows if row.partition("\t")[0] == agent}
    # The folder the conversation was opened in; the payload's own one follows every `cd`.
    opened = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    opened = Path(os.path.abspath(opened)) if isinstance(opened, str) and opened else None
    fresh, text = decisions.for_edit(path, opened, agent != "-", seen)
    if fresh:
        record.parent.mkdir(parents=True, exist_ok=True)
        with record.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write("".join(f"{agent}\t{key}\n" for key in sorted(fresh)))
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}))


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read() or b"{}")  # bytes: UTF-8 whatever the system code page
        try:
            snapshot(payload)
        finally:
            part_decisions(payload)
    except Exception:  # noqa: BLE001 - an edit is never blocked by this helper
        pass
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
