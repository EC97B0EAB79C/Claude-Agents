#!/usr/bin/env python3
"""Keep the Agent files of the vault current, without an LLM.

Writes Agent/index.md (one line for each note) and Agent/sections.md (one line for each H2).
Joins the update-log entries of earlier days: one line for each date and note.
Usage: vault-index.py VAULT
"""

import os
import re
import sys
import time
from pathlib import Path

SKIPPED_FOLDERS = {"Agent", "template", ".obsidian", ".trash"}


def note_paths(vault):
    for root, folders, files in os.walk(vault, followlinks=True):
        folders[:] = sorted(f for f in folders if f not in SKIPPED_FOLDERS)
        for name in sorted(files):
            if name.endswith(".md"):
                path = os.path.join(root, name)
                yield os.path.relpath(path, vault), path


def frontmatter(lines):
    """Return the frontmatter lines, or an empty list."""
    if not lines or lines[0].strip() != "---":
        return []
    for number, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return lines[1:number]
    return []


def field(front, name):
    for line in front:
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip().strip("\"'")
    return ""


def tags(front):
    inline = field(front, "tags").strip("[]")
    found = [tag for tag in re.split(r"[ ,]+", inline) if tag]
    stripped = [line.rstrip() for line in front]
    if not inline and "tags:" in stripped:  # A YAML list follows the empty "tags:" line.
        for line in front[stripped.index("tags:") + 1 :]:
            if not line.lstrip().startswith("-"):
                break
            found.append(line.lstrip(" -").strip())
    return " ".join(tag.strip("\"'").lstrip("#") for tag in found)


def sections(relative, lines):
    starts = [number for number, line in enumerate(lines, 1) if line.startswith("## ")]
    ends = [start - 1 for start in starts[1:]] + [len(lines)]
    return [f"{relative}:{start}-{end} {lines[start - 1]}" for start, end in zip(starts, ends)]


def build(vault):
    index, outline = [], []
    for relative, path in note_paths(vault):
        lines = read_lines(path)
        front = frontmatter(lines)
        date = local_date(os.path.getmtime(path))
        summary = field(front, "summary") or "(no summary)"
        index.append(f"{relative} | {summary} | {tags(front)} | {date}")
        outline += sections(relative, lines)
    return index, outline


def join_old_log_entries(log_lines, today):
    """Join entries 'date | path | reason' of earlier days into one line for each date and path."""
    joined, kept = {}, []
    for line in log_lines:
        parts = [part.strip() for part in line.split("|", 2)]
        if len(parts) == 3 and parts[0] < today:
            joined.setdefault((parts[0], parts[1]), []).append(parts[2])
        elif line.strip():
            kept.append(line)
    old = [f"{date} | {path} | {'; '.join(reasons)}" for (date, path), reasons in sorted(joined.items())]
    return old + kept


def read_lines(path):
    return Path(path).read_text(encoding="utf-8").splitlines()


def local_date(timestamp):
    return time.strftime("%Y-%m-%d", time.localtime(timestamp))


def write(path, lines):
    with open(path, "w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")


def main():
    if len(sys.argv) != 2:
        sys.exit("Error: usage: vault-index.py VAULT")
    agent = os.path.join(sys.argv[1], "Agent")
    if not os.path.isdir(agent):
        sys.exit(f"Error: folder missing: {agent}")
    index, outline = build(sys.argv[1])
    write(os.path.join(agent, "index.md"), index)
    write(os.path.join(agent, "sections.md"), outline)
    log = os.path.join(agent, "update-log.md")
    if os.path.exists(log):
        lines = read_lines(log)
        write(log, join_old_log_entries(lines, local_date(time.time())))
    print(f"indexed {len(index)} notes, {len(outline)} sections")


if __name__ == "__main__":
    main()
