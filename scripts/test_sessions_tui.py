import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import agent_tracking
import sessions
import sessions_tui
from seen_state import SeenState

TEMP_DIR = tempfile.TemporaryDirectory()  # The tests must not write the real ~/.claude/sessions-seen.json.


def tearDownModule():
    TEMP_DIR.cleanup()


def stamp(seconds_ago):
    return time.strftime(sessions.TIME_FORMAT, time.localtime(time.time() - seconds_ago))


def make_session(title, status="working", calls=(), needs="none", waiting_since=0):
    """Return a session with one running call for each (agent, settings, task, seconds ago)."""
    rows = [[stamp(seconds), "start", f"#{title}{number}", f"{agent} ({settings})", task, ""]
            for number, (agent, settings, task, seconds) in enumerate(calls)]
    return {"title": title, "name": title, "goal": "", "status": status, "rows": rows, "path": Path(f"/x/{title}.md"),
            "text": "", "needs": needs, "updated": time.time(),
            "header_time": time.time() - waiting_since}


class StubFinder:
    """Give each call the transcript path in files (call id -> path); other calls have none."""

    def __init__(self, files=None):
        self.files = files or {}

    def transcript(self, session_id, call):
        return self.files.get(call["id"])


def quiet_file(seconds_ago):
    """Return a transcript file in the temp folder that changed seconds_ago ago."""
    path = Path(TEMP_DIR.name) / f"agent-{time.time_ns()}.jsonl"
    path.write_text("{}\n")
    moved = time.time() - seconds_ago
    os.utime(path, (moved, moved))
    return path


def make_app(*every, seen_ago=0, files=None):
    """Return an app whose last look was seen_ago seconds ago, with a seen file in a temp folder.
    files gives the transcript of calls by call id."""
    seen_path = Path(TEMP_DIR.name) / f"seen-{time.time_ns()}.json"

    def load(include_done, order):
        shown = [s for s in every if include_done or s["status"] not in sessions.CLOSED_STATUSES]
        return [], list(every), shown
    app = sessions_tui.App(load, SeenState(seen_path, time.time() - seen_ago), StubFinder(files))
    app.reload()
    return app


def screen_text(app, width, height=30):
    lines, _ = sessions_tui.compose(sessions_tui.build_screen(app, width, height), height, 0)
    return ["".join(text for text, _ in segments).rstrip() for segments, _ in lines]


SESSIONS = (
    make_session("tests", calls=[("tester", "sonnet:medium", "run integration tests", 1260),
                                 ("worker", "haiku:low", "update fixtures", 180)]),
    make_session("billing-fix", calls=[("worker", "sonnet:medium", "fix rounding", 360),
                                       ("reviewer", "opus:high", "review diff", 120)]),
    make_session("api-docs"),
)


