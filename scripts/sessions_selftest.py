#!/usr/bin/env python3
"""Run all hook events of sessions.py against a temporary HOME and sessions folder.

Usage: sessions.py selftest
The cases share one session, in order, like the events of a real session. Each case sends its
event to `sessions.py hook` and checks the exit code, stdout, the Status, the Needs you line,
and the new log rows. The real HOME and the real sessions folder are never used.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SESSIONS_SCRIPT = Path(__file__).with_name("sessions.py")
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
     "status": "waiting for you", "needs": "main asks: allow Bash? npm test", "log": []},
    {"name": "tool_after_question_works",
     "event": {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {}},
     "status": "working", "needs": "none", "log": []},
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
     "status": "waiting for you", "needs": "main asks: Claude needs your input", "log": []},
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


def send(env, event):
    """Run one hook event, or the raw text if event is a string, and return the finished process."""
    if isinstance(event, str):
        text = event
    else:
        text = json.dumps({"session_id": SESSION_ID, "cwd": env["CLAUDE_PROJECT_DIR"], **event})
    return subprocess.run([sys.executable, str(SESSIONS_SCRIPT), "hook"], input=text, env=env,
                          capture_output=True, text=True, timeout=30)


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
    project.mkdir()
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


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="sessions-selftest-"))
    env, failures = make_env(root), []
    session_file = root / "sessions" / "project--session.md"
    for case in CASES:
        run_case(case, env, session_file, failures)
    check_bad_json(env, failures)
    if failures:
        print(f"{len(failures)} failed. Files kept in {root}")
        return 1
    shutil.rmtree(root)
    print("all ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
