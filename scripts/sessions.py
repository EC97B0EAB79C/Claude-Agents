#!/usr/bin/env python3
"""Show the Claude Code sessions of all projects, and keep their status with hooks.

Each session has two files in the sessions folder:
  <project>--<branch>.md   the session file: Status, Goal, Needs you, and Name, then the auditor sections
  <project>--<branch>.log  one line for each prompt and each agent call
The branch is "detached" for a detached HEAD. If another session that still runs owns the file of the
branch, a second session gets <project>--<branch>--<first 8 characters of its session id>.md.
One session has one file: a hook event whose session id is the Session line of an existing session file
(the hook folder may differ from the auditor folder) writes that file; with two such files, the one with
a State section wins. `path` gives that file too, or adds the Session line to the file that it prints.
A hook never sets done in a file with a State section, and a plain session stays working at a Stop while
a background task or a cron runs.
The hooks make the session file at the first prompt and keep Status current. The auditor
writes the Done and Decisions sections. The sessions folder is $SESSIONS_DIR, else
<vault>/Agent/sessions if the vault is linked, else ~/.claude/agent-sessions.
The hooks write each folder that they use to ~/.claude/agent-sessions-folders.txt, so the
display finds the sessions from any directory.

Usage:
  sessions.py [--all]            show the open sessions; --all also shows the done sessions
  sessions.py --watch [SECONDS]  show the sessions again every 2 seconds, or every SECONDS
  sessions.py tui                show the sessions full screen, like htop (sessions_tui.py)
  sessions.py digest             print a 40-column summary: the counts, the sessions that wait, the stuck agents
  sessions.py check              show the folders and the hook settings, to find a missing session
  sessions.py path [--branch B]  print the session file of this folder and branch
  sessions.py hook               handle a hook event; Claude Code sends the event on stdin
  sessions.py selftest           run all hook events against a temporary folder and check the result
"""

import contextlib
import functools
import json
import os
import subprocess
import sys
import time
import traceback
import re
import stat
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

STATUS_ORDER = ["waiting for you", "blocked", "working", "stale", "done", "exited"]
STATUS_COLORS = {"waiting for you": "33", "blocked": "31", "working": "32", "stale": "35", "done": "36",
                 "exited": "90"}
STATUS_MARKS = {"done": "✓ ", "exited": "✕ "}  # Without color, a finished task and a closed session still differ.
STALE_AFTER = 30 * 60  # A working session with no hook event for this long may be closed. Only the display shows it.
OPEN_LIMIT = 2 * 3600  # A call with no end after this long is not shown as running.
MAX_DONE = 5  # The view lists at most this many finished calls of the last turn.
SORT_ORDERS = ["status", "updated", "name", "age"]
CLOSED_STATUSES = ("done", "exited")  # Hidden in the view, unless --all.
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
NOTICE = "Notice: "  # Marks a Needs you line that the hook wrote for a question.
IDLE_NOTICE = "Claude is waiting for your input"  # The Notification after 60 s without input.
STATUS_EVENTS = ("UserPromptSubmit", "Stop", "Notification", "SessionEnd", "PermissionRequest",
                 "PreToolUse", "PostToolUse", "PostToolUseFailure")
PLACEHOLDER_EVENTS = ("UserPromptSubmit", "Stop", "SessionEnd")  # Events that look for a file of an earlier branch.
AGENT_TOOLS = ("Agent", "Task", "SendMessage")
REGISTRY = Path.home() / ".claude" / "agent-sessions-folders.txt"
HOOK_LOG = Path.home() / ".claude" / "sessions-hook.log"
HOOK_LOG_LIMIT = 256 * 1024
HOOK_LOG_REPEAT_ROWS = 20
TEMP_FILE_MAX_AGE = 3600  # A tmp file of a killed hook that is older than this is removed.
TEMP_FILE_PATTERN = re.compile(r"^\..+\.(md|log)\.\d+\.tmp$")
HOOK_LOCK = Path.home() / ".claude" / "sessions-hook.lock"
LOCK_WAIT = 3.0  # Seconds. A hook that waits longer goes on without the lock: a late row beats a hung tool call.
LOCK_POLL = 0.05
GIT_TIMEOUT = 3  # A slow or hung git must not hold up each tool call.
DETACHED = "detached"  # The branch name of a detached HEAD: a rebase, a bisect, or a checked out commit.
TAIL_BYTES = 1024 * 1024  # Claude Code writes the session name again near the end of the transcript.
CLOSED_STATE = "## Closed state"  # The State section of auditor work that was done when a new prompt came.
SESSION_ID_LENGTH = 8  # Of the session id in the name of a second session file on one branch.


def sessions_dir(project):
    if os.environ.get("SESSIONS_DIR"):
        return Path(os.environ["SESSIONS_DIR"]).expanduser()
    vault = Path(os.path.normpath(Path(project, os.environ.get("VAULT_DIR", "../vault"))))
    if (vault / "Agent").is_dir():
        return vault / "Agent" / "sessions"
    return Path.home() / ".claude" / "agent-sessions"  # Not ~/.claude/sessions: Claude Code uses it.


def known_folders():
    """Return the sessions folders that the hooks wrote to."""
    return REGISTRY.read_text().splitlines() if REGISTRY.exists() else []


def register(folder):
    folder = str(folder.resolve())
    if folder not in known_folders():
        REGISTRY.parent.mkdir(parents=True, exist_ok=True)
        with REGISTRY.open("a") as file:
            file.write(folder + "\n")