class AgentsViewTest(unittest.TestCase):
    def test_agents_view_wide_columns(self):
        app = make_app(*SESSIONS)
        app.handle("g")
        text = "\n".join(screen_text(app, 120))
        self.assertIn("Running agents  4 agents in 2 sessions, longest run first", text)
        self.assertRegex(text, r"▶ tester\s+sonnet:med\s+tests\s+run integration tests\s+21m")
        self.assertRegex(text, r"AGENT\s+MODEL\s+SESSION\s+TASK\s+RUN")
        self.assertLess(text.index("tester"), text.index("fix rounding"))
        self.assertIn("Sessions without a running agent: api-docs.", text)

    def test_agents_view_40_columns_drops_task(self):
        app = make_app(*SESSIONS)
        app.handle("g")
        lines = screen_text(app, 40)
        text = "\n".join(lines)
        self.assertNotIn("TASK", text)
        self.assertNotIn("run integration tests", text)
        self.assertRegex(text, r"▶ tester\s+tests\s+sonnet\s+21m")
        self.assertTrue(all(len(line) < 40 for line in lines if "▶" in line))

    def test_agents_view_no_running_agents(self):
        app = make_app(make_session("notes"))
        app.handle("g")
        text = "\n".join(screen_text(app, 120))
        self.assertIn("No agent runs now.", text)
        self.assertIn("Sessions without a running agent: notes.", text)
        app.handle("\n")  # Enter with no agent does nothing.
        self.assertEqual(app.view, "agents")

    def test_jump_to_hidden_session_shows_it(self):
        done = make_session("old", status="done")
        app = make_app(*SESSIONS, done)
        app.status_filter = "working"
        app.reload()
        app.jump_to(done["path"])
        self.assertEqual(app.view, "list")
        self.assertIsNone(app.status_filter)
        self.assertTrue(app.show_done)
        self.assertEqual(app.sessions[app.selected]["title"], "old")

    def test_enter_goes_to_the_session_of_the_selected_agent(self):
        app = make_app(*SESSIONS)
        app.handle("g")
        app.handle(sessions_tui.curses.KEY_DOWN)
        app.handle("\n")
        self.assertEqual(app.view, "list")
        self.assertEqual(app.sessions[app.selected]["title"], "billing-fix")

    def test_search_filters_agents_and_g_returns(self):
        app = make_app(*SESSIONS)
        app.handle("g")
        for key in ("/", "r", "e", "v", "\n"):
            app.handle(key)
        self.assertEqual([item["call"]["agent"] for item in app.agent_items()], ["reviewer"])
        app.handle("g")
        self.assertEqual((app.view, app.query), ("list", ""))


LONG_NEEDS = ("Approve the plan? Option A: split the docs in 3 chapters (intro, reference, guide). "
              "Option B: one long page with a table of contents. Which one do you want?")


