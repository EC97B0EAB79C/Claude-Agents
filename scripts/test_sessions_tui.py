import time
import unittest
from pathlib import Path

import sessions
import sessions_tui


def stamp(seconds_ago):
    return time.strftime(sessions.TIME_FORMAT, time.localtime(time.time() - seconds_ago))


def make_session(title, status="working", calls=()):
    """Return a session with one running call for each (agent, settings, task, seconds ago)."""
    rows = [[stamp(seconds), "start", f"#{title}{number}", f"{agent} ({settings})", task, ""]
            for number, (agent, settings, task, seconds) in enumerate(calls)]
    return {"title": title, "name": title, "goal": "", "status": status, "rows": rows, "path": Path(f"/x/{title}.md"),
            "text": "", "needs": "none", "updated": time.time()}


def make_app(*every):
    def load(include_done, order):
        shown = [s for s in every if include_done or s["status"] not in sessions.CLOSED_STATUSES]
        return [], list(every), shown
    app = sessions_tui.App(load)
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


if __name__ == "__main__":
    unittest.main()
