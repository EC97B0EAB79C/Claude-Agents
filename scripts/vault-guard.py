#!/usr/bin/env python3
"""PreToolUse hook for Edit, Write, MultiEdit, and NotebookEdit: stop a change in the Daily folder of the vault,
unless the session runs in the vault. A session runs in the vault if its folder is the vault folder
(../vault, or $VAULT_DIR), the master vault, or a folder in them. A deny rule in the settings cannot depend on
the session folder, so this hook decides for Daily. The deny rules of link-vault.sh keep template read only.
Exit code 2 blocks the tool call, and Claude Code shows the message on stderr to the agent.
"""
import json
import os
import sys
from pathlib import Path

GUARDED_FOLDER = "Daily"
MESSAGE = ("Stopped: the Daily notes of the vault are read only in this session. A session that runs in the "
           "vault folder or in the master vault can change them.")


def is_inside(path, folder):
    return path == folder or folder in path.parents


def is_blocked(event, environment):
    """Say if the tool call changes a file in Daily from a session that does not run in the vault."""
    project = Path(environment.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".").resolve()
    vault = Path(os.path.normpath(project / environment.get("VAULT_DIR", "../vault")))
    daily = (vault / GUARDED_FOLDER).resolve()  # In the master vault: Daily is a link.
    tool_input = event.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not target or not daily.is_dir():
        return False
    in_vault = any(is_inside(project, folder) for folder in (vault.resolve(), daily.parent))
    return not in_vault and is_inside(Path(event.get("cwd") or project, target).resolve(), daily)


def main():
    if is_blocked(json.load(sys.stdin), os.environ):
        print(MESSAGE, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
