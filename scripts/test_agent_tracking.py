import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import agent_tracking
import seen_state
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


def tool_record(kind, tool_id, name="Edit", tool_input=None, seconds_ago=5):
    moment = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - seconds_ago)) + "Z"
    if kind == "assistant":
        item = {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}
    else:
        item = {"type": "tool_result", "tool_use_id": tool_id}
    return json.dumps({"type": kind, "timestamp": moment, "message": {"content": [item]}})


class CurrentToolTest(unittest.TestCase):
    def transcript(self, *lines):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "agent-a1.jsonl"
        path.write_text("\n".join(lines) + "\n")
        return path

    def test_current_tool_unmatched_last(self):
        path = self.transcript(tool_record("assistant", "t1", "Read", {"file_path": "a.kt"}),
                               tool_record("user", "t1"),
                               tool_record("assistant", "t2", "Edit", {"file_path": "src/B.kt"}, seconds_ago=4))
        name, argument, age = agent_tracking.current_tool(path, time.time())
        self.assertEqual((name, argument), ("Edit", "src/B.kt"))
        self.assertAlmostEqual(age, 4, delta=2)

    def test_current_tool_all_matched_none(self):
        path = self.transcript(tool_record("assistant", "t1"), tool_record("user", "t1"))
        self.assertIsNone(agent_tracking.current_tool(path, time.time()))

    def test_current_tool_partial_first_line(self):
        first = tool_record("assistant", "t1", "Bash", {"command": "x" * 500})
        path = self.transcript(first, tool_record("assistant", "t2", "Grep", {"pattern": "todo"}))
        self.assertEqual(agent_tracking.current_tool(path, time.time(), tail_bytes=300)[:2], ("Grep", "todo"))

    def test_current_tool_bad_json_none(self):
        path = self.transcript("{not json", "[1, 2]", '{"type": "assistant", "message": 5}')
        self.assertIsNone(agent_tracking.current_tool(path, time.time()))

    def test_current_tool_missing_file_none(self):
        self.assertIsNone(agent_tracking.current_tool(Path("/no/such/agent.jsonl"), time.time()))
        self.assertIsNone(agent_tracking.current_tool(None, time.time()))

    def test_copies_in_other_record_types_are_skipped(self):
        path = self.transcript(tool_record("api-request-blob", "t1"), tool_record("assistant", "t1", "Edit"))
        self.assertEqual(agent_tracking.current_tool(path, time.time())[0], "Edit")

    def test_argument_is_cut_and_hides_secrets(self):
        command = "curl -H token=abc123 sk-abcdefghijklmnop https://example.org " + "word " * 40
        argument = agent_tracking.tool_argument({"command": command})
        self.assertLessEqual(len(argument), agent_tracking.TOOL_ARGUMENT_WIDTH)
        self.assertNotIn("abc123", argument)
        self.assertNotIn("sk-abc", argument)
        self.assertTrue(argument.startswith("curl -H … … https://example.org"))

    def test_cache_reads_a_file_again_only_when_it_changes(self):
        path = self.transcript(tool_record("assistant", "t1", "Edit", {"file_path": "a.kt"}))
        cache = agent_tracking.ToolCache()
        self.assertEqual(cache.current_tool(path, time.time())[:2], ("Edit", "a.kt"))
        with mock.patch.object(agent_tracking, "unmatched_tool", side_effect=AssertionError):
            self.assertEqual(cache.current_tool(path, time.time())[:2], ("Edit", "a.kt"))
        path.write_text(path.read_text() + tool_record("user", "t1") + "\n")
        self.assertIsNone(cache.current_tool(path, time.time()))


if __name__ == "__main__":
    unittest.main()


class SeenStateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "seen.json"
        self.session = self.folder / "a.md"
        self.session.write_text("x")

    def test_seen_missing_file_starts_now(self):
        state = seen_state.SeenState(self.path, 500)
        self.assertEqual(state.seen_time(self.session), 500)

    def test_seen_corrupt_file(self):
        for text in ["{bad", '{"all": "x", "sessions": []}', "[]", ""]:
            self.path.write_text(text)
            self.assertEqual(seen_state.SeenState(self.path, 7).seen_time(self.session), 7)

    def test_mark_session_then_seen_time(self):
        state = seen_state.SeenState(self.path, 100)
        state.mark_session(self.session, 200)
        state.save()
        again = seen_state.SeenState(self.path, 900)
        self.assertEqual(again.seen_time(self.session), 200)
        self.assertEqual(again.seen_time(self.folder / "other.md"), 100)

    def test_mark_all_clears_sessions(self):
        state = seen_state.SeenState(self.path, 100)
        state.mark_session(self.session, 200)
        state.mark_all(300)
        self.assertEqual(state.seen_time(self.session), 300)
        self.assertEqual(state.sessions, {})

    def test_save_drops_missing_paths(self):
        state = seen_state.SeenState(self.path, 100)
        state.mark_session(self.folder / "gone.md", 200)
        state.save()
        self.assertEqual(json.loads(self.path.read_text())["sessions"], {})

    def test_save_failure_keeps_memory(self):
        state = seen_state.SeenState(self.folder / "no-folder" / "seen.json", 100)
        state.mark_session(self.session, 200)
        state.save()
        self.assertEqual(state.seen_time(self.session), 200)