class InboxViewTest(unittest.TestCase):
    def waiting(self):
        return (make_session("newer", status="waiting for you", needs="Pick a name", waiting_since=120),
                make_session("api-docs", status="waiting for you", needs=LONG_NEEDS, waiting_since=840))

    def test_inbox_oldest_wait_first(self):
        app = make_app(*self.waiting(), *SESSIONS)
        titles = [s["title"] for s in sessions_tui.waiting_sessions(app.every)]
        self.assertEqual(titles, ["api-docs", "newer"])
        app.handle("n")
        text = "\n".join(screen_text(app, 120))
        self.assertLess(text.index("api-docs"), text.index("newer"))
        self.assertIn("waiting 14m since", text)
        self.assertIn("2 of 5 sessions needs you, longest wait first", text)
        self.assertIn("Working sessions: tests, billing-fix, api-docs.", text)
        app.handle(sessions_tui.curses.KEY_DOWN)
        app.handle("\n")
        self.assertEqual((app.view, app.sessions[app.selected]["title"]), ("list", "newer"))

    def test_inbox_wraps_needs_text_40_columns(self):
        app = make_app(self.waiting()[1], *SESSIONS)
        app.handle("n")
        lines = screen_text(app, 40)
        self.assertTrue(all(len(line) < 40 for line in lines[3:]))  # The meters above are cut by paint.
        needs = " ".join(line.strip() for line in lines if line.startswith("   ") and "wait" not in line)
        self.assertIn(LONG_NEEDS, needs)
        self.assertIn("14m wait", "\n".join(lines))

    def test_inbox_lists_ended_calls(self):
        session = make_session("api-docs", status="waiting for you", needs="Ok?", calls=[("writer", "sonnet:low", "draft", 300)])
        session["rows"].append([stamp(60), "end", "#api-docs0", "writer (sonnet:low)", "draft", "ok"])
        app = make_app(session)
        app.handle("n")
        text = "\n".join(screen_text(app, 120))
        self.assertRegex(text, r"Agents ✓ writer draft 4m")

    def test_inbox_empty(self):
        app = make_app(*SESSIONS)
        app.handle("n")
        text = "\n".join(screen_text(app, 120))
        self.assertIn("No session waits for you.", text)
        app.handle("\n")  # Enter with no session does nothing.
        self.assertEqual(app.view, "inbox")
        app.handle("n")
        self.assertEqual(app.view, "list")

    def asking_session(self):
        """Return a waiting session whose log has a prompt, two open asks, and one closed ask."""
        session = make_session("api-docs", status="waiting for you", needs="Notice: worker asks: Use v2?",
                               waiting_since=300)
        session["rows"] += [[stamp(400), "prompt", "-", "you", "Write the docs", ""],
                            [stamp(350), "ask", "-", "tester", "allow Bash? rm -rf build", ""],
                            [stamp(340), "answered", "-", "tester", "-", ""],
                            [stamp(320), "ask", "#abc123", "main", "Which chapter first?", ""],
                            [stamp(300), "ask", "-", "worker", "Use v2?", ""]]
        return session

    def test_inbox_shows_all_pending_questions(self):
        session = self.asking_session()
        self.assertEqual(sessions_tui.session_questions(session),
                         ["main asks: Which chapter first?", "worker asks: Use v2?"])
        app = make_app(session)
        app.handle("n")
        text = "\n".join(screen_text(app, 120))
        self.assertEqual(text.count("Needs you"), 1)
        self.assertIn("main asks: Which chapter first?", text)
        self.assertNotIn("rm -rf", text)
        self.assertNotIn("Notice:", text)

    def test_inbox_shows_stop_question_beside_asks(self):
        session = self.asking_session()
        session["needs"] = "Question: Ready to merge?"
        self.assertEqual(sessions_tui.session_questions(session)[-1], "Question: Ready to merge?")

    def test_header_copy_of_ask_cut_on_space_shows_once(self):
        cut_text = "x" * 98 + " "  # clean() cut the question after a space; read_header strips it.
        session = make_session("cut", status="waiting for you", needs=f"Notice: main asks: {cut_text}".strip())
        session["rows"] += [[stamp(60), "ask", "-", "main", cut_text, ""]]
        self.assertEqual(len(sessions_tui.session_questions(session)), 1)

    def test_inbox_old_log_uses_header(self):
        session = make_session("old", status="waiting for you", needs="Notice: main asks: allow Bash? ls")
        session["rows"] += [[stamp(60), "prompt", "-", "you", "List files", ""],
                            [stamp(50), "end", "#old123", "-", "failed"]]  # An old row with 5 fields.
        self.assertEqual(sessions_tui.session_questions(session), ["Notice: main asks: allow Bash? ls"])
        app = make_app(session)
        app.handle("n")
        self.assertIn("Notice: main asks: allow Bash? ls", "\n".join(screen_text(app, 120)))

    def test_ask_rows_in_timeline_and_log(self):
        rows = self.asking_session()["rows"]
        timeline = "\n".join("".join(text for text, _ in line[0]) for line in sessions_tui.timeline_lines(rows))
        self.assertNotIn("Which chapter", timeline)
        log = ["".join(text for text, _ in line[0]) for line in sessions_tui.log_lines(rows)]
        self.assertRegex(log[0], r"ask\s+worker  Use v2\?")
        self.assertRegex(log[2], r"answered tester")

    def test_help_lists_new_keys_and_any_key_closes(self):
        app = make_app(*SESSIONS)
        app.handle("?")
        text = "\n".join(screen_text(app, 40))
        self.assertRegex(text, r"g\s+Running agents")
        self.assertRegex(text, r"n\s+Waiting inbox")
        app.handle("x")
        self.assertFalse(app.help)


class FinishedAgentTest(unittest.TestCase):
    def session(self):
        rows = [[stamp(300), "start", "#a", "worker (sonnet)", "old task", ""],
                [stamp(250), "end", "#a", "worker @a1", "run 50s", "ok"],
                [stamp(100), "prompt", "-", "-", "next question"]]
        return {"title": "t", "rows": rows, "path": Path(TEMP_DIR.name) / "finished.md"}

    def test_unseen_finished_agent_stays_until_session_is_marked(self):
        session, state = self.session(), SeenState(Path(TEMP_DIR.name) / "finished-seen.json", time.time() - 400)
        self.assertEqual(len(sessions_tui.turn_nodes(session, state.seen_time(session["path"]))), 1)
        state.mark_session(session["path"], time.time())
        self.assertEqual(sessions_tui.turn_nodes(session, state.seen_time(session["path"])), [])


