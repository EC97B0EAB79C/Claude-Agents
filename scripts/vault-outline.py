#!/usr/bin/env python3
"""Print the H1 to H3 headings of a note, with the lines of each section.

Read only the lines of the section that you need, not the whole note.
Usage: vault-outline.py NOTE
Output: one line for each heading, 'first-last # heading'.
"""

import re
import sys
from pathlib import Path

HEADING = re.compile(r"^#{1,3} ")
FENCE = ("```", "~~~")


def headings(lines):
    """Return (line number, level, text) for each heading outside code blocks."""
    found, in_code = [], False
    for number, line in enumerate(lines, 1):
        if line.startswith(FENCE):
            in_code = not in_code
        elif not in_code and HEADING.match(line):
            found.append((number, len(line.split(" ", 1)[0]), line))
    return found


def section_end(found, position, last_line):
    """A section ends before the next heading of the same or a higher level."""
    _, level, _ = found[position]
    for number, next_level, _ in found[position + 1 :]:
        if next_level <= level:
            return number - 1
    return last_line


def main():
    if len(sys.argv) != 2:
        sys.exit("Error: usage: vault-outline.py NOTE")
    lines = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
    found = headings(lines)
    for position, (number, _, text) in enumerate(found):
        print(f"{number}-{section_end(found, position, len(lines))} {text}")


if __name__ == "__main__":
    main()