class QuietTest(unittest.TestCase):
    def test_quiet_seconds_missing_file_none(self):
        self.assertIsNone(agent_tracking.quiet_seconds(None, time.time()))
        self.assertIsNone(agent_tracking.quiet_seconds(Path("/nonexistent/agent-x.jsonl"), time.time()))

    def test_quiet_seconds_since_last_write(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "agent-a.jsonl"
            path.write_text("{}\n")
            now = path.stat().st_mtime + 420
            self.assertEqual(agent_tracking.quiet_seconds(path, now), 420)

    def test_stuck_after_5_minutes(self):
        self.assertFalse(agent_tracking.is_stuck(None))
        self.assertFalse(agent_tracking.is_stuck(agent_tracking.QUIET_AFTER - 1))
        self.assertTrue(agent_tracking.is_stuck(agent_tracking.QUIET_AFTER))


def digest_session(title, status="working", calls=(), needs="none", waited=0, updated=None):
    """Return a session with one running call for each (agent, seconds ago, call id)."""
    rows = [[stamp(seconds), "start", call_id, f"{agent} (sonnet:medium)", "task", ""] for agent, seconds, call_id in calls]
    return {"title": title, "status": status, "rows": rows, "path": Path(f"/x/{title}.md"), "needs": needs,
            "header_time": time.time() - waited, "updated": updated or time.time()}


def digest_text_of(sessions_list, quiet=None, color=False):
    lines = agent_tracking.digest_lines(sessions_list, lambda session, call: (quiet or {}).get(call["id"]), time.time())
    return agent_tracking.digest_text(lines, color)


class DigestTest(unittest.TestCase):
    def test_digest_summary_line(self):
        every = [digest_session("api-docs", "waiting for you", needs="Approve the plan?", waited=840),
                 digest_session("tests", calls=[("tester", 1260, "#t1")]),
                 digest_session("billing-fix", calls=[("worker", 300, "#b1"), ("worker", 200, "#b2"),
                                                      ("worker", 100, "#b3")])]
        text = digest_text_of(every, quiet={"#t1": 420})
        self.assertEqual(text.splitlines()[0], "1 needs you, 4 run, 1 stuck")
        self.assertIn("WAIT api-docs 14m\n  Approve the plan?", text)
        self.assertIn("WORK tests ▶! quiet 7m\n  tester sonnet, run 21m", text)
        self.assertIn("WORK billing-fix 3 agents", text)

    def test_digest_max_lines(self):
        every = [digest_session(f"s{number}", "waiting for you", needs="Which one? " * 20) for number in range(9)]
        lines = agent_tracking.digest_lines(every, lambda session, call: None, time.time())
        self.assertEqual(len(lines), agent_tracking.DIGEST_MAX_LINES)
        self.assertTrue(lines[-1][0][0].endswith("more lines"))

    def test_digest_fits_width(self):
        every = [digest_session("a-very-long-session-title-for-a-phone", "waiting for you", waited=60,
                                needs="Approve the plan? Option A: 3 chapters, B: one long page"),
                 digest_session("notes", "done", updated=time.time())]
        for line in digest_text_of(every).splitlines():
            self.assertLessEqual(len(line), 40)

    def test_digest_no_sessions(self):
        self.assertEqual(digest_text_of([]), "No sessions")

    def test_digest_newest_done_only(self):
        old, new = digest_session("old", "done", updated=100), digest_session("new", "done", updated=200)
        text = digest_text_of([old, new])
        self.assertIn("DONE new", text)
        self.assertNotIn("old", text)

    def test_digest_print_has_no_escape_codes(self):
        every = [digest_session("api-docs", "waiting for you", needs="Approve?", waited=60)]
        self.assertNotIn("\033", digest_text_of(every))
        self.assertIn("\033[", digest_text_of(every, color=True))
