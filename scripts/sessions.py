#!/usr/bin/env python3
"""Show the auditor sessions of all projects, and log the agent calls of each session.

Each session has two files in the sessions folder:
  <project>--<branch>.md   the session file that the auditor keeps for the user
  <project>--<branch>.log  one line for each agent call, written by the hook
The sessions folder is $SESSIONS_DIR, else <vault>/Agent/sessions if the vault is linked,
else ~/.claude/sessions.

Usage:
  sessions.py [--all]            show the open sessions; --all also shows the done sessions
  sessions.py path [--branch B]  print the session file of this folder and branch
  sessions.py hook               log an agent call; Claude Code sends the hook event on stdin
"""

import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

STATUS_ORDER = ["waiting for you", "blocked", "working", "done"]
STATUS_COLORS = {"waiting for you": "33", "blocked": "31", "working": "32", "done": "90"}
IDLE_WARNING = 30 * 60  # A working session with no change for this long can be stopped.
OPEN_LIMIT = 2 * 3600  # A call with no end after this long is not shown as running.
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def sessions_dir(project):
    if os.environ.get("SESSIONS_DIR"):
        return Path(os.environ["SESSIONS_DIR"]).expanduser()
    vault = Path(os.path.normpath(Path(project, os.environ.get("VAULT_DIR", "../vault"))))
    if (vault / "Agent").is_dir():
        return vault / "Agent" / "sessions"
    return Path.home() / ".claude" / "sessions"


def session_path(project, branch=""):
    project = Path(project).resolve()
    folder = sessions_dir(project)
    branch = branch or git_branch(project)
    if not branch:  # A folder that holds more than one repository: use its newest session.
        found = sorted(folder.glob(f"{project.name}--*.md"), key=lambda path: path.stat().st_mtime)
        return found[-1] if found else folder / f"{project.name}--session.md"
    return folder / f"{project.name}--{branch.replace('/', '-')}.md"


def git_branch(project):
    result = subprocess.run(["git", "-C", str(project), "branch", "--show-current"],
                            capture_output=True, text=True)
    return result.stdout.strip()


# Log: one row for each hook event. Fields: time | event | call id | agent | text | more


def read_log(path):
    if not path.exists():
        return []
    return [line.rstrip("\n").split(" | ") for line in path.open() if line.strip()]


def open_calls(rows):
    """Return the start and resume rows that have no end row."""
    ended = {row[2] for row in rows if row[1] == "end"}
    return [row for row in rows if row[1] in ("start", "resume") and row[2] not in ended]


def row_time(row):
    return time.mktime(time.strptime(row[0], TIME_FORMAT))


def log_call(event):
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd", ".")
    log = session_path(project).with_suffix(".log")
    if not log.with_suffix(".md").exists():
        return  # Log only the sessions of the auditor.
    row = call_row(event, read_log(log), project)
    if row:
        with log.open("a") as file:
            file.write(" | ".join([time.strftime(TIME_FORMAT)] + [clean(f) for f in row]) + "\n")


def call_row(event, rows, project):
    """Return the log fields of one hook event, or None."""
    tool_input = event.get("tool_input") or {}
    call_id = "#" + event.get("tool_use_id", "")[-6:]
    caller = f"from {event['agent_type']}" if event.get("agent_type") else ""
    if event.get("tool_name") in ("Agent", "Task"):
        agent = tool_input.get("subagent_type", "general-purpose")
        return ["start", call_id, agent_label(project, agent, tool_input),
                tool_input.get("description", ""), caller]
    if event.get("tool_name") == "SendMessage":
        agent_id = tool_input.get("to", "")
        text = tool_input.get("summary") or tool_input.get("message", "")
        return ["resume", call_id, f"{agent_name(rows, agent_id)} @{agent_id}", text, caller]
    if event.get("hook_event_name") == "SubagentStop":
        agent_type, agent_id = event.get("agent_type", ""), event.get("agent_id", "")
        call = matching_call(rows, agent_type, agent_id)
        if call:
            result = (event.get("last_assistant_message") or "").strip().split("\n")[0]
            run = f"run {duration(time.time() - row_time(call))}"
            return ["end", call[2], f"{agent_type} @{agent_id}", run, result]
    return None


def agent_label(project, agent, tool_input):
    """Return "agent (model:effort)", from the call or else from the agent file."""
    settings = agent_settings(project, agent)
    model = tool_input.get("model") or settings.get("model", "default")
    effort = tool_input.get("effort") or settings.get("effort", "default")
    return f"{agent} ({model}:{effort})"


