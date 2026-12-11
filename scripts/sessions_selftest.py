#!/usr/bin/env python3
"""Run all hook events of sessions.py against a temporary HOME and sessions folder.

Usage: sessions.py selftest
The cases share one session, in order, like the events of a real session. Each case sends its
event to `sessions.py hook` and checks the exit code, stdout, the Status, the Needs you line,
and the new log rows. Then the lock cases check parallel hooks, a held lock, a lock that cannot
be made, and a write that stops half way. The real HOME and the real sessions folder are never
used. Set TMPDIR to choose where the temporary folder goes.
"""

import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from unittest import mock

import sessions

SESSIONS_SCRIPT = Path(__file__).with_name("sessions.py")
PARALLEL_HOOKS = 20
RACE_ROUNDS = 3
BOOT_WAIT = 0.6  # Seconds for 20 Python processes to start.
SESSION_ID = "selftest-session"
AGENT_CALL = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "toolu_aaaaaa1",
              "tool_input": {"subagent_type": "worker", "description": "do the task"}}
PROMPT = {"hook_event_name": "UserPromptSubmit", "prompt": "Fix the bug"}
ASYNC_LAUNCH = {"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": "toolu_cccccc3",
                "tool_response": {"status": "async_launched", "agentId": "agent1", "agentType": "worker"}}

# Each case: name, an optional event "before" (sets the state, not checked), the event that is
# checked, and the wanted Status, Needs you (a part of it), and new log rows (their kinds).
# A Status or Needs you of None means that the case does not check it.
CASES = [
    {"name": "prompt_makes_working", "event": PROMPT,
     "status": "working", "needs": "none", "log": ["prompt"]},
    {"name": "agent_start_row", "event": AGENT_CALL,
     "status": "working", "needs": "none", "log": ["start"]},
    {"name": "permission_waits",
     "event": {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "npm test"}},
     "status": "waiting for you", "needs": "main asks: allow Bash? npm test", "log": ["ask"]},
    {"name": "tool_after_question_works",
     "event": {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {}},
     "status": "working", "needs": "none", "log": ["answered"]},
    {"name": "agent_end_row",
     "event": {"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": "toolu_aaaaaa1",
               "tool_response": {"status": "completed", "totalDurationMs": 5000, "content": "All done here"}},
     "status": "working", "needs": "none", "log": ["end"]},
    {"name": "agent_failure_row",
     "event": {"hook_event_name": "PostToolUseFailure", "tool_name": "Agent", "tool_use_id": "toolu_bbbbbb2",
               "error": "The call failed"},
     "status": "working", "needs": "none", "log": ["end"]},
    {"name": "notification_waits",
     "event": {"hook_event_name": "Notification", "message": "Claude needs your input"},
     "status": "waiting for you", "needs": "main asks: Claude needs your input", "log": ["ask"]},
    {"name": "stop_plain_done", "before": PROMPT,
     "event": {"hook_event_name": "Stop", "last_assistant_message": "All finished."},
     "status": "done", "needs": "none", "log": []},
    {"name": "stop_question_waits", "before": PROMPT,
     "event": {"hook_event_name": "Stop", "last_assistant_message": "Which one do you want?"},
     "status": "waiting for you", "needs": "Question: Which one do you want?", "log": []},
    {"name": "stop_missing_message_waits", "before": PROMPT,
     "event": {"hook_event_name": "Stop"},
     "status": "waiting for you", "needs": None, "log": []},
    {"name": "subagent_stop_ends_launch", "before": ASYNC_LAUNCH,
     "event": {"hook_event_name": "SubagentStop", "agent_id": "agent1", "agent_type": "worker",
               "last_assistant_message": "The result is fine"},
     "status": None, "needs": None, "log": ["end"]},
    {"name": "session_end_exited",
     "event": {"hook_event_name": "SessionEnd"},
     "status": "exited", "needs": "none", "log": []},
]


def hook_text(env, event):
    """Return the stdin text of a hook call: the raw text if event is a string, else the event as JSON."""
    if isinstance(event, str):
        return event
    return json.dumps({"session_id": SESSION_ID, "cwd": env["CLAUDE_PROJECT_DIR"], **event})


def send(env, event):
    """Run one hook event and return the finished process."""
    return subprocess.run([sys.executable, str(SESSIONS_SCRIPT), "hook"], input=hook_text(env, event),
                          env=env, capture_output=True, text=True, timeout=30)