def session_path(project, branch, session_id=""):
    """Return the session file of the folder, the branch, and the session. If another session that still runs
    owns the file of the branch, this session gets its own file, so that two sessions do not write one file."""
    project = Path(project).resolve()
    folder = sessions_dir(project)
    shared = folder / f"{project.name}--{(branch or 'session').replace('/', '-')}.md"
    own = shared.with_name(f"{shared.stem}--{session_id[:SESSION_ID_LENGTH]}.md")
    if not branch:  # A folder that holds more than one repository: use its newest file that is free.
        found = sorted(folder.glob(f"{project.name}--*.md"), key=lambda path: path.stat().st_mtime, reverse=True)
        taken = shared.exists() and session_id  # Else the file is free: it was not found, or no session asks.
        return next((path for path in found if not owned_by_other(path, session_id)), own if taken else shared)
    if session_id and (own.exists() or owned_by_other(shared, session_id)):
        return own
    return shared


def file_of_session(session_id, *folders):
    """Return the session file that has this session id in its Session line, or None. A file with a State
    section wins, so that the hooks and the auditor write one file. The folders are the first one, and then
    the folders that the hooks know: the hook folder and the auditor folder can have other sessions folders."""
    if not session_id:
        return None
    found = []
    for folder in dict.fromkeys([Path(name) for name in (*folders, *known_folders())]):
        for path in folder.glob("*.md"):
            with contextlib.suppress(OSError):
                text = path.read_text()
                if read_header(text).get("session") == session_id:
                    found.append((path, "## State" in text))
    return max(found, key=lambda item: item[1], default=(None,))[0]


def linked_file(session_id, project, computed):
    """Return the file of this session that the hook must write in place of the computed file, or None. A file of
    the same project without a State section is an earlier branch: move_placeholders moves it, so it stays out."""
    found = file_of_session(session_id, sessions_dir(project))
    if found is None or found == computed:
        return None
    same_project_placeholder = found.name.split("--")[0] == computed.name.split("--")[0] and "## State" not in found.read_text()
    return None if same_project_placeholder else found


def owned_by_other(path, session_id):
    """Say if another session that still runs writes the session file: it works, or it waits for the user.
    A session that ended clears its Session line, and a working session with no event for STALE_AFTER
    may be closed: their files are free."""
    try:
        header = read_header(path.read_text())
    except FileNotFoundError:
        return False
    owner, status = header.get("session", ""), header.get("status", "").lower()
    if owner in ("", session_id):
        return False
    return status == "waiting for you" or (status == "working" and time.time() - last_event_time(path) < STALE_AFTER)


def last_event_time(path):
    """Return the time of the last hook event of a session: the mtime of its log, or of its file."""
    return max(file.stat().st_mtime for file in (path, path.with_suffix(".log")) if file.exists())


class GitFailed(Exception):
    """git did not tell the branch of a work tree, so the session file of the event is not known."""


def inside_work_tree(project):
    """Say if the folder or a parent folder has .git. It needs no git, so that a folder outside git
    still works when git is missing."""
    folder = Path(project).resolve()
    return any((parent / ".git").exists() for parent in (folder, *folder.parents))