class MarksTest(unittest.TestCase):
    """The SESSIONS rows are 1260, 180, 360, and 120 seconds old, so a last look 300 seconds ago leaves 2 new rows."""

    def star_lines(self, app, width=120):
        return [line for line in screen_text(app, width) if line.startswith("* ")]

    def test_marks_new_rows_only(self):
        app = make_app(*SESSIONS, seen_ago=300)
        lines = screen_text(app, 120)
        marked = [line for line in lines if line.startswith("*")]
        self.assertEqual(len(marked), 4)  # 2 sessions with 1 new agent row each.
        self.assertTrue(any("tests" in line and "WORK" in line for line in marked))
        self.assertTrue(any("update fixtures" in line for line in marked))
        self.assertFalse(any("run integration tests" in line for line in marked))
        api_docs = next(line for line in lines if "api-docs" in line)
        self.assertTrue(api_docs.startswith("  "))
        self.assertEqual(api_docs.index("WAIT" if "WAIT" in api_docs else "WORK"), 3)  # The columns do not shift.

    def test_marks_on_cards_at_40_columns(self):
        app = make_app(*SESSIONS, seen_ago=300)
        lines = screen_text(app, 40)
        self.assertTrue(any(line.startswith("* ") and "WORK" in line for line in lines))
        self.assertTrue(any(line.startswith("* ") and "▶ " in line for line in lines))

    def test_enter_clears_session_marks(self):
        existing = Path(TEMP_DIR.name) / "tests.md"  # save() drops the keys of files that do not exist.
        existing.touch()
        opened = dict(SESSIONS[0], path=existing)
        app = make_app(opened, *SESSIONS[1:], seen_ago=300)
        self.assertEqual(app.sessions[app.selected]["title"], "tests")
        app.handle("\n")
        self.assertEqual(app.view, "detail")
        app.handle("q")
        self.assertFalse(app.session_is_new(opened))
        self.assertTrue(app.session_is_new(SESSIONS[1]))
        saved = SeenState(app.seen.path, 0)  # The file keeps the look.
        self.assertFalse(sessions_tui.new_rows(opened, saved.seen_time(existing)))

    def test_m_marks_all_seen(self):
        app = make_app(*SESSIONS, seen_ago=300)
        app.handle("m")
        self.assertEqual(app.new_count(), 0)
        self.assertEqual(self.star_lines(app), [])
        self.assertNotIn(" new ", "\n".join(screen_text(app, 120)))
        self.assertTrue(app.seen.path.exists())

    def test_m_with_nothing_new_changes_no_mark_but_saves(self):
        app = make_app(*SESSIONS)  # The last look is now: no session has a new row.
        before = screen_text(app, 120)
        app.handle("m")
        self.assertEqual(app.new_count(), 0)
        self.assertEqual(self.star_lines(app), [])
        self.assertEqual([line for line in screen_text(app, 120) if "*" in line],
                         [line for line in before if "*" in line])
        self.assertTrue(app.seen.path.exists())

    def test_new_count_in_header(self):
        app = make_app(*SESSIONS, seen_ago=300)
        self.assertEqual(app.new_count(), 2)
        self.assertIn(" 2 new ", screen_text(app, 120)[0])
        self.assertIn("* new event since your last look", "\n".join(screen_text(app, 120)))
        self.assertTrue(screen_text(app, 40)[0].endswith(" 2 new"))  # The trailing space is stripped.

    def test_missing_seen_file_shows_no_marks(self):
        app = make_app(*SESSIONS)
        self.assertEqual(app.new_count(), 0)
        self.assertEqual(self.star_lines(app), [])

    def test_polling_does_not_write(self):
        app = make_app(*SESSIONS, seen_ago=300)
        app.reload()
        self.assertFalse(app.seen.path.exists())

    def test_help_lists_m(self):
        app = make_app(*SESSIONS)
        app.handle("?")
        self.assertRegex("\n".join(screen_text(app, 40)), r"m\s+Mark all seen")