def launch(env):
    """Start a hook process that waits for its event on stdin."""
    return subprocess.Popen([sys.executable, str(SESSIONS_SCRIPT), "hook"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)


def feed(process, env, event):
    process.stdin.write(hook_text(env, event))
    process.stdin.close()


def expect(name, actual, wanted, failures):
    if actual == wanted:
        print(f"ok {name}")
    else:
        print(f"FAIL {name}: wanted {wanted}, got {actual}")
        failures.append(name)


def header_value(session_file, key):
    """Return the value of a "Key: value" line of the session file, or "" if it is missing."""
    if not session_file.exists():
        return ""
    for line in session_file.read_text().splitlines():
        if line.lower().startswith(key.lower() + ":"):
            return line.partition(":")[2].strip()
    return ""


def log_kinds(log_file):
    if not log_file.exists():
        return []
    return [line.split(" | ")[1] for line in log_file.read_text().splitlines() if line.strip()]


def make_env(root):
    """Return the environment of the hook, with HOME, the sessions folder, and the project in root."""
    project = root / "project"
    project.mkdir(parents=True)
    env = {**os.environ, "HOME": str(root), "SESSIONS_DIR": str(root / "sessions"),
           "CLAUDE_PROJECT_DIR": str(project)}
    env.pop("VAULT_DIR", None)
    return env


def run_case(case, env, session_file, failures):
    log_file = session_file.with_suffix(".log")
    if "before" in case:
        send(env, case["before"])
    rows_before = len(log_kinds(log_file))
    result = send(env, case["event"])
    needs = header_value(session_file, "Needs you")
    wanted = {"exit": 0, "stdout": "", "status": case["status"], "needs": case["needs"],
              "log": case["log"]}
    actual = {"exit": result.returncode, "stdout": result.stdout,
              "status": header_value(session_file, "Status") if case["status"] else None,
              "needs": case["needs"] if case["needs"] and case["needs"] in needs else (needs if case["needs"] else None),
              "log": log_kinds(log_file)[rows_before:]}
    expect(case["name"], actual, wanted, failures)


def check_bad_json(env, failures):
    result = send(env, "not json")
    hook_log = Path(env["HOME"]) / ".claude" / "sessions-hook.log"
    logged = hook_log.exists() and " | error | " in hook_log.read_text()
    expect("bad_json_exit_zero", (result.returncode, result.stdout, logged), (0, "", True), failures)


def hook_log_rows(env, kind):
    """Return the rows of this kind in the hook log of the temporary HOME."""
    hook_log = Path(env["HOME"]) / ".claude" / "sessions-hook.log"
    lines = hook_log.read_text().splitlines() if hook_log.exists() else []
    return [line for line in lines if f" | {kind} | " in line]


def run_parallel(env, events):
    """Run all events as hooks at the same time and return their exit codes."""
    processes = [launch(env) for _ in events]
    time.sleep(BOOT_WAIT)  # Let each Python start, so that all hooks read their event together.
    for process, event in zip(processes, events):
        feed(process, env, event)
    return {process.wait() for process in processes}


def race_round(root, locked):
    """Start many agent calls at once, then end the session with many hooks at once. Each SessionEnd
    reads the log, then adds an end row for each open call: without the lock, two hooks see the same
    open calls and add the row twice. Return what the files show."""
    env = make_env(root)
    if not locked:  # A folder in place of the lock file: the hook cannot open it and runs unlocked.
        (Path(env["HOME"]) / ".claude" / "sessions-hook.lock").mkdir(parents=True)
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    send(env, PROMPT)
    calls = [{**AGENT_CALL, "tool_use_id": f"toolu_p{number:05d}"} for number in range(PARALLEL_HOOKS)]
    exits = run_parallel(env, calls)
    exits |= run_parallel(env, [{"hook_event_name": "SessionEnd"}] * PARALLEL_HOOKS)
    header = session_file.read_text().splitlines()
    rows = session_file.with_suffix(".log").read_text().splitlines()
    return {"exits": exits, "start_rows": sum(" | start | " in row for row in rows),
            "end_rows": sum(" | end | " in row for row in rows),
            "status_lines": sum(line.startswith("Status:") for line in header), "title": header[0][:2],
            "status": header_value(session_file, "Status"), "errors": len(hook_log_rows(env, "error")),
            "lock_rows": len(hook_log_rows(env, "lock"))}


def check_parallel_hooks(root, failures):
    """With the lock, each round must have all rows and a valid header. Without it, the rounds should
    lose or double a row at least once; this is only shown, because a fast machine can win each race."""
    wanted = {"exits": {0}, "start_rows": PARALLEL_HOOKS, "end_rows": PARALLEL_HOOKS, "status_lines": 1,
              "title": "# ", "status": "exited", "errors": 0, "lock_rows": 0}
    locked = [race_round(root / f"locked{number}", True) for number in range(RACE_ROUNDS)]
    expect("parallel_hooks_keep_rows", [r for r in locked if r != wanted], [], failures)
    unlocked = [race_round(root / f"unlocked{number}", False) for number in range(RACE_ROUNDS)]
    broken = sum({**r, "lock_rows": 0} != wanted for r in unlocked)
    print(f"  {PARALLEL_HOOKS} hooks, {RACE_ROUNDS} rounds: with the lock {RACE_ROUNDS - len([r for r in locked if r != wanted])} ok; "
          f"without the lock {broken} rounds lost or doubled a row")


def check_stop_probe(root, failures):
    """Each Stop writes one probe row with the state of the message, and never the message text."""
    env = make_env(root / "probe")
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "Secret words here"})
    send(env, {"hook_event_name": "Stop"})
    log_text = (Path(env["HOME"]) / ".claude" / "sessions-hook.log").read_text()
    rows = hook_log_rows(env, "probe")
    wanted = (2, True, True, False)
    actual = (len(rows), "last_assistant_message=present len=17" in "".join(rows[:1]),
              "last_assistant_message=missing" in "".join(rows[1:2]), "Secret" in log_text)
    expect("stop_probe_logged", actual, wanted, failures)
    rotated = root / "probe" / "rotated" / "sessions-hook.log"
    rotated.parent.mkdir()
    rotated.with_suffix(".log.1").write_text("2026-12-10 10:00:00 | probe | Stop | last_assistant_message=empty keys=[]\n")
    with mock.patch.object(sessions, "HOOK_LOG", rotated):
        found = sessions.last_probe_row()
    expect("probe_found_in_rotated_log", "last_assistant_message=empty" in found, True, failures)