def git_branch(project):
    """Return the branch of the folder, DETACHED for a detached HEAD, or "" for a folder outside git.
    Raise GitFailed if git cannot tell the branch of a work tree."""
    if not inside_work_tree(project):
        return ""
    try:
        result = subprocess.run(["git", "-C", str(project), "branch", "--show-current"],
                                capture_output=True, text=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:  # No git, or git timed out.
        raise GitFailed(f"{type(error).__name__}: {error}") from error
    if result.returncode != 0:
        raise GitFailed(result.stderr.strip() or f"git ended with exit code {result.returncode}")
    return result.stdout.strip() or DETACHED


# Log: one row for each hook event. Fields: time | event | call id | agent | text | more
# Events: prompt, start (an agent call), resume (a SendMessage), launch (the call runs on
# in the background: the agent field has the agent id), end, and skill (a skill load: the call
# id of an agent call for a skill that its agent file preloads). In a subagent, more is
# "from <agent type> @<agent id>". The end row and the launch row of an agent call have one more
# field: the model that ran the call. An ask row holds a question to the user: the call id (or -),
# who asks (main, or "<agent type> @<agent id>"; older logs have the agent type only), and the same
# 100 characters that Needs you holds. An answered
# row (call id -, agent who or *, text -) closes the open asks of who, or all of them for *.
# Logs from before ask rows have none: the viewers then use the Needs you line.


def read_log(path):
    if not path.exists():
        return []
    rows = (line.split(" | ") for line in path.read_text().split("\n") if line.strip())
    return [row for row in rows if is_complete(row)]


def is_complete(row):
    """Say if the row has all 5 fields and a time. The hook appends while a reader reads, so the
    last row can be cut."""
    try:
        parse_time(row[0])
    except ValueError:
        return False
    return len(row) >= 5


def running_calls(rows, now):
    """Return the open calls that are young enough to be running."""
    return [row for row in open_calls(rows) if now - row_time(row) < OPEN_LIMIT]


def open_calls(rows):
    """Return the start and resume rows that have no end row."""
    ended = {row[2] for row in rows if row[1] == "end"}
    return [row for row in rows if row[1] in ("start", "resume") and row[2] not in ended]


def row_time(row):
    return parse_time(row[0])


@functools.lru_cache(maxsize=None)
def parse_time(text):
    """Return the epoch seconds of a log time. The viewer asks for the time of each row many times on each
    screen, and strptime is slow: the cache parses each time once. It holds one entry for each log row."""
    return time.mktime(time.strptime(text, TIME_FORMAT))


def handle_hook(event):
    if event.get("prompt", "").startswith("<task-notification>"):
        return  # Claude Code sends the result of a background agent as a prompt. The user did not write it.
    project = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd", ".")
    try:
        branch = git_branch(project)  # Before the lock: git is slow, and the lock must be held a short time.
    except GitFailed as error:
        hook_log_once("git", "", str(error))
        return  # Without the branch, the hook cannot tell which session file is the file of this session.
    session_id = event.get("session_id", "")
    path = session_path(project, branch, session_id)
    path = linked_file(session_id, project, path) or path
    title = f"{Path(project).resolve().name} / {branch or 'no branch'}"
    work = read_before_lock(event, project, path, title)
    with hook_lock():
        record_event(event, work)


@dataclass(frozen=True)
class HookWork:
    """What a hook event needs from slow reads, so that the lock covers only the writes."""
    project: str
    path: Path
    title: str
    session_title: str  # The session name from the end of the transcript, or "".
    old_files: list  # Session files of an earlier branch with this session id.


def read_before_lock(event, project, path, title):
    name = event.get("hook_event_name")
    session_title = session_name(event.get("transcript_path")) if name in ("UserPromptSubmit", "Stop") else ""
    look_for_old = not path.exists() or name in PLACEHOLDER_EVENTS  # Else it reads each project file.
    old_files = placeholder_files(path, event.get("session_id", "")) if look_for_old else []
    return HookWork(project, path, title, session_title, old_files)


def touch_heartbeat(log):
    """Move the mtime of the log, so that a working session with no row still shows a recent event.
    Not the session file: Obsidian would load the note again."""
    with contextlib.suppress(OSError):
        os.utime(log)


def record_event(event, work):
    path, project = work.path, work.project
    move_placeholders(work)
    if event.get("hook_event_name") in STATUS_EVENTS:
        update_status(event, work)
    if path.exists():
        register(path.parent)
        log = path.with_suffix(".log")
        rows = log_rows(event, read_log(log), project)
        text = "".join(" | ".join([time.strftime(TIME_FORMAT)] + [clean(f) for f in row]) + "\n" for row in rows)
        if text:  # One write, so that rows of parallel hooks do not mix.
            with log.open("a") as file:
                file.write(text)
        touch_heartbeat(log)


def hook_log_once(kind, event_name, text):
    """Like hook_log, but skip the row if one of the last rows has the same fault, so that a fault
    that comes with each event does not push the other rows out of the log."""
    try:
        tail = HOOK_LOG.read_text().splitlines()[-HOOK_LOG_REPEAT_ROWS:]
    except OSError:
        tail = []
    if not any(row.endswith(f" | {kind} | {event_name} | {' '.join(text.split())}") for row in tail):
        hook_log(kind, event_name, text)


def hook_log(kind, event_name, text):
    """Add one row to the hook log. The hook cannot report on stdout or stderr, so this log is
    the only place where a fault shows."""
    try:
        if HOOK_LOG.exists() and HOOK_LOG.stat().st_size > HOOK_LOG_LIMIT:
            os.replace(HOOK_LOG, HOOK_LOG.with_suffix(".log.1"))
        HOOK_LOG.parent.mkdir(parents=True, exist_ok=True)
        row = " | ".join([time.strftime(TIME_FORMAT), kind, event_name, " ".join(text.split())])
        with HOOK_LOG.open("a") as file:
            file.write(row + "\n")
    except OSError:
        pass


def acquire_lock(path):
    """Return the file descriptor that holds the lock, or None if the hook must go on without it.
    A hook that cannot lock must still run, so each fault here is a row in the hook log."""
    try:
        import fcntl
    except ImportError:  # Python on Windows has no fcntl module.
        hook_log("lock", "", "no fcntl: no lock")
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as error:
        hook_log("lock", "", f"cannot open the lock file: {error}")
        return None
    deadline = time.monotonic() + LOCK_WAIT
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return descriptor
        except BlockingIOError:
            if time.monotonic() >= deadline:
                hook_log("lock", "", "busy")
                break
            time.sleep(LOCK_POLL)
        except OSError as error:  # No locks on this file system, for example NFS, SMB, or FUSE.
            hook_log("lock", "", f"flock failed: {error}")
            break
    os.close(descriptor)
    return None


@contextlib.contextmanager
def hook_lock(path=HOOK_LOCK):
    """Hold an exclusive lock, so that hooks in parallel do not lose each other's changes. The
    kernel frees the lock when the process ends, also if it is killed."""
    descriptor = acquire_lock(path)
    try:
        yield
    finally:
        if descriptor is not None:
            os.close(descriptor)


def write_atomic(path, text):
    """Write the file so that a reader sees the old text or the new text, never a cut file. The
    temp name starts with a dot and ends with .tmp, so no *.md or *.log pattern finds it."""
    target = Path(os.path.realpath(path))  # A link to the file stays a link.
    remove_old_temp_files(target.parent)
    temp = target.parent / f".{target.name}.{os.getpid()}.tmp"
    try:
        temp.write_text(text)
        if target.exists():
            os.chmod(temp, stat.S_IMODE(target.stat().st_mode))
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temp.unlink()
        raise


def remove_old_temp_files(folder):
    """Remove the tmp files that a killed hook left. Only names that write_atomic makes, and only old ones."""
    limit = time.time() - TEMP_FILE_MAX_AGE
    with contextlib.suppress(OSError):
        for temp in folder.glob(".*.tmp"):
            if TEMP_FILE_PATTERN.match(temp.name) and temp.stat().st_mtime < limit:
                temp.unlink()


def stop_probe_text(event):
    """Return what the Stop payload has: its keys, and if last_assistant_message is there. Never the text."""
    message = event.get("last_assistant_message")
    state = "missing" if message is None else "empty" if not str(message).strip() else f"present len={len(str(message))}"
    return f"last_assistant_message={state} keys={sorted(event)}"


def run_hook(stream):
    """Handle one hook event. A fault goes to the hook log; the hook always ends without an error."""
    event_name = ""
    try:
        event = json.load(stream)
        event_name = str(event.get("hook_event_name", ""))
        if event_name == "Stop":  # Probe: remove it when the logs show if Stop has a message.
            hook_log("probe", "Stop", stop_probe_text(event))
        handle_hook(event)
    except Exception:
        hook_log("error", event_name, " / ".join(traceback.format_exc().splitlines()))


# Session file: the hooks keep the header current. The auditor adds a "## State" section.


def update_status(event, work):
    """Set Status and Needs you from a main session event. Make the file at the first prompt."""
    name, path = event["hook_event_name"], work.path
    if not path.exists():
        if name != "UserPromptSubmit":
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, f"# {work.title}\nStatus: working\nGoal: {clean(event.get('prompt', ''))}\nNeeds you: none\n")
    if name == "UserPromptSubmit":
        close_done_state(path)
    text = path.read_text()
    header, by_auditor = read_header(text), "## State" in text
    status, needs = header.get("status", "").lower(), header.get("needs you", "none")
    changes = {"Session": event.get("session_id", "")}
    if name == "UserPromptSubmit":
        changes.update(prompt_changes(event, header, by_auditor))
    if work.session_title:
        changes["Name"] = clean(work.session_title)
    if name == "Stop" and needs.startswith(NOTICE):
        changes["Needs you"] = "none"
    if name == "Stop" and status == "working":
        waiting_for_agents = bool(running_calls(read_log(path.with_suffix(".log")), time.time())) \
            or bool(event.get("background_tasks")) or bool(event.get("session_crons"))  # A list or a dict: truthy if it holds work.
        changes.update(stop_changes(event.get("last_assistant_message"), by_auditor, waiting_for_agents))
    changes.update(question_changes(event, header, path.with_suffix(".log")))
    if name == "SessionEnd":
        changes.update(session_end_changes(by_auditor, status))
    write_header(path, changes)


