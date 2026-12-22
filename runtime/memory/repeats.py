#!/usr/bin/env python3
"""repeats.py STORE: for each lesson just filed, the filed lessons that say much the same. The names
of the new files come on stdin, one per line: hundreds of them are too long for a Windows command.

A cause that keeps coming back deserves a rule. Noticing it used to take reading the whole index,
290,000 characters on a memory of 930 lessons; here the words are compared, weighed by how rare
they are in this memory, and the agent judges the few pairs. Read-only.
"""
import sys

sys.dont_write_bytecode = True

from collections import Counter
import os
from pathlib import Path
import re

from corpus import Corpus
from recall import keys, rarity, tokens

ALIKE = 0.15  # shared words / all words of the pair. In a made-up memory of 929 lessons repeats had
#               0.66 and more, 999 of 1000 unrelated pairs less than 0.16
SHOWN = 3     # the nearest ones are enough to see that a cause keeps coming back
LISTED = 20   # new lessons named; the first filing of an old inbox may find hundreds alike


def words(entry):
    text = re.sub(r"^- date:.*$|^- trigger:", "", entry.text, flags=re.M)
    return {term for term in keys(tokens(text)) if not term.isdigit()}


def alike(entries, names):
    """[(new lesson, [(likeness, other lesson), ...]), ...] for the files in `names`, the most alike
    first."""
    sets = [words(entry) for entry in entries]
    counts = Counter(term for terms in sets for term in terms)
    weight = {term: rarity(count, len(entries)) for term, count in counts.items()}
    total = [sum(weight[term] for term in terms) for terms in sets]
    found = []
    for new, terms, own in zip(entries, sets, total):
        if Path(new.source).name not in names:
            continue
        near = []
        for other, others, its in zip(entries, sets, total):
            shared = sum(weight[term] for term in terms & others) if other is not new else 0
            if shared and shared / (own + its - shared) >= ALIKE:
                near.append((shared / (own + its - shared), other))
        if near:
            near.sort(key=lambda pair: (-pair[0], pair[1].source))
            found.append((new, near[:SHOWN]))
    return sorted(found, key=lambda pair: (-pair[1][0][0], pair[0].source))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    store, names = Path(argv[0]), set(os.fsdecode(sys.stdin.buffer.read()).splitlines())  # a name may be damaged
    corpus = Corpus()
    corpus.curated(store)
    found = alike(corpus.entries, names)
    print(f"like earlier ones: {len(found)} of {len(names)} filed lessons")
    for new, near in found[:LISTED]:
        print(f"- {Path(new.source).name}: {new.title[:200]}")
        for likeness, other in near:
            print(f"    {likeness:.2f} {Path(other.source).name}: {other.title[:200]}")
    if len(found) > LISTED:
        print(f"Not listed: {len(found) - LISTED} more, less alike")
    for issue in corpus.issues:
        print(f"not compared: {issue['source']}: {issue['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