def check_git_fault_once(root, failures):
    """With no git in a work tree, the hook does not know the branch: it skips each event, so that it does not
    write the file of another branch, and the log holds the fault once. A folder outside git needs no git."""
    env = {**make_env(root / "nogit"), "PATH": "/nonexistent"}
    project, sessions_folder = Path(env["CLAUDE_PROJECT_DIR"]), Path(env["SESSIONS_DIR"])
    (project / ".git").mkdir()
    for _ in range(3):
        send(env, PROMPT)
    skipped = (len(hook_log_rows(env, "git")), list(sessions_folder.glob("*.md")) if sessions_folder.exists() else [])
    (project / ".git").rmdir()
    send(env, PROMPT)
    actual = skipped + ((sessions_folder / "project--session.md").exists(),)
    expect("git_fault_logged_once_and_event_skipped", actual, (1, [], True), failures)


def age_files(paths, seconds):
    """Set the mtime of the files to this many seconds ago."""
    then = time.time() - seconds
    for path in paths:
        os.utime(path, (then, then))


def check_stale(root, failures):
    env = make_env(root / "stale")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    log_file = session_file.with_suffix(".log")
    both, old = (session_file, log_file), sessions.STALE_AFTER + 60
    send(env, PROMPT)
    age_files(both, old)
    status_line = header_value(session_file, "Status")
    seen = [sessions.read_session(session_file)["status"], status_line]
    expect("stale_after_idle", seen, ["stale", "working"], failures)  # The file keeps "working".
    age_files([session_file], old)
    log_file.unlink()  # An old session without a log: the session file gives the time.
    expect("stale_without_log", sessions.read_session(session_file)["status"], "stale", failures)
    send(env, {**AGENT_CALL})
    age_files(both, old)
    expect("running_call_not_stale", sessions.read_session(session_file)["status"], "working", failures)
    send(env, {"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": AGENT_CALL["tool_use_id"],
               "tool_response": {"status": "completed", "content": "All done here"}})
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "Done."})
    age_files(both, old)
    expect("done_not_stale", sessions.read_session(session_file)["status"], "done", failures)
    session_file.write_text(session_file.read_text().replace("Status: done", "Status: working") + "\n## State\n")
    age_files(both, old)
    expect("auditor_not_stale", sessions.read_session(session_file)["status"], "working", failures)


def git_in(folder, *arguments):
    subprocess.run(["git", "-C", str(folder), *arguments], check=True, capture_output=True)


def check_branch_change(root, failures):
    """After a branch change in the middle of a turn, the next tool event moves the file to the new
    branch. With the file of the new branch present, a tool event does not look for old files."""
    env = make_env(root / "branch")
    project, sessions_folder = Path(env["CLAUDE_PROJECT_DIR"]), Path(env["SESSIONS_DIR"])
    try:
        git_in(project, "init", "-q")
        git_in(project, "checkout", "-q", "-b", "a")
    except (OSError, subprocess.CalledProcessError):
        print("skip branch_change_moves_file: git is not available")
        return
    send(env, PROMPT)
    git_in(project, "checkout", "-q", "-b", "b")
    send(env, AGENT_CALL)
    old, new = sessions_folder / "project--a.md", sessions_folder / "project--b.md"
    rows = new.with_suffix(".log").read_text() if new.with_suffix(".log").exists() else ""
    actual = (old.exists(), old.with_suffix(".log").exists(), new.exists(), " | prompt | " in rows, " | start | " in rows)
    expect("branch_change_moves_file", actual, (False, False, True, True, True), failures)
    stray = sessions_folder / "project--c.md"  # A file of an earlier branch, with the session id.
    stray.write_text(f"# project / c\nStatus: working\nSession: {SESSION_ID}\nNeeds you: none\n")
    send(env, {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {}})
    kept = stray.exists()
    send(env, PROMPT)
    expect("tool_event_skips_placeholder_search", (kept, stray.exists()), (True, False), failures)


