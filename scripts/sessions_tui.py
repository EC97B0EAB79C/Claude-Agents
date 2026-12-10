#!/usr/bin/env python3
"""Show the sessions full screen, like htop. Start it with: sessions.py tui

Views: the list of sessions, each with the tree of its agent calls, and a panel for the
selected session; and the detail of one session. In a terminal narrower than NARROW_WIDTH, the
list shows cards. The data comes from sessions.py; this file only draws it.
"""

import curses
import locale
import os
import textwrap
import time
import unicodedata
from collections import Counter

import sessions

REFRESH_MS = 2000
NARROW_WIDTH = 100
PANEL_MIN_HEIGHT = 20  # Under this height, the panel would push the key bar and the search prompt out.
# The order must match sessions.STATUS_ORDER: the meters use it.
STATUS_LOOK = {"waiting for you": ("WAIT", "yellow"), "blocked": ("BLOCK", "red"),
               "working": ("WORK", "green"), "stale": ("STALE", "magenta"),
               "done": ("✓DONE", "cyan"), "exited": ("✕EXIT", "white")}
DIM_STATUSES = ("exited",)  # The badge of a closed session is dim, so that it does not look like a finished task.
MODEL_COLORS = {"haiku": "cyan", "sonnet": "blue", "opus": "magenta", "fable": "green"}
SORT_NOTE_WIDTH = 14  # Room that the key bar keeps for "sort: updated".
MAX_MODELS = 3  # The Models meter adds the agent time of the other models as "other".
EVENT_COLORS = {"prompt": "yellow", "start": "green", "resume": "cyan", "end": "white"}
FILTERS = [None, "waiting for you", "blocked", "working", "stale", "done", "exited"]
COLORS = {"black": curses.COLOR_BLACK, "red": curses.COLOR_RED, "green": curses.COLOR_GREEN,
          "yellow": curses.COLOR_YELLOW, "blue": curses.COLOR_BLUE, "magenta": curses.COLOR_MAGENTA,
          "cyan": curses.COLOR_CYAN, "white": curses.COLOR_WHITE}
SELECTED, COLUMN_HEADER, KEY = "black on_cyan", "black on_green", "black on_cyan"
LIST_KEYS = [("Enter", "Detail"), ("t", "All/running agents"), ("/", "Search"), ("f", "Filter"), ("s", "Sort"),
             ("a", "Done/exited"), ("q", "Quit")]
SHORT_LABELS = {"All/running agents": "Agents", "Done/exited": "Done", "Summary/Log": "Log"}  # For a narrow terminal.
DETAIL_KEYS = [("Tab", "Summary/Log"), ("↑↓", "Scroll"), ("q", "Back")]
STEPS = {curses.KEY_DOWN: 1, "j": 1, curses.KEY_UP: -1, "k": -1, curses.KEY_NPAGE: 10, curses.KEY_PPAGE: -10}

# A line is (segments, row style). A segment is (text, style). A style is words such as
# "bold yellow" or "black on_green". A row style colors the full row, for example the selected row.
BLANK = ([], "")


# Data from the session files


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
        end, agent_id, settings = ends.get(row[2]), agent_ids.get(row[2], ""), settings.rstrip(")")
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
    return next((name for name in MODEL_COLORS if name in model), model)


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


def turn_nodes(rows):
    """Return the calls and skills since the last prompt, and older calls that still run, oldest first."""
    prompts = [sessions.row_time(row) for row in rows if row[1] == "prompt"]
    since = prompts[-1] if prompts else 0
    calls = [call for call in agent_calls(rows) if call["start"] >= since or is_running(call)]
    shown = {call["id"] for call in calls}
    skills = [skill for skill in skill_loads(rows) if skill["start"] >= since or skill["call"] in shown]
    return sorted(calls + skills, key=lambda node: node["start"])