def agent_settings(project, agent):
    for folder in (Path(project, ".claude"), Path.home() / ".claude"):
        path = folder / "agents" / f"{agent}.md"
        if path.exists():
            parts = path.read_text().split("---")
            pairs = (line.split(":", 1) for line in parts[1].splitlines() if ":" in line)
            return {key.strip(): value.strip() for key, value in pairs}
    return {}


def agent_name(rows, agent_id):
    """Return the agent type of an earlier row of this agent id."""
    for row in reversed(rows):
        if row[3].endswith("@" + agent_id):
            return row[3].split(" @")[0]
    return "agent"


def matching_call(rows, agent_type, agent_id):
    """Return the open row of an agent that stopped: its resume row, else its oldest start row."""
    calls = open_calls(rows)
    resumed = [row for row in calls if row[1] == "resume" and row[3].endswith("@" + agent_id)]
    started = [row for row in calls if row[1] == "start" and row[3].startswith(agent_type + " (")]
    return (resumed + started + [None])[0]


def clean(text):
    return " ".join(str(text).split()).replace("|", "/")[:100]


# Display


def show(include_done):
    folder = sessions_dir(Path.cwd())
    sessions = [read_session(path) for path in sorted(folder.glob("*.md"))]
    sessions = [s for s in sessions if include_done or s["status"] != "done"]
    if not sessions:
        print(f"No open sessions in {folder}")
        return
    sessions.sort(key=lambda s: (rank(s["status"]), -s["updated"]))
    counts = Counter(s["status"] for s in sessions)
    summary = ", ".join(f"{counts[status]} {status}" for status in sorted(counts, key=rank))
    noun = "session" if len(sessions) == 1 else "sessions"
    print(f"{len(sessions)} {noun} in {folder}: {summary}\n")
    for session in sessions:
        print_session(session)


def read_session(path):
    lines = path.read_text().splitlines()
    header = {}
    for line in lines[1:]:
        if line.startswith("## "):
            break
        key, _, value = line.partition(":")
        header[key.strip().lower()] = value.strip()
    log = path.with_suffix(".log")
    return {
        "title": lines[0].lstrip("# ") if lines else path.stem,
        "status": header.get("status", "unknown").lower(),
        "goal": header.get("goal", ""),
        "needs": header.get("needs you", "none"),
        "rows": read_log(log),
        "updated": max(p.stat().st_mtime for p in (path, log) if p.exists()),
    }


def print_session(session):
    status, rows = session["status"], session["rows"]
    print(f"{session['title']:<36} {paint(f'{status.upper():<16}', status)} updated {clock(session['updated'])}")
    print(f"  {'Goal':<10} {session['goal']}")
    if session["needs"].lower() != "none":
        print(f"  {'Needs you':<10} {session['needs']}")
    running = [row for row in open_calls(rows) if time.time() - row_time(row) < OPEN_LIMIT]
    for index, row in enumerate(running):
        label, caller = "Running" if index == 0 else "", f" ({row[5]})" if row[5:] and row[5] else ""
        print(f"  {label:<10} {row[3].split(' @')[0]} {row[4]}{caller}, {duration(time.time() - row_time(row))}")
    ends = [row for row in rows if row[1] == "end"]
    if ends:
        last = ends[-1]
        print(f"  {'Last':<10} {clock(row_time(last))} {last[3].split(' @')[0]} done in {last[4][4:]}: {last[5]}")
    idle = time.time() - session["updated"]
    if status == "working" and not running and idle > IDLE_WARNING:
        print(f"  {'Note':<10} no change for {duration(idle)}. Is the session still open?")
    print()


def rank(status):
    return STATUS_ORDER.index(status) if status in STATUS_ORDER else len(STATUS_ORDER)


def duration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"


def clock(timestamp):
    today = time.strftime("%Y%m%d") == time.strftime("%Y%m%d", time.localtime(timestamp))
    return time.strftime("%H:%M" if today else "%m-%d %H:%M", time.localtime(timestamp))


def paint(text, status):
    if not sys.stdout.isatty():
        return text
    return f"\033[{STATUS_COLORS.get(status, '0')}m{text}\033[0m"


def main(args):
    if args[:1] == ["hook"]:
        log_call(json.load(sys.stdin))
    elif args[:1] == ["path"]:
        path = session_path(Path.cwd(), args[2] if args[1:2] == ["--branch"] else "")
        path.parent.mkdir(parents=True, exist_ok=True)
        print(path)
    else:
        show("--all" in args)


if __name__ == "__main__":
    main(sys.argv[1:])