def check_waiting_for_agents(root, failures):
    """A Stop while agent calls run on keeps the session working. The Stop after their result settles it."""
    env = make_env(root / "agents")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    shown = []
    send(env, PROMPT)
    send(env, AGENT_CALL)
    send(env, {"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": AGENT_CALL["tool_use_id"],
               "tool_response": {"status": "async_launched", "agentId": "agent1", "agentType": "worker"}})
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "Waiting for the agent."})
    shown.append(header_value(session_file, "Status"))
    send(env, {"hook_event_name": "SubagentStop", "agent_id": "agent1", "agent_type": "worker",
               "last_assistant_message": "Result"})
    shown.append(header_value(session_file, "Status"))  # The main agent reads the result: still working.
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "All finished."})
    shown.append(header_value(session_file, "Status"))
    expect("stop_with_open_call_keeps_working", shown, ["working", "working", "done"], failures)
    send(env, PROMPT)
    send(env, {**AGENT_CALL, "tool_use_id": "toolu_dddddd4"})
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "Which one do you want?"})
    expect("stop_question_with_open_call_waits", header_value(session_file, "Status"), "waiting for you", failures)


def check_done_with_open_call(root, failures):
    """A file that an older hook marked done, with a running call, shows as working. A closed
    status that the user or the auditor wrote stays."""
    env = make_env(root / "olddone")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    send(env, PROMPT)
    send(env, AGENT_CALL)
    text = session_file.read_text()
    shown = {}
    for status in ("done", "exited"):
        session_file.write_text(text.replace("Status: working", f"Status: {status}"))
        shown[status] = sessions.read_session(session_file)["status"]
    session_file.write_text(text.replace("Status: working", "Status: done") + "\n## State\n")
    shown["auditor done"] = sessions.read_session(session_file)["status"]
    wanted = {"done": "working", "exited": "exited", "auditor done": "done"}
    expect("old_done_with_open_call_shows_working", shown, wanted, failures)


def check_status_tables(root, failures):
    """The status tables of both views list the same statuses, and DONE does not look like EXIT."""
    try:
        import sessions_tui
    except ImportError:  # Python on Windows has no curses module.
        print("skip status_tables_in_sync: no curses module")
        return
    order = sessions.STATUS_ORDER
    in_sync = (list(sessions_tui.STATUS_LOOK) == order, list(sessions.STATUS_COLORS) == order,
               sessions_tui.FILTERS[1:] == order)
    expect("status_tables_in_sync", in_sync, (True, True, True), failures)
    badges = {status: sessions_tui.badge(status) for status in order}
    widths = {len(text) for text, _ in badges.values()}
    plain = {status: sessions.shown_text(status) for status in ("done", "exited")}
    actual = (badges["done"] != badges["exited"], plain["done"] != plain["exited"], len(widths))
    expect("done_and_exit_look_different", actual, (True, True, 1), failures)


def check_sort_orders(root, failures):
    """Each order of the list, and the TUI key: the order and the selection stay after a re-sort."""
    try:
        import sessions_tui
    except ImportError:  # Python on Windows has no curses module.
        print("skip sort_orders: no curses module")
        return
    folder = root / "sort"
    folder.mkdir()
    now = time.time()
    # name, status, seconds since the last event: the three orders differ.
    for name, status, age in (("a--x", "done", 10), ("b--y", "waiting for you", 300), ("c--z", "working", 100)):
        file = folder / f"{name}.md"
        file.write_text(f"# {name.replace('--', ' / ')}\nStatus: {status}\nGoal: g\nNeeds you: none\n")
        age_files([file], age)
    with mock.patch.object(sessions, "display_folders", return_value=[folder]):
        orders = {order: [s["path"].stem[0] for s in sessions.load_sessions(True, order)[2]]
                  for order in sessions.SORT_ORDERS}
        wanted = {"status": ["b", "c", "a"], "updated": ["a", "c", "b"], "name": ["a", "b", "c"], "age": ["b", "c", "a"]}
        expect("sort_orders", orders, wanted, failures)
        app = sessions_tui.App()
        app.show_done = True
        app.reload()
        app.selected = [s["path"].stem[0] for s in app.sessions].index("c")
        app.handle("s")
        app.reload()
        picked = (app.sort_order, app.sessions[app.selected]["path"].stem[0])
        app.handle("f")  # A filter change keeps the order.
        app.view = "detail"
        app.handle("s")
        expect("tui_sort_key", (picked, app.sort_order), (("updated", "c"), "updated"), failures)
        app.view, app.status_filter, app.show_done = "list", None, False
        bar = "".join(text for text, _ in sessions_tui.key_bar(app, sessions_tui.LIST_KEYS, 40)[0][0])
        expect("key_bar_fits_40_columns", (len(bar) <= 40, "s" in bar.split()), (True, True), failures)


