#!/usr/bin/env python3
"""Keep the Agent files of the vault current, without an LLM.

Runs only if the date in Agent/index.md is before today, or with --force.
Writes Agent/index.md again: the index date, then one line for each note.
This removes the lines that agents appended to the index during the day.
Moves the entries of earlier days from Agent/daily-log.md to Agent/update-log.md,
with one line for each date and note.
Usage: vault-index.py [--force] VAULT
"""

import os
import re
import sys
import time
from pathlib import Path

SKIPPED_FOLDERS = {"Agent", "Daily", "template", ".obsidian", ".trash"}
INDEX_HEADER = "Indexed:"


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


def build_index(vault):
    index = []
    for relative, path in note_paths(vault):
        front = frontmatter(read_lines(path))
        date = local_date(os.path.getmtime(path))
        summary = field(front, "summary") or "(no summary)"
        index.append(f"{relative} | {summary} | {tags(front)} | {date}")
    return index


def index_date(index_path):
    """Return the date in the first line 'Indexed: YYYY-MM-DD', or an empty string."""
    if not os.path.exists(index_path):
        return ""
    first_line = (read_lines(index_path) or [""])[0]
    return first_line.removeprefix(INDEX_HEADER).strip()[:10]


def split_log(daily_lines, today):
    """Join entries 'date | path | reason' of earlier days into one line for each date and path.

    Return the joined lines and the lines of today.
    """
    joined, kept = {}, []
    for line in daily_lines:
        parts = [part.strip() for part in line.split("|", 2)]
        if len(parts) == 3 and parts[0] < today:
            joined.setdefault((parts[0], parts[1]), []).append(parts[2])
        elif line.strip():
            kept.append(line)
    old = [f"{date} | {path} | {'; '.join(reasons)}" for (date, path), reasons in sorted(joined.items())]
    return old, kept


def merge_daily_log(agent, today):
    daily_path = os.path.join(agent, "daily-log.md")
    if not os.path.exists(daily_path):
        return
    old, kept = split_log(read_lines(daily_path), today)
    with open(os.path.join(agent, "update-log.md"), "a", encoding="utf-8") as file:
        file.writelines(line + "\n" for line in old)
    write(daily_path, kept)


def read_lines(path):
    return Path(path).read_text(encoding="utf-8").splitlines()


def local_date(timestamp):
    return time.strftime("%Y-%m-%d", time.localtime(timestamp))


def write(path, lines):
    with open(path, "w", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")


def main():
    arguments = sys.argv[1:]
    force = "--force" in arguments
    if force:
        arguments.remove("--force")
    if len(arguments) != 1:
        sys.exit("Error: usage: vault-index.py [--force] VAULT")
    vault = arguments[0]
    agent = os.path.join(vault, "Agent")
    if not os.path.isdir(agent):
        sys.exit(f"Error: folder missing: {agent}")
    index_path = os.path.join(agent, "index.md")
    today = local_date(time.time())
    if not force and index_date(index_path) >= today:
        print(f"index is current ({today})")
        return
    merge_daily_log(agent, today)
    index = build_index(vault)
    write(index_path, [f"{INDEX_HEADER} {time.strftime('%Y-%m-%d %H:%M')}", *index])
    print(f"indexed {len(index)} notes")


if __name__ == "__main__":
    main()