class ToolLineTest(unittest.TestCase):
    def tool_app(self):
        record = lambda kind, tool_id: json.dumps({"type": kind, "timestamp": "2026-01-01T00:00:00Z", "message": {"content": [
            {"type": "tool_use", "id": tool_id, "name": "Edit", "input": {"file_path": "src/InvoiceCalculator.kt"}}
            if kind == "assistant" else {"type": "tool_result", "tool_use_id": tool_id}]}})
        path = Path(TEMP_DIR.name) / f"agent-{time.time_ns()}.jsonl"
        path.write_text(record("assistant", "t1") + "\n")
        first = make_session("tests", calls=[("tester", "sonnet:medium", "run tests", 600)])
        other = make_session("other", calls=[("worker", "haiku:low", "fix", 600)])
        return make_app(first, other, files={"#tests0": path, "#other0": path})

    def test_tool_line_only_selected_session(self):
        app = self.tool_app()
        for width in (120, 40):
            lines = [line for line in screen_text(app, width) if "⚙ Edit" in line]
            self.assertEqual(len(lines), 1)
            self.assertIn("⚙ Edit: src/Invoice", lines[0])
        app.selected = 1
        text = "\n".join(screen_text(app, 120))
        self.assertEqual(text.count("⚙ Edit"), 1)

    def test_folded_session_shows_no_tool_line_or_note(self):
        app = self.tool_app()
        app.handle("h")
        self.assertNotIn("⚙", "\n".join(screen_text(app, 120)))

    def test_tool_note_and_help(self):
        app = self.tool_app()
        self.assertIn("a guess from the last tool call without result", "\n".join(screen_text(app, 120)))
        self.assertNotIn("⚙", "\n".join(screen_text(make_app(SESSIONS[0]), 120)))
        app.help = True
        self.assertIn("⚙", "\n".join(screen_text(app, 40)))



class LayoutGapTest(unittest.TestCase):
    """Fixes found by running the viewer: touching columns, a cut wait text, lost badges."""

    def test_agents_columns_do_not_touch(self):
        app = make_app(*SESSIONS)
        app.handle("g")
        wide = [line for line in screen_text(app, 120) if line.startswith("▶")][0]
        self.assertEqual([wide[2 + end - 1] for end in (11, 22, 36)], [" ", " ", " "])  # AGENT, MODEL, SESSION
        narrow = [line for line in screen_text(app, 40) if line.startswith("▶")][0]
        self.assertEqual([narrow[2 + end - 1] for end in (10, 23)], [" ", " "])  # AGENT, SESSION

    def test_inbox_title_wait_text_and_branch(self):
        waiting = make_session("shop-app", status="waiting for you", needs="Pick one", waiting_since=7)
        waiting["title"] = "shop-app / no branch"
        app = make_app(waiting)
        app.handle("n")
        wide = [line for line in screen_text(app, 120) if "WAIT" in line][0]
        self.assertIn("shop-app / no branch  waiting 7s since", wide)
        narrow = [line for line in screen_text(app, 40) if "WAIT" in line][0]
        self.assertIn("shop-app / no branch  7s wait", narrow)
        self.assertLessEqual(len(narrow), 40)
        waiting["title"] = "very-long-session-name / some-branch"
        app = make_app(waiting)
        app.handle("n")
        cut_line = [line for line in screen_text(app, 40) if "WAIT" in line][0]
        self.assertIn("very-long-session-name  7s wait", cut_line)
        self.assertLessEqual(len(cut_line), 40)

    def test_header_keeps_badges_at_40_columns(self):
        app = make_app(*SESSIONS, make_session("new-one", calls=[("worker", "sonnet:medium", "task", 700)]), seen_ago=100000)
        first = screen_text(app, 40)[0]
        self.assertIn(" new", first)
        self.assertLessEqual(len(first), 40)