def check_heartbeat(root, failures):
    """A hook event with no log row moves the mtime of the log, and not the mtime of the session file."""
    env = make_env(root / "heartbeat")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    log_file = session_file.with_suffix(".log")
    send(env, PROMPT)
    age_files((session_file, log_file), sessions.STALE_AFTER + 60)
    session_mtime = session_file.stat().st_mtime
    send(env, {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {}})
    actual = (time.time() - log_file.stat().st_mtime < 60, session_file.stat().st_mtime == session_mtime,
              sessions.read_session(session_file)["status"])
    expect("heartbeat_touches_log", actual, (True, True, "working"), failures)


def check_lock_busy(root, failures):
    """Hold the lock here. The hook must wait about LOCK_WAIT, then go on, and log one lock row."""
    import fcntl
    env = make_env(root / "busy")
    lock_path = Path(env["HOME"]) / ".claude" / "sessions-hook.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR)
    fcntl.flock(descriptor, fcntl.LOCK_EX)
    try:
        began = time.monotonic()
        result = send(env, PROMPT)
        elapsed = time.monotonic() - began
    finally:
        os.close(descriptor)
    on_time = sessions.LOCK_WAIT - 0.2 <= elapsed < sessions.LOCK_WAIT + 2
    actual = (result.returncode, result.stdout, on_time, len(hook_log_rows(env, "lock")),
              (Path(env["SESSIONS_DIR"]) / "project--session.md").exists())
    expect("lock_busy_does_not_hang", actual, (0, "", True, 1, True), failures)


def run_unlocked(lock_path, hook_log):
    """Return what the body of hook_lock did, and the lock rows, with the hook log in a temp file."""
    ran = []
    with mock.patch.object(sessions, "HOOK_LOG", hook_log):
        with sessions.hook_lock(lock_path):
            ran.append("body")
    return ran, hook_log.read_text().count(" | lock | ")


def check_lock_fallbacks(root, failures):
    folder = root / "fallback"
    folder.mkdir()
    with mock.patch.dict(sys.modules, {"fcntl": None}):  # An import of fcntl fails, like on Windows.
        actual = run_unlocked(folder / "a.lock", folder / "no-fcntl.log")
    expect("lock_missing_fcntl_runs_unlocked", actual, (["body"], 1), failures)
    try:
        import fcntl
    except ImportError:
        return
    no_locks = OSError(errno.ENOLCK, "No locks available")
    with mock.patch.object(fcntl, "flock", side_effect=no_locks):
        actual = run_unlocked(folder / "b.lock", folder / "flock-error.log")
    expect("lock_flock_error_runs_unlocked", actual, (["body"], 1), failures)


def check_atomic_write(root, failures):
    folder = root / "atomic"
    folder.mkdir()
    target = folder / "project--x.md"
    target.write_text("old\n")
    with mock.patch.object(sessions.os, "replace", side_effect=OSError("crash before replace")):
        try:
            sessions.write_atomic(target, "new\n")
            raised = False
        except OSError:
            raised = True
    left = sorted(path.name for path in folder.iterdir())
    expect("atomic_crash_keeps_old_file", (raised, target.read_text(), left), (True, "old\n", [target.name]), failures)
    link, real = folder / "project--link.md", folder / "real-file.md"
    real.write_text("one\n")
    real.chmod(0o640)
    link.symlink_to(real)
    sessions.write_atomic(link, "two\n")
    kept = (link.is_symlink(), real.read_text(), oct(real.stat().st_mode & 0o777))
    expect("atomic_keeps_symlink_and_mode", kept, (True, "two\n", "0o640"), failures)
    old_temp, own_temp, other_temp = (folder / name for name in (".project--x.md.1.tmp", ".project--y.md.2.tmp", ".other.tmp"))
    for temp in (old_temp, own_temp, other_temp):
        temp.write_text("cut")
    age_files([old_temp, other_temp], 2 * sessions.TEMP_FILE_MAX_AGE)
    sessions.write_atomic(target, "new\n")
    left = sorted(path.name for path in folder.glob(".*.tmp"))
    expect("old_temp_files_removed", left, sorted([own_temp.name, other_temp.name]), failures)
    own_temp.unlink()
    (folder / f".{target.name}.999.tmp").write_text("cut")  # What a killed hook leaves.
    found = [path.name for pattern in ("*.md", "*.log", "project--*.md") for path in folder.glob(pattern)]
    expect("tmp_file_not_matched_by_globs", sorted(set(found)), sorted(path.name for path in folder.glob("*.md")), failures)


