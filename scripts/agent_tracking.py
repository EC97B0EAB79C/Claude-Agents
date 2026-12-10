#!/usr/bin/env python3
"""Data about agent calls, for the session viewer. No curses here.

Agent calls come from the log rows of one session (see sessions.py). TranscriptFinder
finds the transcript file of a call under ~/.claude/projects.
"""

import json
import time
from pathlib import Path

import sessions

MODEL_NAMES = ("haiku", "sonnet", "opus", "fable")
QUIET_AFTER = 5 * 60  # A running agent whose transcript did not change for this long counts as stuck.


def field(row, index):
    return row[index] if len(row) > index else ""


def agent_calls(rows):
    """Join each start and resume row with its end row. Return one call for each, oldest first."""
    ends = {row[2]: row for row in rows if row[1] == "end"}
    agent_ids = {row[2]: row[3].split(" @")[1] for row in rows if row[1] in ("launch", "end") and " @" in row[3]}
    ran_on = {row[2]: field(row, 6) for row in rows if row[1] in ("launch", "end") and field(row, 6)}
    calls, models = [], {}
    for row in (row for row in rows if row[1] in ("start", "resume")):
        name, _, settings = row[3].partition(" (")
        end, settings = ends.get(row[2]), settings.rstrip(")")
        # A resume row names its agent as "name @agent_id": use it when no launch or end row has the id.
        agent_id = agent_ids.get(row[2]) or (name.partition(" @")[2] if row[1] == "resume" else "")
        outcome = sessions.agent_outcome(end) if end else ""
        # A resume runs on the model of the earlier call of its agent. Old logs have no model that ran.
        model = short_model(ran_on.get(row[2]) or models.get(agent_id) or settings.split(":")[0] or "unknown")
        models.update({agent_id: model} if agent_id else {})
        calls.append(dict(caller_of(row), kind="call", id=row[2], agent=name.split(" @")[0], agent_id=agent_id,
                          model=model, effort=settings.partition(":")[2], resumed=row[1] == "resume",
                          task=row[4], start=sessions.row_time(row), end=end and sessions.row_time(end),
                          outcome=outcome, failed=outcome in ("failed", "exited"), result=field(end or [], 5)))
    return calls


def short_model(model):
    """Return haiku, sonnet, opus, or fable for a model id that has one of these names, else the model."""
    return next((name for name in MODEL_NAMES if name in model), model)


def skill_loads(rows):
    """Return one node for each skill load, and one node for the preloaded skills of each call."""
    nodes, preloaded = [], {}
    for row in (row for row in rows if row[1] == "skill"):
        if row[4] == "preloaded" and row[2] in preloaded:
            preloaded[row[2]]["skill"] += ", " + row[3]
            continue
        node = dict(caller_of(row), kind="skill", skill=row[3], detail=row[4], start=sessions.row_time(row),
                    call=row[2] if row[4] == "preloaded" else "")
        nodes.append(node)
        preloaded.update({row[2]: node} if node["call"] else {})
    return nodes


def caller_of(row):
    """Return the caller agent type and agent id of a row, from "from worker @a1b2"."""
    caller = field(row, 5)
    agent, _, agent_id = caller[5:].partition(" @") if caller.startswith("from ") else ("", "", "")
    return {"caller": agent, "caller_id": agent_id}


def is_running(call):
    return call["end"] is None and time.time() - call["start"] < sessions.OPEN_LIMIT


def run_time(call):
    return (call["end"] or time.time()) - call["start"]


def running_agents(sessions_list):
    """Return {"session", "call"} for each running call of each session, longest run first."""
    found = [{"session": session, "call": call}
             for session in sessions_list for call in agent_calls(session["rows"]) if is_running(call)]
    return sorted(found, key=lambda item: run_time(item["call"]), reverse=True)


def quiet_seconds(path, now):
    """Return the seconds since the transcript file changed, or None if there is no file to look at."""
    if path is None:
        return None
    try:
        return max(now - path.stat().st_mtime, 0)
    except OSError:
        return None


def is_stuck(quiet):
    return quiet is not None and quiet >= QUIET_AFTER


def quiet_times(finder, sessions_list, now):
    """Return {session path: {call id: quiet seconds}} for the running calls that have a transcript.
    It stats one file for each running call."""
    found = {}
    for item in running_agents(sessions_list):
        quiet = quiet_seconds(finder.transcript(item["session"].get("session_id", ""), item["call"]), now)
        if quiet is not None:
            found.setdefault(item["session"]["path"], {})[item["call"]["id"]] = quiet
    return found


class TranscriptFinder:
    """Find the transcript of an agent call: projects_root/<folder>/<session id>/subagents/agent-<id>.jsonl.
    It keeps the subagents folder of each session, and rereads the meta files of a folder only when
    the folder changes."""

    def __init__(self, projects_root: Path):
        self.projects_root = projects_root
        self.folders = {}  # session id -> subagents folder
        self.metas = {}  # folder -> (folder mtime, {tool use id: transcript path})

    def transcript(self, session_id, call):
        """Return the transcript path of the call, or None. It never raises."""
        try:
            folder = self.folder_of(session_id)
            if folder is None:
                return None
            if call["agent_id"]:
                path = folder / f"agent-{call['agent_id']}.jsonl"
                if path.is_file():
                    return path
            return self.by_tool_use_id(folder, call["id"])
        except (OSError, ValueError):
            return None

    def folder_of(self, session_id):
        if not session_id:
            return None
        folder = self.folders.get(session_id)
        if folder is None or not folder.is_dir():
            folder = next(iter(self.projects_root.glob(f"*/{session_id}/subagents")), None)
            self.folders[session_id] = folder
        return folder

    def by_tool_use_id(self, folder, call_id):
        """Return the transcript whose meta file holds the tool use id that ends with the id of the call."""
        suffix = call_id.removeprefix("#")
        if not suffix:
            return None
        return next((path for tool_use_id, path in self.meta_files(folder).items() if tool_use_id.endswith(suffix)), None)

    def meta_files(self, folder):
        changed = folder.stat().st_mtime
        if folder not in self.metas or self.metas[folder][0] != changed:
            self.metas[folder] = (changed, read_metas(folder))
        return self.metas[folder][1]


def read_metas(folder):
    """Return {tool use id: transcript path} from the meta files of a subagents folder."""
    found = {}
    for meta in folder.glob("agent-*.meta.json"):
        try:
            tool_use_id = json.loads(meta.read_text()).get("toolUseId")
        except (OSError, ValueError, AttributeError):
            continue  # A file in the middle of a write, or not a meta file.
        transcript = meta.with_name(meta.name.removesuffix(".meta.json") + ".jsonl")
        if isinstance(tool_use_id, str) and transcript.is_file():
            found[tool_use_id] = transcript
    return found