class StuckTest(unittest.TestCase):
    def stuck_app(self):
        session = make_session("tests", calls=[("tester", "sonnet:medium", "run integration tests", 1260),
                                               ("worker", "haiku:low", "update fixtures", 180)])
        files = {"#tests0": quiet_file(420), "#tests1": quiet_file(10)}
        return make_app(session, files=files)

    def test_tree_shows_stuck_mark(self):
        for width in (120, 40):
            text = "\n".join(screen_text(self.stuck_app(), width))
            self.assertIn("▶!tester", text)
            self.assertIn("quiet 7m", text)
            self.assertIn("▶ worker", text)

    def test_header_keeps_stuck_badge_at_40_columns(self):
        first = screen_text(self.stuck_app(), 40)[0]
        self.assertIn("1 stuck", first)
        self.assertLessEqual(len(first), 40)

    def test_now_column_stuck_text(self):
        wide = screen_text(self.stuck_app(), 120)
        self.assertTrue(any("▶! tester quiet 7m" in line and "tests" in line for line in wide))

    def test_header_badge_and_legend_only_when_stuck(self):
        text = "\n".join(screen_text(self.stuck_app(), 120))
        self.assertIn(" 1 stuck ", text)
        self.assertIn("quiet 5 min", text)
        calm = "\n".join(screen_text(make_app(SESSIONS[1]), 120))
        self.assertNotIn("stuck", calm)
        self.assertNotIn("quiet", calm)

    def test_missing_transcript_is_not_stuck(self):
        app = make_app(SESSIONS[0])
        text = "\n".join(screen_text(app, 120))
        self.assertIn("▶ tester", text)
        self.assertNotIn("quiet", text)
        self.assertEqual(app.stuck_count(), 0)

    def test_agents_view_marks_stuck_agent(self):
        app = self.stuck_app()
        app.show("agents")
        text = "\n".join(screen_text(app, 120))
        self.assertIn("▶!", text)
        self.assertIn("quiet 7m", text)

    def test_help_lists_stuck_mark(self):
        app = make_app()
        app.help = True
        self.assertIn("▶!", "\n".join(screen_text(app, 40)))


class DigestViewTest(unittest.TestCase):
    def test_d_opens_digest_and_goes_back(self):
        app = make_app(make_session("api-docs", "waiting for you", needs="Approve?", waiting_since=60))
        app.handle("d")
        text = "\n".join(screen_text(app, 40))
        self.assertIn("Digest", text)
        self.assertIn("1 needs you", text)
        self.assertIn("Also in a shell: sessions.py digest", text)
        app.handle("d")
        self.assertEqual(app.view, "list")

    def test_digest_shows_stuck_and_only_digest_lines(self):
        app = make_app(*SESSIONS, files={"#tests0": quiet_file(420)})
        app.handle("d")
        text = "\n".join(screen_text(app, 80))
        self.assertIn("1 stuck", text)
        self.assertIn("quiet 7m", text)
        self.assertIn("Also in a shell: sessions.py digest", text)
        self.assertNotIn("same text", text)

    def test_digest_enter_goes_to_waiting_session(self):
        app = make_app(SESSIONS[0], make_session("api-docs", "waiting for you", needs="Approve?"))
        app.handle("d")
        app.handle("\n")
        self.assertEqual((app.view, app.sessions[app.selected]["title"]), ("list", "api-docs"))

    def test_help_lists_digest_key(self):
        app = make_app()
        app.help = True
        self.assertIn("Digest", "\n".join(screen_text(app, 60)))


class RefreshTest(unittest.TestCase):
    def test_one_refresh_joins_each_log_and_reads_tools_once(self):
        app = make_app(*SESSIONS, files={"#tests0": quiet_file(10)})
        with mock.patch.object(agent_tracking, "agent_calls", wraps=agent_tracking.agent_calls) as joins, \
                mock.patch.object(app, "read_tools", wraps=app.read_tools) as reads:
            app.reload()
            text = "\n".join(screen_text(app, 120))
        self.assertEqual((joins.call_count, reads.call_count), (len(SESSIONS), 1))
        self.assertIn("run integration tests", text)


class DeleteSessionTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=TEMP_DIR.name))
        self.seen_path = self.folder.parent / f"seen-{time.time_ns()}.json"

    def make_files(self, name, status):
        markdown = self.folder / f"{name}.md"
        markdown.write_text(f"# {name}\n\nStatus: {status}\n")
        markdown.with_suffix(".log").write_text("")
        return markdown

    def make_app(self, folder=None):
        folder = folder or self.folder

        def load(include_done, order):
            every = [sessions.read_session(path) for path in sorted(folder.glob("*.md"))]
            return [folder], every, every
        app = sessions_tui.App(load, SeenState(self.seen_path, time.time()), StubFinder())
        app.reload()
        return app

    def test_y_deletes_files_and_seen_entry(self):
        markdown = self.make_files("alpha", "done")
        app = self.make_app()
        app.mark_seen(markdown)
        app.handle("x")
        self.assertIn("Delete alpha? y/n", "".join(text for text, _ in sessions_tui.key_bar(app, [], 120)[0][0]))
        app.handle("y")
        self.assertFalse(markdown.exists() or markdown.with_suffix(".log").exists())
        self.assertEqual(app.sessions, [])
        self.assertNotIn(os.path.realpath(markdown), json.loads(self.seen_path.read_text())["sessions"])

    def test_other_keys_keep_files(self):
        markdown = self.make_files("alpha", "done")
        app = self.make_app()
        for key in ("n", "x"):
            app.handle("x")
            app.handle(key if key == "n" else "\n")
            self.assertTrue(markdown.exists() and markdown.with_suffix(".log").exists())

    def test_running_session_refused(self):
        markdown = self.make_files("alpha", "working")
        app = self.make_app()
        app.handle("x")
        self.assertIsNone(app.deleting)
        self.assertIn("running", app.notice)
        app.handle("y")
        self.assertTrue(markdown.exists())

    def test_orphan_without_log_deleted_and_cursor_valid(self):
        self.make_files("alpha", "done")
        orphan = self.make_files("beta", "done")
        orphan.with_suffix(".log").unlink()
        app = self.make_app()
        app.selected = 1
        app.handle("x")
        app.handle("y")
        self.assertFalse(orphan.exists())
        self.assertEqual((len(app.sessions), app.selected), (1, 0))

    def test_path_outside_sessions_folder_refused(self):
        other = Path(tempfile.mkdtemp(dir=TEMP_DIR.name))
        outside = other / "alpha.md"
        outside.write_text("# alpha\n\nStatus: done\n")
        app = self.make_app(other)
        app.folders = [self.folder]
        app.handle("x")
        app.handle("y")
        self.assertTrue(outside.exists())
        self.assertIn("outside", app.notice)


def history_session():
    """Return a session with two turns: an older turn with one ended call, and the current turn with a running call."""
    session = make_session("tests", calls=[("tester", "sonnet:medium", "run integration tests", 600)])
    session["rows"][:0] = [[stamp(3000), "prompt", "-", "you", "Add the CSV export", ""],
                           [stamp(2900), "start", "#old1", "researcher (haiku:low)", "find date rules", ""],
                           [stamp(2800), "end", "#old1", "researcher @a1", "run 2m", "Dates use ISO 8601", "haiku"],
                           [stamp(1300), "prompt", "-", "you", "Now run the tests", ""]]
    return session