def close_done_state(path):
    """Rename the State section of auditor work that is done, because a new prompt starts new work. The hooks
    then keep the file like a file of their own, and auditor Start step 2 finds no open work in it."""
    text = path.read_text()
    if "## State" in text and read_header(text).get("status", "").lower() == "done":
        write_atomic(path, re.sub(r"^## State\b.*$", CLOSED_STATE, text, flags=re.M))


def prompt_changes(event, header, by_auditor):
    """Return the header changes for a prompt. In a file of an earlier session, the new session loses the
    Name of the earlier one, and in a file of the hooks, it gets the prompt as Goal. The auditor writes
    the Goal of its own file."""
    changes = {"Status": "working", "Needs you": "none"}
    if header.get("session", "") != event.get("session_id", ""):
        if header.get("name"):
            changes["Name"] = ""
        if not by_auditor:
            changes["Goal"] = clean(event.get("prompt", ""))
    return changes


def asker(event):
    """Return who asks or answers in an event: main, or the agent type and id of a subagent. The id keeps
    two agents of one type apart, so that a tool call of one does not answer the question of the other."""
    agent_type, agent_id = event.get("agent_type"), event.get("agent_id")
    if not agent_type:
        return "main"
    return f"{agent_type} @{agent_id}" if agent_id else agent_type


def question_changes(event, header, log):
    """Return the header changes for a question, or for a tool event of the agent that asked, which means
    that the user answered. Then Needs you shows the oldest open question of another agent, if any."""
    who, asked = asker(event), question(event)
    status, needs = header.get("status", "").lower(), header.get("needs you", "none")
    if asked and status == "working":
        return {"Status": "waiting for you", "Needs you": notice(who, clean(asked))}
    answered = event["hook_event_name"] in ("PostToolUse", "PostToolUseFailure") and needs.startswith(notice(who))
    if not answered:
        return {}
    others = [(row_who, text) for _, row_who, text in pending_questions(read_log(log)) if row_who != who]
    if others:
        return {"Needs you": notice(*others[0])}
    return {"Status": "working", "Needs you": "none"}


def notice(who, text=""):
    """Return the Needs you text of a question that the hook writes. With no text, return its start."""
    return f"{NOTICE}{who} asks: {text}"


def session_end_changes(by_auditor, status):
    """Return the header changes at the end of a session. The empty Session line tells that no session
    writes the file now, so that the next session on this branch can take it."""
    if not by_auditor:
        return {"Session": "", "Status": "exited", "Needs you": "none"}
    if status == "working":
        return {"Session": "", "Status": "waiting for you", "Needs you": "The session ended. Say continue in a new session."}
    return {"Session": ""}