def pending_whos(log_file):
    return [who for _, who, _ in sessions.pending_questions(sessions.read_log(log_file))]


def check_ask_rows(root, failures):
    """Two agents ask: both are pending. A tool event of one closes only its ask. Stop closes all, and
    a prompt answers the asks with no answered row. No answered row is written without an open ask."""
    env = make_env(root / "ask")
    log_file = (Path(env["SESSIONS_DIR"]) / "project--session.md").with_suffix(".log")
    permission = {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "npm test"}}
    tool_done = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {}}
    send(env, PROMPT)
    send(env, {**permission, "agent_type": "worker", "agent_id": "a1"})
    send(env, {**permission, "agent_type": "tester", "agent_id": "a2"})
    seen = [pending_whos(log_file)]
    send(env, {**tool_done, "agent_type": "worker", "agent_id": "a1"})
    send(env, {**tool_done, "agent_type": "worker", "agent_id": "a1"})  # No open ask of worker: no row.
    seen.append(pending_whos(log_file))
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "Done."})
    seen.append(pending_whos(log_file))
    send(env, PROMPT)
    send(env, {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion", "tool_use_id": "toolu_q12345",
               "tool_input": {"questions": [{"question": "Which | one?"}]}})
    seen.append(sessions.pending_questions(sessions.read_log(log_file))[0][1:])
    send(env, PROMPT)
    seen.append(pending_whos(log_file))
    rows = [line.split(" | ")[1:] for line in log_file.read_text().splitlines()]
    asks = [row for row in rows if row[0] == "ask"]
    wanted = [["worker @a1", "tester @a2"], ["tester @a2"], [], ("main", "Which / one?"), []]
    expect("ask_rows_pending", seen, wanted, failures)
    expect("ask_row_fields", (asks[0], asks[-1][:2], [r for r in rows if r[0] == "answered"]),
           (["ask", "-", "worker @a1", "allow Bash? npm test", ""], ["ask", "#q12345"],
            [["answered", "-", "worker @a1", "-", ""], ["answered", "-", "*", "-", ""]]), failures)


def check_same_type_asks(root, failures):
    """Two agents of one type run at the same time. A tool event of the one that did not ask leaves the question
    open. When the user answers one of two questions, Needs you shows the other, and the session still waits."""
    env = make_env(root / "sametype")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    permission = {"hook_event_name": "PermissionRequest", "tool_name": "WebFetch", "tool_input": {"description": "x"}}
    tool_done = {"hook_event_name": "PostToolUse", "tool_name": "Read", "tool_response": {}}
    seen = []
    send(env, PROMPT)
    send(env, {**permission, "agent_type": "brainstormer", "agent_id": "web1"})
    send(env, {**tool_done, "agent_type": "brainstormer", "agent_id": "deep2"})
    seen.append((header_value(session_file, "Status"), pending_whos(session_file.with_suffix(".log"))))
    send(env, {**permission, "agent_type": "brainstormer", "agent_id": "deep2"})
    send(env, {**tool_done, "agent_type": "brainstormer", "agent_id": "web1"})
    seen.append((header_value(session_file, "Status"), header_value(session_file, "Needs you")))
    send(env, {**tool_done, "agent_type": "brainstormer", "agent_id": "deep2"})
    seen.append((header_value(session_file, "Status"), header_value(session_file, "Needs you")))
    wanted = [("waiting for you", ["brainstormer @web1"]),
              ("waiting for you", "Notice: brainstormer @deep2 asks: allow WebFetch? x"), ("working", "none")]
    expect("same_type_asks_by_agent_id", seen, wanted, failures)


def check_idle_notice(root, failures):
    """The idle notice asks nothing: the session keeps working, and the Stop after the agents settles it."""
    env = make_env(root / "idle")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    send(env, PROMPT)
    send(env, {"hook_event_name": "Notification", "message": "Claude is waiting for your input",
               "notification_type": "idle_prompt"})
    seen = [(header_value(session_file, "Status"), header_value(session_file, "Needs you"))]
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "All finished."})
    seen.append(header_value(session_file, "Status"))
    expect("idle_notice_keeps_working", seen, [("working", "none"), "done"], failures)