def call_tree(nodes, running_only):
    """Return (prefix, node) pairs in tree order. Each node is under the last call that can have made it.
    With running_only, keep only the running calls, their skills, and the calls above them."""
    nodes, root = [dict(node, children=[]) for node in nodes], {"kind": "root", "children": []}
    for index, node in enumerate(nodes):
        parents = [other for other in nodes[:index] if made_by(other, node)]
        (parents[-1] if parents else root)["children"].append(node)
    if running_only:
        keep_running(root)
    return flatten(root, "", " ")[1:]


def keep_running(node):
    """Remove the calls that are done, unless a running call is under them. Keep the skills of running calls."""
    running = node["kind"] == "call" and is_running(node)
    node["children"] = [child for child in node["children"]
                        if (child["kind"] == "skill" and running) or (child["kind"] == "call" and keep_running(child))]
    return running or bool(node["children"])


def made_by(call, node):
    """Say if the call can have made the node: for preloaded skills, the call with their call id;
    else a call of the caller agent that ran then and has no other agent id."""
    if call["kind"] != "call":
        return False
    if node.get("call"):
        return call["id"] == node["call"]
    same_id = not node["caller_id"] or call["agent_id"] in ("", node["caller_id"])
    running = call["end"] is None or call["end"] >= node["start"]
    return bool(node["caller"]) and call["agent"] == node["caller"] and same_id and running


def flatten(node, prefix, indent):
    pairs = [(prefix, node)]
    for number, child in enumerate(node["children"]):
        last = number == len(node["children"]) - 1
        pairs += flatten(child, indent + ("└─ " if last else "├─ "), indent + ("   " if last else "│  "))
    return pairs


def section(text, heading):
    """Return the items of a "## heading" section of the session file."""
    items, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().lower() == heading.lower()
        elif inside and line.strip():
            items.append(line.strip().removeprefix("- "))
    return items


def needs_you(session):
    """Return the Needs you text, or "" when the session needs nothing."""
    return "" if session["needs"].lower() == "none" else session["needs"]


def running_text(call):
    return f"▶ {call['agent']} {call['task']}  {sessions.duration(run_time(call))}"


def today_start():
    now = time.localtime()
    return time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))


# Text and segments


def char_width(char):
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


def cut(text, size):
    """Return the start of the text that fills at most size columns."""
    used = 0
    for index, char in enumerate(text):
        used += char_width(char)
        if used > size:
            return text[:index]
    return text


def fit(text, size):
    text = cut(text, size)
    return text + " " * (size - sum(map(char_width, text)))


def badge(status):
    text, color = STATUS_LOOK.get(status, ("?", "white"))
    return (f" {text:<5} ", f"black on_{color}" + (" dim" if status in DIM_STATUSES else ""))


def meter(label, parts, size):
    """Return an htop meter: a label, then one run of bars for each (amount, color) part."""
    total = sum(amount for amount, _ in parts) or 1
    bars, done, drawn = [], 0, 0
    for amount, color in parts:
        # Round the running sum, not each part, so that the bars never pass size.
        done += amount
        reach = round(done / total * size)
        bars.append(("|" * (reach - drawn), color))
        drawn = reach
    used = drawn
    return [(f"{label:<9}[", "cyan bold")] + bars + [(" " * max(size - used, 0) + "]", "")]


def align_right(segments, text, width):
    room = width - 1 - sum(sum(map(char_width, part)) for part, _ in segments) - len(text)
    return segments + [(" " * room + text, "bold")] if room > 0 else segments


def call_mark(call):
    """Return ▶ for a running call, ✓ for a call that is done, ✗ for a failed call, else ·."""
    if is_running(call):
        return ("▶ ", "green bold")
    if not call["end"]:
        return ("· ", "dim")
    return ("✗ ", "red bold") if call["failed"] else ("✓ ", "dim")


def node_badge(node):
    """Return the ST cell of a tree line: AGENT for a subagent call, SKILL for a skill load."""
    if node["kind"] == "skill":
        return (" SKILL ", "yellow")
    return (" AGENT ", "white on_blue" if is_running(node) else "red" if node["failed"] else "blue")