def reply_is_question(message: str) -> bool:
    """Return True if the reply ends with a question mark, so the user must answer."""
    return (message or "").rstrip(" \n\t*_`\"')").endswith(("?", "？"))


def stop_changes(message, by_auditor, waiting_for_agents):
    """Return the header changes for a Stop of a working session. A question always waits for you.
    The main turn also ends when it waits for agents that run on: the session keeps working, and
    the Stop after the agents' result settles it. An auditor session has more turns to come, so it
    only ever waits; a plain session is done."""
    # A question has no NOTICE prefix: PostToolUse resets only NOTICE lines. The next prompt resets it.
    if reply_is_question(message):
        return {"Status": "waiting for you", "Needs you": f"Question: {clean(message[-100:])}"}
    if waiting_for_agents:
        return {}
    if not message or by_auditor:
        return {"Status": "waiting for you"}
    return {"Status": "done", "Needs you": "none"}


def session_name(transcript):
    """Return the session name from the end of the transcript: the /rename name, else the name that
    Claude Code made. Return "" if the session has no name yet."""
    if not transcript or not Path(transcript).is_file():
        return ""
    with open(transcript, "rb") as file:
        file.seek(max(0, file.seek(0, 2) - TAIL_BYTES))
        lines = file.read().decode("utf-8", "replace").splitlines()
    names = {}
    for line in (line for line in lines if '"custom-title"' in line or '"ai-title"' in line):
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # The first line of the tail can be a part of a line.
        names[entry.get("type")] = entry.get("customTitle") or entry.get("aiTitle") or ""
    return names.get("custom-title") or names.get("ai-title", "")


def question(event):
    """Return the question that a hook event asks the user, or "" if it asks none."""
    name, tool_input = event["hook_event_name"], event.get("tool_input") or {}
    if name == "Notification":
        return "" if is_idle_notice(event) else event.get("message", "")
    if name == "PermissionRequest":
        detail = tool_input.get("command") or tool_input.get("file_path") or tool_input.get("description", "")
        return f"allow {event.get('tool_name')}? {detail}"
    if name == "PreToolUse" and event.get("tool_name") == "AskUserQuestion":
        return ((tool_input.get("questions") or [{}])[0]).get("question", "")
    return ""


def placeholder_files(path, session_id):
    """Return the session files that the hook made for this session on an earlier branch."""
    if not session_id:
        return []
    project = path.name.split("--")[0]
    found = []
    for old in path.parent.glob(f"{project}--*.md"):
        try:
            text = old.read_text()
        except FileNotFoundError:
            continue  # Another hook moved it.
        if old != path and f"Session: {session_id}\n" in text and "## State" not in text:
            found.append(old)
    return found


def move_placeholders(work):
    """Move the files that placeholder_files found into the file of this branch."""
    path = work.path
    for old in work.old_files:
        try:
            text = old.read_text()
        except FileNotFoundError:
            continue  # Another hook moved it after the search.
        old_log, log = old.with_suffix(".log"), path.with_suffix(".log")
        if old_log.exists():
            write_atomic(log, old_log.read_text() + (log.read_text() if log.exists() else ""))
            old_log.unlink()
        if not path.exists():
            write_atomic(path, f"# {work.title}\n" + text.split("\n", 1)[1])
        old.unlink()


def read_header(text):
    """Return the "Key: value" lines above the first section, with lower-case keys."""
    header = {}
    for line in text.splitlines()[1:]:
        if line.startswith("## "):
            break
        key, _, value = line.partition(":")
        header[key.strip().lower()] = value.strip()
    return header


def write_header(path, changes):
    """Set "Key: value" lines above the first section. Add a key that is not there."""
    lines = path.read_text().splitlines()
    end = next((i for i, line in enumerate(lines) if line.startswith("## ")), len(lines))
    for key, value in changes.items():
        index = next((i for i in range(1, end) if lines[i].lower().startswith(key.lower() + ":")), None)
        if index is None:
            index = max(i for i in range(end) if lines[i].strip()) + 1
            lines.insert(index, "")
            end += 1
        lines[index] = f"{key}: {value}".rstrip()
    text = "\n".join(lines) + "\n"
    if text != path.read_text():
        write_atomic(path, text)


def log_rows(event, rows, project):
    """Return the log rows of one hook event: none, one, or an end row for each open call, and the
    ask or answered row of a question."""
    return call_rows(event, rows, project) + question_rows(event, rows)


def call_rows(event, rows, project):
    if event.get("hook_event_name") == "SessionEnd":
        return [["end", row[2], call_agent(rows, row[2]), "stopped", "the session ended"] for row in open_calls(rows)]
    row = call_row(event, rows, project)
    if row and row[0] == "start":
        agent = (event.get("tool_input") or {}).get("subagent_type", "general-purpose")
        return [row] + [["skill", row[1], skill, "preloaded", ""] for skill in preloaded_skills(project, agent)]
    return [row] if row else []