def write_session_file(path, session_id, status, extra=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# project / session\nStatus: {status}\nGoal: fix login\nNeeds you: none\n"
                    f"Session: {session_id}\nName: Login fix\n{extra}")


def check_new_session_in_old_file(root, failures):
    """A new session in a hook file of an earlier session gets the prompt as Goal and loses the old Name."""
    env = make_env(root / "newsession")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    write_session_file(session_file, "old-session", "done")
    send(env, {**PROMPT, "prompt": "Add CSV export"})
    actual = [header_value(session_file, key) for key in ("Status", "Goal", "Name", "Session")]
    expect("new_session_resets_goal_and_name", actual, ["working", "Add CSV export", "", SESSION_ID], failures)


def check_done_auditor_prompt(root, failures):
    """A prompt after auditor work that is done sets working and closes the State section, so that the file is
    a hook file again. Open auditor work keeps its State section and its Goal."""
    env = make_env(root / "auditordone")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    write_session_file(session_file, "old-session", "done", "\n## Done\n- Task 1\n\n## State\n- Route: worker\n")
    send(env, PROMPT)
    text = session_file.read_text()
    closed = (header_value(session_file, "Status"), "## State" in text, sessions.CLOSED_STATE in text, "- Task 1" in text)
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "All finished."})
    closed += (header_value(session_file, "Status"),)
    write_session_file(session_file, "old-session", "blocked", "\n## State\n- Route: worker\n")
    send(env, PROMPT)
    kept = (header_value(session_file, "Status"), header_value(session_file, "Goal"), "## State" in session_file.read_text())
    expect("done_auditor_prompt_closes_state", (closed, kept),
           (("working", False, True, True, "done"), ("working", "fix login", True)), failures)


def check_second_session(root, failures):
    """A second session on a branch whose file a running session owns gets its own file. When the first session
    ends, its Session line is empty, and a third session takes the shared file."""
    env = make_env(root / "second")
    sessions_folder = Path(env["SESSIONS_DIR"])
    shared = sessions_folder / "project--session.md"
    second = {**PROMPT, "session_id": "second-session"}
    send(env, PROMPT)
    send(env, second)
    send(env, {"hook_event_name": "Stop", "session_id": "second-session", "last_assistant_message": "Which one?"})
    own = sessions_folder / "project--session--second-s.md"
    seen = [(header_value(shared, "Session"), header_value(shared, "Status")),
            (header_value(own, "Session"), header_value(own, "Status"))]
    send(env, {"hook_event_name": "SessionEnd"})
    send(env, {**PROMPT, "session_id": "third-session"})
    seen.append((header_value(shared, "Session"), header_value(own, "Session")))
    wanted = [(SESSION_ID, "working"), ("second-session", "waiting for you"), ("third-session", "second-session")]
    expect("second_session_gets_own_file", seen, wanted, failures)


def check_detached_head(root, failures):
    """A detached HEAD writes the detached file, and never the newest file, which belongs to another branch."""
    env = make_env(root / "detached")
    project, sessions_folder = Path(env["CLAUDE_PROJECT_DIR"]), Path(env["SESSIONS_DIR"])
    try:
        git_in(project, "init", "-q")
        git_in(project, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
               "commit", "-q", "--allow-empty", "-m", "start")
        git_in(project, "checkout", "-q", "--detach")
    except (OSError, subprocess.CalledProcessError):
        print("skip detached_head_own_file: git is not available")
        return
    other = sessions_folder / "project--other.md"
    write_session_file(other, "other-session", "done")
    before = other.read_text()
    send(env, PROMPT)
    actual = (other.read_text() == before, (sessions_folder / "project--detached.md").exists())
    expect("detached_head_own_file", actual, (True, True), failures)


def check_notification_asks(root, failures):
    """The Notification of a permission prompt is no second ask, and an idle notice is no ask. A failed
    tool closes the ask of its agent, and SessionEnd closes all."""
    env = make_env(root / "notify")
    log_file = (Path(env["SESSIONS_DIR"]) / "project--session.md").with_suffix(".log")
    send(env, PROMPT)
    send(env, {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "ls"}})
    send(env, {"hook_event_name": "Notification", "message": "Claude needs your permission to use Bash",
               "notification_type": "permission_prompt"})
    seen = [pending_whos(log_file)]
    send(env, {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "error": "denied"})
    send(env, {"hook_event_name": "Notification", "message": "Claude is waiting for your input"})
    send(env, {"hook_event_name": "Notification", "message": "Idle", "notification_type": "idle_prompt"})
    seen.append(pending_whos(log_file))
    send(env, {"hook_event_name": "Notification", "message": "Pick a color"})
    send(env, {"hook_event_name": "SessionEnd"})
    seen.append(pending_whos(log_file))
    kinds = [kind for kind in log_kinds(log_file) if kind in ("ask", "answered")]
    expect("notification_asks", (seen, kinds), ([["main"], [], []], ["ask", "answered", "ask", "answered"]), failures)
    answered = [line.split(" | ")[3] for line in log_file.read_text().splitlines() if " | answered | " in line]
    expect("failure_and_session_end_answer", answered, ["main", "*"], failures)