def node_segments(node):
    if node["kind"] == "skill":
        detail = f"  {node['detail']}" if node["detail"] else ""
        return [("◆ ", "yellow"), (node["skill"], "yellow bold"), (detail, "dim")]
    return call_segments(node)


def call_segments(call):
    """Return a mark, the agent in the color of its model, the task, and the run time or result."""
    took = sessions.duration(run_time(call))
    tail = f"  {took}  {call['result']}" if call["end"] else f"  {took}"
    color = MODEL_COLORS.get(call["model"], "white")
    settings = call["model"] + (f":{call['effort']}" if call["effort"] else "")
    settings += ", resumed" if call["resumed"] else ""
    return [call_mark(call), (call["agent"], color + " bold"), (f" ({settings}) ", "dim"),
            (call["task"], ""), (tail, "dim")]


def now_segment(session, size):
    """Return what the session needs, else its running agent, else its last result."""
    calls = agent_calls(session["rows"])
    running = [call for call in calls if is_running(call)]
    ended = [call for call in calls if call["end"]]
    if needs_you(session):
        return (fit(needs_you(session), size), "yellow")
    if running:
        return (fit(running_text(running[-1]), size), "green")
    if ended:
        return (fit(f"{ended[-1]['agent']}: {ended[-1]['result']}", size), "dim")
    return (fit("", size), "")


# Views. Each view returns (top, body, focus, bottom). Only the body scrolls, and the focus
# range of body lines stays visible.