def question_rows(event, rows):
    """Return the ask row of a question, or the answered row that closes open asks, like the Needs you
    line of update_status: a tool event of the agent that asked, Stop, and SessionEnd close them."""
    name, who = event.get("hook_event_name"), asker(event)
    asked, open_by = question(event), {row_who for _, row_who, _ in pending_questions(rows)}
    if asked and not (name == "Notification" and who in open_by):
        call_id = "#" + event["tool_use_id"][-6:] if event.get("tool_use_id") else "-"
        return [["ask", call_id, who, asked, ""]]
    if name in ("PostToolUse", "PostToolUseFailure") and who in open_by:
        return [["answered", "-", who, "-", ""]]
    if name in ("Stop", "SessionEnd") and open_by:
        return [["answered", "-", "*", "-", ""]]
    return []


def is_idle_notice(event):
    """Say if a Notification only tells that the session is idle. It asks no question, and no
    tool event would close it: as an ask it would stay open until the next prompt."""
    return (event.get("notification_type") == "idle_prompt"
            or str(event.get("message", "")).startswith(IDLE_NOTICE))


def pending_questions(rows):
    """Return (time, who, text) of the ask rows after the last prompt that no later answered row of
    the same who, or of *, closes. The prompt answers all questions."""
    last_prompt = max((i for i, row in enumerate(rows) if row[1] == "prompt"), default=-1)
    pending = []
    for row in rows[last_prompt + 1:]:
        if row[1] == "ask":
            pending.append((row_time(row), row[3], row[4]))
        elif row[1] == "answered":
            pending = [item for item in pending if row[3] not in ("*", item[1])]
    return pending


def call_row(event, rows, project):
    """Return the log fields of one hook event, or None. Rows link to a call only by exact ids."""
    name, tool = event.get("hook_event_name"), event.get("tool_name")
    tool_input = event.get("tool_input") or {}
    call_id = "#" + event.get("tool_use_id", "")[-6:]
    caller = f"from {event['agent_type']} @{event.get('agent_id', '')}" if event.get("agent_type") else ""
    if name == "UserPromptSubmit":
        return ["prompt", "-", "you", event.get("prompt", ""), ""]
    if name == "PreToolUse" and tool in ("Agent", "Task"):
        agent = tool_input.get("subagent_type", "general-purpose")
        return ["start", call_id, agent_label(project, agent, tool_input),
                tool_input.get("description", ""), caller]
    if name == "PreToolUse" and tool == "SendMessage":
        agent_id = tool_input.get("to", "")
        text = tool_input.get("summary") or tool_input.get("message", "")
        return ["resume", call_id, f"{agent_name(rows, agent_id)} @{agent_id}", text, caller]
    if name == "PreToolUse" and tool == "Skill":
        return ["skill", call_id, tool_input.get("skill", ""), tool_input.get("args", ""), caller]
    if name == "PostToolUse" and tool in AGENT_TOOLS:
        return result_row(event, rows, call_id)
    if name == "PostToolUseFailure" and tool in AGENT_TOOLS:
        return ["end", call_id, "-", "failed", first_line(event.get("error"))]
    if name == "SubagentStop":
        agent_id = event.get("agent_id", "")
        call = launched_call(rows, agent_id)
        if call:  # No launch row: the call ran in the foreground, and its PostToolUse writes the end.
            run = f"run {duration(time.time() - row_time(call))}"
            return ["end", call[2], f"{event.get('agent_type', '')} @{agent_id}", run,
                    first_line(event.get("last_assistant_message"))]
    return None


def result_row(event, rows, call_id):
    """Return the end row of a call that is done, or the launch row of a call that runs on."""
    response = event.get("tool_response") or {}
    agent_id = response.get("agentId") or response.get("resumedAgentId")
    label = f"{response.get('agentType') or call_agent(rows, call_id)} @{agent_id}"
    if response.get("status") == "completed":
        run = f"run {duration(response.get('totalDurationMs', 0) / 1000)}"
        return ["end", call_id, label, run, first_line(response.get("content")), response.get("resolvedModel", "")]
    if agent_id:
        return ["launch", call_id, label, "", "", response.get("resolvedModel", "")]
    return ["end", call_id, "-", "sent", ""]  # The message went to a session, not to a subagent.


def call_agent(rows, call_id):
    """Return the agent type of the start or resume row of a call."""
    row = next((row for row in rows if row[2] == call_id and row[1] in ("start", "resume")), None)
    return row[3].split(" (")[0].split(" @")[0] if row else "agent"


def launched_call(rows, agent_id):
    """Return the oldest launch row of this agent that has no end row."""
    ended = {row[2] for row in rows if row[1] == "end"}
    return next((row for row in rows if row[1] == "launch" and row[3].endswith("@" + agent_id)
                 and row[2] not in ended), None)


def first_line(content):
    """Return the first line of a result that has more than one word. Skip a heading such as "**Answer**"."""
    if isinstance(content, list):
        content = "\n".join(block.get("text", "") for block in content if isinstance(block, dict))
    lines = [line.strip(" #*_:") for line in str(content or "").splitlines() if line.strip(" #*_:")]
    return next((line for line in lines if " " in line), lines[0] if lines else "")


def agent_label(project, agent, tool_input):
    """Return "agent (model:effort)", from the call or else from the agent file."""
    settings = agent_settings(project, agent)
    model = tool_input.get("model") or settings.get("model", "default")
    effort = tool_input.get("effort") or settings.get("effort", "default")
    return f"{agent} ({model}:{effort})"


