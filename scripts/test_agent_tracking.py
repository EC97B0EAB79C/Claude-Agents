import json
import tempfile
import time
import unittest
from pathlib import Path

import agent_tracking
import sessions


def stamp(seconds_ago):
    return time.strftime(sessions.TIME_FORMAT, time.localtime(time.time() - seconds_ago))


def start_row(seconds_ago, call_id, agent="tester", task="run tests"):
    return [stamp(seconds_ago), "start", call_id, agent, task, ""]


def session_with(*rows, name="s"):
    return {"title": name, "rows": list(rows)}


class AgentCallsTest(unittest.TestCase):
    def test_agent_calls_resume_takes_agent_id_from_row(self):
        rows = [[stamp(60), "resume", "#abc123", "writer @a1b2", "continue", ""]]
        self.assertEqual(agent_tracking.agent_calls(rows)[0]["agent_id"], "a1b2")
        self.assertEqual(agent_tracking.agent_calls(rows)[0]["agent"], "writer")


class RunningAgentsTest(unittest.TestCase):
    def test_running_agents_longest_first_across_sessions(self):
        first = session_with(start_row(60, "#000001", "short"), name="first")
        second = session_with(start_row(600, "#000002", "long"), name="second")
        found = agent_tracking.running_agents([first, second])
        self.assertEqual([item["call"]["agent"] for item in found], ["long", "short"])
        self.assertEqual(found[0]["session"]["title"], "second")

    def test_running_agents_skips_old_open_calls(self):
        old = start_row(sessions.OPEN_LIMIT + 60, "#000003")
        ended = [stamp(30), "end", "#000004", "-", "done", ""]
        session = session_with(old, start_row(100, "#000004"), ended)
        self.assertEqual(agent_tracking.running_agents([session]), [])


class TranscriptFinderTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "-home-x" / "sess1" / "subagents"
        self.folder.mkdir(parents=True)
        self.finder = agent_tracking.TranscriptFinder(self.root)

    def make_agent(self, agent_id, tool_use_id=None):
        path = self.folder / f"agent-{agent_id}.jsonl"
        path.write_text("{}\n")
        if tool_use_id:
            (self.folder / f"agent-{agent_id}.meta.json").write_text(json.dumps({"toolUseId": tool_use_id}))
        return path

    def test_transcript_by_agent_id(self):
        path = self.make_agent("a1b2")
        call = {"id": "#zzzzzz", "agent_id": "a1b2"}
        self.assertEqual(self.finder.transcript("sess1", call), path)

    def test_transcript_by_call_id_meta(self):
        path = self.make_agent("c3d4", "toolu_01ABCdef123456")
        call = {"id": "#123456", "agent_id": ""}
        self.assertEqual(self.finder.transcript("sess1", call), path)
        self.assertIsNone(self.finder.transcript("sess1", {"id": "#999999", "agent_id": ""}))

    def test_transcript_missing_session_returns_none(self):
        call = {"id": "#123456", "agent_id": "a1b2"}
        self.assertIsNone(self.finder.transcript("nosuch", call))
        self.assertIsNone(self.finder.transcript("", call))


class ReadSessionTest(unittest.TestCase):
    def test_read_session_old_file_without_session_key(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "old.md"
            path.write_text("# old\nStatus: done\nGoal: x\nNeeds you: none\n")
            session = sessions.read_session(path)
            self.assertEqual(session["session_id"], "")
            self.assertEqual(session["header_time"], path.stat().st_mtime)


if __name__ == "__main__":
    unittest.main()