def header_lines(app, width):
    """Return htop meters: sessions by status, agent calls today, and agent time today by model."""
    size = max(min(width // 3, 40), 10)
    counts = Counter(session["status"] for session in app.every)
    calls = [call for s in app.every for call in agent_calls(s["rows"]) if call["start"] >= today_start()]
    running, models = sum(map(is_running, calls)), model_times(calls)
    statuses = " ".join(f"{counts[s]} {text.lower()}" for s, (text, _) in STATUS_LOOK.items() if counts[s])
    model_text = "  ".join(f"{name} {sessions.duration(seconds)}" for name, seconds in models)
    status_parts = [(counts[status], color) for status, (_, color) in STATUS_LOOK.items()]
    model_parts = [(seconds, MODEL_COLORS.get(name, "white")) for name, seconds in models]
    return [(align_right(meter("Sessions", status_parts, size) + [(" " + statuses, "")],
                         time.strftime("%H:%M:%S"), width), ""),
            (meter("Agents", [(running, "green"), (len(calls) - running, "white")], size)
             + [(f" {running} running, {len(calls)} calls today", "")], ""),
            (meter("Models", model_parts, size) + [(" " + model_text, "")], "")]


def model_times(calls):
    """Return (model, seconds) of agent time for the MAX_MODELS models with the most time, most first.
    Add the time of the other models as "other"."""
    times = Counter()
    for call in calls:
        times[call["model"]] += run_time(call)
    ranked = times.most_common()
    if len(ranked) <= MAX_MODELS:
        return ranked
    return ranked[:MAX_MODELS] + [("other", sum(seconds for _, seconds in ranked[MAX_MODELS:]))]


def key_labels(keys, width):
    """Return the (key, label) pairs that fit in the width: the full labels, else short labels, else only the keys."""
    for labels in (keys, [(key, SHORT_LABELS.get(label, label)) for key, label in keys], [(key, "") for key, _ in keys]):
        if sum(len(key) + len(label) + 3 for key, label in labels) <= width - SORT_NOTE_WIDTH:
            return labels
    return [(key, "") for key, _ in keys]


def key_bar(app, keys, width):
    if app.typing:
        return [([("Search: ", "cyan bold"), (app.query + "▏", "")], "")]
    segments = [part for key, label in key_labels(keys, width)
                for part in ((key, KEY), (f" {label}  " if label else "  ", ""))]
    shown = [f"sort: {app.sort_order}", app.status_filter, app.query and f'"{app.query}"', "with done/exited" if app.show_done else "",
             "running agents only" if app.running_only else ""]
    return [(segments + [(", ".join(filter(None, shown)), "yellow")], "")]


def empty_lines(app):
    if not app.every:
        return [([("  No session files found. Run: sessions.py check", "yellow")], "")]
    return [([("  No sessions to show. Press a to show done and exited sessions, or change f or /.", "")], "")]


def wide_list(app, width, height):
    goal_width = max(width - 69, 10)

    def row(session, row_style):
        return [([badge(session["status"]), (fit(" " + session["title"], 23) + " ", "bold"),
                  (fit(sessions.label(session), goal_width), ""), (" ", ""), now_segment(session, 30),
                  (sessions.clock(session["updated"])[:5].rjust(6), "dim")], row_style)]
    head = f"{'':7}{fit(' SESSION', 24)}{fit('NAME', goal_width)}{fit(' NOW', 31)}   UPD"
    body, focus = list_body(app, row)
    panel = panel_lines(app.sessions[app.selected], width) if app.sessions and height >= PANEL_MIN_HEIGHT else []
    top = header_lines(app, width) + [BLANK, ([(head, "")], COLUMN_HEADER)]
    return top, body, focus, panel + key_bar(app, LIST_KEYS, width)


def narrow_list(app, width):
    def card(session, row_style):
        return [([badge(session["status"]), (" " + session["title"], "bold"),
                  ("  " + sessions.clock(session["updated"]), "dim")], row_style),
                ([("   " + sessions.label(session), "")], row_style),
                ([("   ", ""), now_segment(session, width - 4)], row_style)]
    body, focus = list_body(app, card)
    return header_lines(app, width) + [BLANK], body, focus, key_bar(app, LIST_KEYS, width)


def list_body(app, session_lines):
    """Return the lines of each session, each followed by its agent tree, and the range of the selected
    session and its tree."""
    body, focus = [], None
    for index, session in enumerate(app.sessions):
        start = len(body)
        body += session_lines(session, SELECTED if index == app.selected else "")
        body += tree_lines(session, app.running_only)
        if index == app.selected:
            focus = (start, len(body) - 1)
    return body or empty_lines(app), focus


def tree_lines(session, running_only):
    """Return one line for each agent call and skill load since the last prompt."""
    tree = call_tree(turn_nodes(session["rows"]), running_only)
    return [([node_badge(node), (" " + prefix, "dim")] + node_segments(node), "") for prefix, node in tree]


def panel_lines(session, width):
    """Return 7 lines about the selected session, for under the wide list."""
    calls = agent_calls(session["rows"])
    rows = [("Goal", session["goal"], "")] if session["goal"] else []
    if needs_you(session):
        rows.append(("Needs you", needs_you(session), "yellow"))
    rows += [("Last", f"{c['agent']} {call_outcome(c)}: {c['result']}", "red" if c["failed"] else "")
             for c in [c for c in calls if c["end"]][-1:]]
    rows += [("Done", item, "") for item in section(session["text"], "Done")[-1:]]
    rows += [("Decided", item, "") for item in section(session["text"], "Decisions")[-1:]]
    lines = [([(f"─ {sessions.label(session)}  {session['title']} " + "─" * width, "dim")], "")]
    lines += [([(f" {label:<10}", "cyan bold"), (text, style)], "") for label, text, style in rows[:6]]
    return lines + [BLANK] * (7 - len(lines))


def call_outcome(call):
    """Return the outcome of an ended call. An end row with no outcome is a message, not a call end."""
    if call["failed"]:
        return call["outcome"]
    return f"done in {sessions.duration(run_time(call))}" if call["outcome"] else "message"


def detail_view(app, width):
    session = app.sessions[app.selected]
    tabs = [(f" {name} ", SELECTED if app.tab == name.lower() else "dim") for name in ("Summary", "Log")]
    top = [([badge(session["status"]), (" " + sessions.label(session), "bold"), (f"  {session['title']}", ""),
             (f"  updated {sessions.clock(session['updated'])}", "dim")], ""),
           ([tabs[0], (" ", ""), tabs[1]], ""), BLANK]
    body = summary_lines(session, width) if app.tab == "summary" else log_lines(session["rows"])
    return top, body, None, key_bar(app, DETAIL_KEYS, width)


def summary_lines(session, width):
    """Return the goal, what the session needs, the auditor sections, and the timeline."""
    lines = block("Goal", [session["goal"]] if session["goal"] else [], width)
    lines += block("Needs you", [needs_you(session)] if needs_you(session) else [], width)
    for heading in ("Done", "Decisions", "Next step"):
        lines += block(heading, section(session["text"], heading), width)
    return lines + timeline_lines(session["rows"])


def block(heading, items, width):
    """Return a heading and its items, wrapped to the width. Return no lines for no items."""
    if not items:
        return []
    parts = [part for item in items for part in textwrap.wrap(item, max(width - 5, 20))]
    return [([(heading, "cyan bold")], "")] + [([("  " + part, "")], "") for part in parts] + [BLANK]


def timeline_lines(rows):
    """Return the prompts, agent calls, and skill loads, oldest first."""
    calls, lines = iter(agent_calls(rows)), []
    for row in rows:
        if row[1] == "prompt":
            lines.append(([(f"  {row[0][11:16]} ", "dim"), ("you ", "yellow bold"), (row[4], "")], ""))
        elif row[1] in ("start", "resume"):
            lines.append(([(f"  {row[0][11:16]} ", "dim")] + call_segments(next(calls)), ""))
        elif row[1] == "skill" and row[4] != "preloaded":
            by = f"  by {caller_of(row)['caller']}" if caller_of(row)["caller"] else ""
            lines.append(([(f"  {row[0][11:16]} ", "dim")] + node_segments(skill_loads([row])[0]) + [(by, "dim")], ""))
    return [([("Timeline", "cyan bold")], "")] + lines if lines else []


def log_lines(rows):
    """Return the log rows, newest first."""
    return [([(row[0][5:] + "  ", "dim"), (f"{row[1]:<7}", EVENT_COLORS.get(row[1], "")),
              ("  ".join(part for part in row[2:] if part.strip("- ")), "")], "") for row in reversed(rows)]


def build_screen(app, width, height):
    if app.view == "detail" and app.sessions:
        return detail_view(app, width)
    if width < NARROW_WIDTH:
        return narrow_list(app, width)
    return wide_list(app, width, height)


def compose(screen, height, first):
    """Return the lines that fill the height, and the scroll position that keeps the focus visible."""
    top, body, focus, bottom = screen
    room = max(height - len(top) - len(bottom), 1)
    if focus:  # Show the end of the focus range if it fits, and always its first line.
        first = min(max(first, focus[1] - room + 1), focus[0])
    first = max(0, min(first, len(body) - room))
    visible = body[first:first + room]
    return top + visible + [BLANK] * (room - len(visible)) + bottom, first


# Screen and keys


class App:
    """The state of the screen: the view, the selected session, and the search."""

    def __init__(self):
        self.view, self.tab, self.selected, self.first = "list", "summary", 0, 0
        self.running_only = False
        self.show_done, self.query, self.typing, self.status_filter = False, "", False, None
        self.every, self.sessions = [], []
        self.sort_index = 0  # In sessions.SORT_ORDERS. It stays when the filter or the search changes.

    @property
    def sort_order(self):
        return sessions.SORT_ORDERS[self.sort_index]

    def reload(self):
        """Read the session files again. Keep the same session selected."""
        path = self.sessions[self.selected]["path"] if self.sessions else None
        _, self.every, shown = sessions.load_sessions(self.show_done, self.sort_order)
        self.sessions = [session for session in shown if self.matches(session)]
        paths = [session["path"] for session in self.sessions]
        self.selected = paths.index(path) if path in paths else min(self.selected, max(len(paths) - 1, 0))

    def matches(self, session):
        text = f"{session['title']} {session['name']} {session['goal']}".lower()
        return self.query.lower() in text and self.status_filter in (None, session["status"])

    def handle(self, key):
        """Change the state for one key. Return False to quit."""
        if self.typing:
            self.type_search(key)
        elif key in ("q", "\x1b") and self.view != "list":
            self.show("list")
        elif key == "\x1b" and (self.query or self.status_filter):
            self.query, self.status_filter = "", None
        elif key in ("q", "\x1b"):
            return False
        elif key in STEPS:
            self.move(STEPS[key])
        elif key in ("\n", "\r", curses.KEY_ENTER) and self.sessions and self.view != "detail":
            self.show("detail")
        elif self.view == "detail" and key in ("t", "/", "f", "a", "s"):
            pass  # A reload would change the list under the detail.
        elif key == "t":
            self.running_only = not self.running_only
        elif key == "\t" and self.view == "detail":
            self.tab, self.first = ("log" if self.tab == "summary" else "summary"), 0
        elif key == "/":
            self.typing = True
        elif key == "f":
            self.status_filter = FILTERS[(FILTERS.index(self.status_filter) + 1) % len(FILTERS)]
        elif key == "s":
            self.sort_index = (self.sort_index + 1) % len(sessions.SORT_ORDERS)
        elif key == "a":
            self.show_done = not self.show_done
        return True

    def show(self, view):
        self.view, self.tab, self.first = view, "summary", 0

    def move(self, step):
        if self.view == "detail":
            self.first = max(self.first + step, 0)
        elif self.sessions:
            self.selected = max(0, min(self.selected + step, len(self.sessions) - 1))

    def type_search(self, key):
        before = self.query
        if key in ("\n", "\r", curses.KEY_ENTER):
            self.typing = False
        elif key == "\x1b":
            self.typing, self.query = False, ""
        elif key in ("\x7f", "\b", curses.KEY_BACKSPACE):
            self.query = self.query[:-1]
        elif isinstance(key, str) and key.isprintable():
            self.query += key
        if self.query != before:
            self.selected = 0


def make_style():
    """Return a function that turns a style such as "bold yellow" into a curses attribute."""
    pairs = {}

    def style(name):
        words = name.split()
        attribute = (curses.A_BOLD if "bold" in words else 0) | (curses.A_DIM if "dim" in words else 0)
        foreground = next((COLORS[word] for word in words if word in COLORS), -1)
        background = next((COLORS[word[3:]] for word in words if word.startswith("on_")), -1)
        if not curses.has_colors():
            return attribute | (curses.A_REVERSE if background != -1 else 0)
        if (foreground, background) not in pairs:
            number = len(pairs) + 1
            curses.init_pair(number, foreground, background)
            pairs[(foreground, background)] = curses.color_pair(number)
        return attribute | pairs[(foreground, background)]
    return style


def paint(window, lines, style):
    """Draw the lines. Keep the last column empty: curses fails on a write to the last cell."""
    height, width = window.getmaxyx()
    window.erase()
    for y, (segments, row_style) in enumerate(lines[:height]):
        if row_style:
            window.addstr(y, 0, " " * (width - 1), style(row_style))
        x = 0
        for text, name in segments:
            text = cut(text, width - 1 - x)
            window.addstr(y, x, text, style(row_style if row_style and "on_" not in name else name))
            x += sum(map(char_width, text))
    window.refresh()


def run(window):
    if curses.has_colors():
        curses.use_default_colors()
    try:
        curses.curs_set(0)
    except curses.error:
        pass  # Some terminals cannot hide the cursor.
    window.timeout(REFRESH_MS)
    style, app, lines = make_style(), App(), []
    while True:
        height, width = window.getmaxyx()
        try:
            app.reload()
            lines, app.first = compose(build_screen(app, width, height), height, app.first)
        except (IndexError, ValueError):
            pass  # A file in the middle of a write: keep the last good screen.
        paint(window, lines, style)
        try:
            key = window.get_wch()
        except curses.error:
            continue  # No key before the timeout: draw again with new data.
        if not app.handle(key):
            return


def main():
    locale.setlocale(locale.LC_ALL, "")
    os.environ.setdefault("ESCDELAY", "25")  # Esc acts after 25 ms, not after the default 1 s.
    try:
        curses.wrapper(run)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