def agent_frontmatter(project, agent):
    """Return the frontmatter lines of the agent file, from the project or else from ~/.claude."""
    for folder in (Path(project, ".claude"), Path.home() / ".claude"):
        path = folder / "agents" / f"{agent}.md"
        if path.exists():
            return path.read_text().split("---")[1].splitlines()
    return []


def agent_settings(project, agent):
    pairs = (line.split(":", 1) for line in agent_frontmatter(project, agent) if ":" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def preloaded_skills(project, agent):
    """Return the skills of the agent file: "skills: a, b", or one "- name" line for each skill."""
    skills, inside = [], False
    for line in agent_frontmatter(project, agent):
        if line.startswith("skills:"):
            inside = True
            skills += [name.strip() for name in line[7:].strip(" []").split(",") if name.strip()]
        elif inside and line.strip().startswith("- "):
            skills.append(line.strip()[2:].strip())
        elif line.strip():
            inside = False
    return skills


def agent_name(rows, agent_id):
    """Return the agent type of an earlier row of this agent id."""
    for row in reversed(rows):
        if row[3].endswith("@" + agent_id):
            return row[3].split(" @")[0]
    return "agent"


def clean(text):
    return " ".join(str(text).split()).replace("|", "/")[:100]


# Display


def display_folders():
    """Return the folder of this directory and the folders that the hooks wrote to."""
    folders = [sessions_dir(Path.cwd())]
    if not os.environ.get("SESSIONS_DIR"):
        folders += [Path(line) for line in known_folders()]
    unique = {}
    for folder in folders:
        if folder.is_dir():
            unique.setdefault(folder.resolve(), folder)
    return list(unique.values())


def sort_sessions(shown, order, now):
    """Return the sessions in this order: status (the most urgent first), updated (newest first),
    name (project / branch, A to Z), or age (the longest idle first, the age that the stale rule uses)."""
    keys = {"status": lambda s: (rank(s["status"]), -s["updated"]),
            "updated": lambda s: -s["updated"],
            "name": lambda s: (s["title"].lower(), -s["updated"]),
            "age": lambda s: -(now - s["updated"])}
    return sorted(shown, key=keys[order])


def load_sessions(include_done, order="status"):
    """Return the folders, all sessions, and the sessions to show, in this order."""
    folders, every = display_folders(), []
    for path in (path for folder in folders for path in sorted(folder.glob("*.md"))):
        try:
            every.append(read_session(path))
        except FileNotFoundError:
            continue  # A hook moved the file after the glob.
    shown = [s for s in every if include_done or s["status"] not in CLOSED_STATUSES]
    return folders, every, sort_sessions(shown, order, time.time())


def render(include_done):
    folders, every, sessions = load_sessions(include_done)
    where = ", ".join(map(str, folders)) or str(sessions_dir(Path.cwd()))
    if not sessions:
        done = len(every)
        hint = f" {done} done: add --all to see them." if done else " Run 'sessions.py check'."
        return f"No open sessions in {where}.{hint}\n"
    counts = Counter(s["status"] for s in sessions)
    summary = ", ".join(f"{counts[status]} {status}" for status in sorted(counts, key=rank))
    noun = "session" if len(sessions) == 1 else "sessions"
    lines = [f"{len(sessions)} {noun} in {where}: {summary}", ""]
    for session in sessions:
        lines += session_lines(session) + [""]
    return "\n".join(lines) + "\n"


def watch(include_done, seconds):
    """Draw the sessions again every few seconds, until the user presses Ctrl+C."""
    try:
        while True:
            screen = render(include_done)
            top = f"{time.strftime('%H:%M:%S')}  new view every {seconds}s, Ctrl+C to stop"
            print(f"\033[H\033[J{top}\n\n{screen}", end="", flush=True)
            time.sleep(seconds)
    except KeyboardInterrupt:
        print()


def last_probe_row():
    """Return the newest probe row of the hook log, also from the rotated log. Return "" if none."""
    for log in (HOOK_LOG, HOOK_LOG.with_suffix(".log.1")):
        probes = [line for line in log.read_text().splitlines() if " | probe | " in line] if log.exists() else []
        if probes:
            return probes[-1]
    return ""


def check():
    """Print the facts that show why a session does not appear."""
    project = Path.cwd()
    print(f"Folder for this directory: {sessions_dir(project)}")
    folders = known_folders()
    print("Folders that the hooks wrote to:" + ("" if folders else " none. The hooks did not run on this computer."))
    for folder in folders:
        print(f"  {folder}: {len(list(Path(folder).glob('*.md')))} session files")
    probe = last_probe_row()
    print(f"Stop probe: {probe or 'none yet'}")  # Remove with the probe in run_hook.
    for settings in (project / ".claude" / "settings.json", Path.home() / ".claude" / "settings.json"):
        found = settings.exists() and "sessions.py" in settings.read_text()
        print(f"Hooks in {settings}: {'yes' if found else 'no'}")


def shown_status(status, updated, now):
    """Return "stale" for a working session with no hook event for STALE_AFTER, else the status.
    The file keeps "working": the next prompt sets it again."""
    return "stale" if status == "working" and now - updated > STALE_AFTER else status


def status_with_calls(status, updated, now, has_running_call):
    """Return the status to show. A session that an older hook marked done still has agents that
    run: it works. A working session with a running call is not stale."""
    if has_running_call:
        return "working" if status == "done" else status
    return shown_status(status, updated, now)


def read_session(path):
    text = path.read_text()
    lines, header = text.splitlines(), read_header(text)
    rows = read_log(path.with_suffix(".log"))
    updated = last_event_time(path)
    status = header.get("status", "unknown").lower()
    now = time.time()
    if "## State" not in text:  # An auditor session writes its own status.
        status = status_with_calls(status, updated, now, bool(running_calls(rows, now)))
    return {
        "path": path,
        "text": text,
        "title": lines[0].lstrip("# ") if lines else path.stem,
        "status": status,
        "goal": header.get("goal", ""),
        "name": header.get("name", ""),
        "session_id": header.get("session", ""),
        "header_time": path.stat().st_mtime,
        "needs": header.get("needs you", "none"),
        "rows": rows,
        "updated": updated,
    }


def session_lines(session):
    status, rows = session["status"], session["rows"]
    lines = [f"{session['title']:<36} {paint(shown_text(status), status)} updated {clock(session['updated'])}",
             f"  {'Name' if session['name'] else 'Goal':<10} {label(session)}"]
    if session["needs"].lower() != "none":
        lines.append(f"  {'Needs you':<10} {session['needs']}")
    prompts = [row for row in rows if row[1] == "prompt"]
    if len(prompts) > 1:
        lines.append(f"  {'Asked':<10} {clock(row_time(prompts[-1]))} {prompts[-1][4]}")
    running = running_calls(rows, time.time())
    for index, row in enumerate(running):
        heading, caller = "Running" if index == 0 else "", f" ({row[5].split(' @')[0]})" if row[5:] and row[5] else ""
        took = duration(time.time() - row_time(row))
        lines.append(f"  {heading:<10} {row[3].split(' @')[0]} {row[4]}{caller}, {took}")
    lines += done_lines(rows)
    if status == "stale":
        quiet = duration(time.time() - session["updated"])
        lines.append(f"  {'Note':<10} no hook event for {quiet}. The session may be closed.")
    return lines


def agent_outcome(end_row):
    """Return "done", "exited" or "failed" for an end row, or "" for a message that went to a session."""
    detail = end_row[4] if len(end_row) > 4 else ""
    if detail.startswith("run "):
        return "done"
    return {"stopped": "exited", "failed": "failed"}.get(detail, "")


def done_lines(rows):
    """Return the lines of the calls that ended since the last prompt. If none, return the last end."""
    last_prompt = max((i for i, row in enumerate(rows) if row[1] == "prompt"), default=-1)
    ends = [row for row in rows if row[1] == "end" and agent_outcome(row)]
    finished = [row for row in rows[last_prompt + 1:] if row in ends][-MAX_DONE:]
    if not finished and ends:
        finished = ends[-1:]
        heading_text = "Last"
    else:
        heading_text = "Done"
    lines = []
    for index, row in enumerate(finished):
        outcome = agent_outcome(row)
        outcome = f"done in {row[4][4:]}" if outcome == "done" else outcome
        result = row[5] if len(row) > 5 else ""
        heading = heading_text if index == 0 else ""
        # A failed call has "-" as its agent: take the agent type from the start row of the call.
        agent = row[3].split(" @")[0] if row[3] != "-" else call_agent(rows, row[2])
        lines.append(f"  {heading:<10} {clock(row_time(row))} {agent} {outcome}: {result}")
    return lines


def label(session):
    """Return the session name, or the Goal if the session has no name yet."""
    return session["name"] or session["goal"]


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


def shown_text(status):
    """Return the status word for the view, with its mark if it has one, padded to the column width."""
    return f"{STATUS_MARKS.get(status, '')}{status.upper()}".ljust(16)


def paint(text, status):
    if not sys.stdout.isatty():
        return text
    return f"\033[{STATUS_COLORS.get(status, '0')}m{text}\033[0m"


def main(args):
    if args[:1] == ["hook"]:
        run_hook(sys.stdin)
    elif args[:1] == ["selftest"]:
        import sessions_selftest
        sys.exit(sessions_selftest.main())
    elif args[:1] == ["path"]:
        branch = args[2] if args[1:2] == ["--branch"] else ""
        try:
            branch = branch or git_branch(Path.cwd())
        except GitFailed as error:
            sys.exit(f"git failed: {error}")
        # Claude Code gives its commands the session id, so that a second session on the branch finds its own file.
        session_id = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        path = session_path(Path.cwd(), branch, session_id)
        # The hooks may have made the file of this session in another folder: use it, so that one session has one file.
        linked = linked_file(session_id, Path.cwd(), path)
        if linked and not path.exists():
            path = linked
        path.parent.mkdir(parents=True, exist_ok=True)
        if session_id and path.exists():
            write_header(path, {"Session": session_id})  # Links the file to the hook events of this session.
        print(path)
    elif args[:1] == ["digest"]:
        import agent_tracking  # Not at the top: it imports this module.
        print(agent_tracking.digest_report(sys.stdout.isatty()))
    elif args[:1] == ["check"]:
        check()
    elif args[:1] == ["tui"]:
        try:
            import sessions_tui
        except ImportError as error:  # Python on Windows has no curses module.
            sys.exit(f"{error}. On Windows, run: pip install windows-curses")
        sessions_tui.main()
    elif "--watch" in args:
        after = args[args.index("--watch") + 1:][:1]
        watch("--all" in args, int(after[0]) if after and after[0].isdigit() else 2)
    else:
        print(render("--all" in args), end="")


if __name__ == "__main__":
    main(sys.argv[1:])