def check_old_log_without_ask(root, failures):
    """A log from before ask rows still loads, has no pending question, and a hook adds to it."""
    env = make_env(root / "oldlog")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(f"# project / session\nStatus: waiting for you\nSession: {SESSION_ID}\n"
                            "Needs you: Notice: main asks: allow Bash? ls\n")
    session_file.with_suffix(".log").write_text(
        "2026-12-01 10:00:00 | prompt | - | you | Fix it | \n"
        "2026-12-01 10:01:00 | start | #aaaaaa | worker (sonnet:medium) | do it | \n"
        "2026-12-01 10:02:00 | end | #aaaaaa | - | failed\n")
    session = sessions.read_session(session_file)
    send(env, {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {}})
    actual = (len(session["rows"]), sessions.pending_questions(session["rows"]), session["needs"],
              log_kinds(session_file.with_suffix(".log"))[3:])
    expect("old_log_without_ask", actual, (3, [], "Notice: main asks: allow Bash? ls", []), failures)


def check_stop_with_background_work(root, failures):
    """A Stop while a background task or a cron runs keeps the session working, as a list or a dict."""
    env = make_env(root / "background")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    shown = []
    send(env, PROMPT)
    for payload in ({"background_tasks": [{"id": "b1"}]}, {"background_tasks": {"b1": "running"}},
                    {"session_crons": [{"id": "c1"}]}, {"background_tasks": [], "session_crons": []}):
        send(env, PROMPT)
        send(env, {"hook_event_name": "Stop", "last_assistant_message": "Waiting for CI.", **payload})
        shown.append(header_value(session_file, "Status"))
    expect("stop_with_background_work_keeps_working", shown, ["working", "working", "working", "done"], failures)


def check_one_file_for_one_session(root, failures):
    """The hook writes the file with its session id, also in a folder with another name, and never sets done
    in a file with a State section. `path` gives that file too."""
    env = make_env(root / "linked")
    sessions_folder = Path(env["SESSIONS_DIR"])
    auditor_file = sessions_folder / "Other--branch.md"
    write_session_file(auditor_file, SESSION_ID, "waiting for you", "\n## State\n- Route: worker\n")
    send(env, PROMPT)
    seen = [header_value(auditor_file, "Status")]
    send(env, {"hook_event_name": "Stop", "last_assistant_message": "All finished."})
    seen += [header_value(auditor_file, "Status"), sorted(file.name for file in sessions_folder.glob("*.md"))]
    result = subprocess.run([sys.executable, str(SESSIONS_SCRIPT), "path", "--branch", "branch"],
                            env={**env, "CLAUDE_CODE_SESSION_ID": SESSION_ID}, cwd=env["CLAUDE_PROJECT_DIR"],
                            capture_output=True, text=True, timeout=30)
    seen.append(result.stdout.strip())
    expect("one_file_for_one_session", seen,
           ["working", "waiting for you", ["Other--branch.md"], str(auditor_file)], failures)


def check_cases(root, failures):
    env = make_env(root / "cases")
    session_file = Path(env["SESSIONS_DIR"]) / "project--session.md"
    for case in CASES:
        run_case(case, env, session_file, failures)
    check_bad_json(env, failures)


def guarded(check, root, failures):
    """Run one check. An exception in it is one failed case, and the other checks still run."""
    try:
        check(root, failures)
    except Exception:
        traceback.print_exc()
        print(f"FAIL {check.__name__}: raised an exception")
        failures.append(check.__name__)


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="sessions-selftest-"))
    failures, finished = [], False
    checks = [check_cases, check_parallel_hooks, check_stop_probe, check_git_fault_once, check_stale,
              check_waiting_for_agents, check_done_with_open_call, check_status_tables,
              check_sort_orders, check_heartbeat, check_ask_rows, check_old_log_without_ask, check_branch_change,
              check_notification_asks, check_same_type_asks, check_idle_notice, check_new_session_in_old_file,
              check_done_auditor_prompt, check_second_session, check_detached_head, check_lock_busy,
              check_lock_fallbacks, check_atomic_write, check_stop_with_background_work,
              check_one_file_for_one_session]
    try:
        for check in checks:
            guarded(check, root, failures)
        finished = True
    finally:
        if failures or not finished:
            print(f"{len(failures)} failed. Files kept in {root}")
        else:
            shutil.rmtree(root)
    if failures:
        return 1
    print("all ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