class FoldTest(unittest.TestCase):
    def test_right_shows_all_turns_newest_first_and_left_folds(self):
        app = make_app(history_session(), SESSIONS[1])
        self.assertNotIn("find date rules", "\n".join(screen_text(app, 120)))
        app.handle(sessions_tui.curses.KEY_RIGHT)
        text = "\n".join(screen_text(app, 120))
        order = [text.index(part) for part in ("Now run the tests", "tester (sonnet:medium) run integration tests",
                                               "Add the CSV export", "find date rules")]
        self.assertEqual(order, sorted(order))
        app.handle(sessions_tui.curses.KEY_LEFT)
        app.handle("h")
        text = "\n".join(screen_text(app, 120))
        self.assertNotIn("tester (sonnet:medium)", text)
        self.assertIn("▸ tests", text)
        self.assertIn("fix rounding", text)  # The other session keeps its tree.
        app.handle("h")  # Folded is the lowest level.
        app.handle("l")
        self.assertIn("tester (sonnet:medium)", "\n".join(screen_text(app, 40)))

    def test_fold_stays_after_reload_and_move(self):
        app = make_app(history_session(), SESSIONS[1])
        app.handle("h")
        app.handle("j")
        app.reload()
        self.assertEqual([app.fold_of(session) for session in app.sessions], ["folded", "turn"])

    def test_running_only_history_shows_only_turns_with_running_calls(self):
        app = make_app(history_session())
        app.handle("l")
        app.handle("t")
        text = "\n".join(screen_text(app, 120))
        self.assertIn("Now run the tests", text)
        self.assertNotIn("Add the CSV export", text)

    def test_mark_only_for_a_session_with_a_tree(self):
        app = make_app(*SESSIONS)
        rows = [line for line in screen_text(app, 120) if "WORK" in line]
        self.assertIn("▾ tests", rows[0])
        self.assertNotRegex(rows[2], "[▸▾]")

    def test_help_lists_fold(self):
        app = make_app(*SESSIONS)
        app.handle("?")
        self.assertIn("Fold or unfold", "\n".join(screen_text(app, 120)))


class ClockTest(unittest.TestCase):
    """The updated time must show in full: the last column of the screen stays empty."""

    def test_list_rows_end_with_the_full_time(self):
        app = make_app(*SESSIONS)
        clock = sessions.clock(SESSIONS[0]["updated"])
        for width in (100, 120, 160):
            lines = screen_text(app, width)
            rows = [line for line in lines if "WORK" in line]
            self.assertTrue(all(line.endswith(clock) and len(line) < width for line in rows), rows)
            head = next(line for line in lines if "SESSION" in line)
            self.assertTrue(head.endswith("UPD") and len(head) < width)

    def test_long_title_keeps_the_time_on_cards_and_detail(self):
        session = make_session("a-very-long-project-name / a-long-branch-name")
        session.update(name="", goal="word " * 30)
        app = make_app(session)
        clock = sessions.clock(session["updated"])
        card = next(line for line in screen_text(app, 40) if "WORK" in line)
        self.assertTrue(card.endswith(clock) and len(card) < 40, card)
        app.handle("\n")
        top = screen_text(app, 80)[0]
        self.assertTrue(top.endswith(f"updated {clock}") and len(top) < 80, top)


class FakeWindow:
    """Give the keys one by one, then raise as curses does when no key comes before the timeout."""

    def __init__(self, keys):
        self.keys, self.timeouts = list(keys), []

    def timeout(self, milliseconds):
        self.timeouts.append(milliseconds)

    def get_wch(self):
        if not self.keys:
            raise sessions_tui.curses.error
        return self.keys.pop(0)


class ResponseTest(unittest.TestCase):
    def test_read_keys_takes_a_burst_for_one_draw(self):
        window = FakeWindow("jjj")
        self.assertEqual(sessions_tui.read_keys(window), ["j", "j", "j"])
        self.assertEqual(window.timeouts, [sessions_tui.REFRESH_MS, 0, 0, 0])
        self.assertEqual(sessions_tui.read_keys(FakeWindow("")), [])

    def test_only_a_change_of_the_list_asks_for_a_reload(self):
        app = make_app(*SESSIONS)
        for key in ("j", "l", "t", "m"):
            app.handle(key)
        self.assertEqual(app.list_settings(), app.loaded_with)
        for key in "/te":
            app.handle(key)
        self.assertNotEqual(app.list_settings(), app.loaded_with)

    def test_draws_parse_each_row_time_once(self):
        app = make_app(*SESSIONS, history_session(), seen_ago=300)
        app.handle("l")
        sessions.parse_time.cache_clear()
        with mock.patch.object(time, "strptime", wraps=time.strptime) as parses:
            for _ in range(3):
                screen_text(app, 120)
        times = {row[0] for session in app.every for row in session["rows"]}
        self.assertLessEqual(parses.call_count, len(times))


if __name__ == "__main__":
    unittest.main()
