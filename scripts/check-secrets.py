#!/usr/bin/env python3
"""PreToolUse hook for `git commit`: stop a commit that adds a line that looks like a secret.

Exit code 2 blocks the commit, and Claude Code shows the message on stderr to the agent.
"""
import json
import os
import re
import subprocess
import sys

SECRET_LINE = re.compile(r"^\+.*(api[_-]?key|secret|token|password|private[_-]?key)[^a-z]*[:=]", re.I)


def repo_folder(command, cwd):
    # The hook runs before a "cd <folder> &&" in the command, so find the folder here.
    match = re.search(r"\bcd\s+(\S+)\s*&&", command)
    folder = match.group(1).strip("\"'") if match else "."
    return os.path.join(cwd, os.path.expanduser(folder))


def commit_diff(command, folder):
    # "git commit -a" also commits changes that are not staged.
    base = "HEAD" if re.search(r"\s(-[a-zA-Z]*a[a-zA-Z]*|--all)(\s|$)", command) else "--cached"
    result = subprocess.run(["git", "diff", base, "-U0"], cwd=folder, capture_output=True, text=True)
    return result.stdout


def main():
    event = json.load(sys.stdin)
    command = event["tool_input"]["command"]
    diff = commit_diff(command, repo_folder(command, event.get("cwd") or os.getcwd()))
    hits = [line for line in diff.splitlines() if SECRET_LINE.search(line)]
    if hits:
        print("Commit stopped: these added lines look like secrets. Remove them, or ask the user.",
              *hits[:10], sep="\n", file=sys.stderr)
        sys.exit(2)


main()
