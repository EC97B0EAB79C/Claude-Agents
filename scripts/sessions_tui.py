#!/usr/bin/env python3
"""Show the sessions full screen, like htop. Start it with: sessions.py tui

Views: the list of sessions, each with the tree of its agent calls, and a panel for the
selected session; the detail of one session; and the running agents of all sessions. In a terminal
narrower than NARROW_WIDTH, the list shows cards. The data comes from sessions.py; this file only draws it.
"""

import bisect
import curses
import locale
import os
import textwrap
import time
import unicodedata
from collections import Counter
from typing import NamedTuple

import sessions
from agent_tracking import (PROJECTS_ROOT, QUIET_AFTER, STATUS_LOOK, ToolCache, TranscriptFinder, agent_calls, caller_of,
                            calls_of, digest_lines, is_running, is_stuck, needs_you, quiet_times, run_time,
                            running_agents, session_questions, skill_loads, skills_of, waiting_sessions, with_calls)
from seen_state import SEEN_FILE, SeenState

REFRESH_MS = 2000
NARROW_WIDTH = 100
DIGEST_WIDTH = 40  # The digest is made for a phone: it stays this wide on a wide terminal too.
PANEL_MIN_HEIGHT = 20  # Under this height, the panel would push the key bar and the search prompt out.
DIM_STATUSES = ("exited",)  # The badge of a closed session is dim, so that it does not look like a finished task.
MODEL_COLORS = {"haiku": "cyan", "sonnet": "blue", "opus": "magenta", "fable": "green"}
SORT_NOTE_WIDTH = 14  # Room that the key bar keeps for "sort: updated".
MAX_MODELS = 3  # The Models meter adds the agent time of the other models as "other".
EVENT_COLORS = {"prompt": "yellow", "start": "green", "resume": "cyan", "end": "white", "ask": "yellow",
                "answered": "dim"}
FILTERS = [None, "waiting for you", "blocked", "working", "stale", "done", "exited"]
COLORS = {"black": curses.COLOR_BLACK, "red": curses.COLOR_RED, "green": curses.COLOR_GREEN,
          "yellow": curses.COLOR_YELLOW, "blue": curses.COLOR_BLUE, "magenta": curses.COLOR_MAGENTA,
          "cyan": curses.COLOR_CYAN, "white": curses.COLOR_WHITE}
ORANGE_256 = 208  # "orange" needs the 256-color palette; a terminal with 8 colors shows yellow.
SELECTED, COLUMN_HEADER, KEY = "black on_cyan", "black on_green", "black on_cyan"
LIST_KEYS = [("Enter", "Detail"), ("m", "Mark all seen"), ("t", "All/running agents"), ("/", "Search"), ("f", "Filter"), ("s", "Sort"),
             ("a", "Done/exited"), ("?", "Keys"), ("q", "Quit")]
# For a narrow terminal.
SHORT_LABELS = {"All/running agents": "Agents", "Done/exited": "Done", "Summary/Log": "Log", "Go to session": "Go",
                "Back to sessions": "Back", "Mark all seen": "Seen"}
DETAIL_KEYS = [("Tab", "Summary/Log"), ("↑↓", "Scroll"), ("q", "Back")]
INBOX_KEYS = [("Enter", "Go to session"), ("n", "Back"), ("↑↓", "Move"), ("q", "Quit")]
# The list has keys that the key bar cannot show in 40 columns, so "?" opens this overlay.
HELP_KEYS = [("↑↓ j k", "Select, or scroll"), ("Enter", "Open detail, and mark its session seen"),
             ("← → h l", "Fold or unfold the agents and skills of the selected session: folded (▸), this turn, all turns"),
             ("m", "Mark all seen"),
             ("x", "Delete the selected session, after y to confirm; not while it runs"), ("t", "All calls or running"),
             ("Tab", "Summary or Log"), ("g", "Running agents"), ("n", "Waiting inbox"), ("d", "Digest for a phone"), ("/", "Search"),
             ("f", "Filter by status"), ("s", "Change order"), ("a", "Show done, exited"), ("?", "This help"),
             ("Esc q", "Back, or quit"),
            ("▶!", f"Marks an agent whose transcript file did not change for {QUIET_AFTER // 60} min (shows quiet 7m)"),
            ("⚙", "Tool in use: a guess from the last tool call without result, under the running agents of the selected session")]
KEY_SYMBOLS = {"Enter": "↵"}  # The keys-only key bar needs 4 columns less with this.
DIGEST_KEYS = [("Enter", "Go to session"), ("d", "Back"), ("m", "Mark all seen"), ("q", "Quit")]
AGENT_KEYS = [("Enter", "Go to session"), ("g", "Back to sessions"), ("/", "Search"), ("↑↓", "Move"), ("q", "Quit")]
EFFORT_SHORT = {"medium": "med"}  # The model column has 11 columns: "sonnet:med".
MIN_MODEL_WIDTH = 36  # Under this width, the agents view drops the model column too.
STEPS = {curses.KEY_DOWN: 1, "j": 1, curses.KEY_UP: -1, "k": -1, curses.KEY_NPAGE: 10, curses.KEY_PPAGE: -10}
# The levels of the agent tree of a session in the list. A new session shows its current turn.
FOLDS = ["folded", "turn", "history"]
FOLD_STEPS = {curses.KEY_LEFT: -1, "h": -1, curses.KEY_RIGHT: 1, "l": 1}

# A line is (segments, row style). A segment is (text, style). A style is words such as
# "bold yellow" or "black on_green". A row style colors the full row, for example the selected row.
BLANK = ([], "")


# Data from the session files


def turn_nodes(session, seen_time=float("inf")):
    """Return the calls and skills since the last prompt, older calls that still run, and older calls that
    ended after seen_time (finished agents that the user did not read yet), oldest first."""
    rows = session["rows"]
    prompts = [sessions.row_time(row) for row in rows if row[1] == "prompt"]
    since = prompts[-1] if prompts else 0
    calls = [call for call in calls_of(session) if call["start"] >= since or is_running(call) or (call["end"] or 0) > seen_time]
    shown = {call["id"] for call in calls}
    skills = [skill for skill in skills_of(session) if skill["start"] >= since or skill["call"] in shown]
    return sorted(calls + skills, key=lambda node: node["start"])


def history_turns(session):
    """Return (prompt row, nodes) for each turn, newest first. A turn has the calls and skills that began
    after its prompt and before the next prompt. The nodes before the first prompt have no prompt row."""
    rows = session["rows"]
    prompts = [row for row in rows if row[1] == "prompt"]
    starts = [sessions.row_time(row) for row in prompts]
    turns = [(None, [])] + [(row, []) for row in prompts]
    for node in sorted(calls_of(session) + skills_of(session), key=lambda node: node["start"]):
        turns[bisect.bisect_right(starts, node["start"])][1].append(node)
    return [turn for turn in reversed(turns) if turn[0] or turn[1]]


def has_tree(session):
    """Say if the session has an agent call or a skill load in its log: only then the fold mark shows."""
    return bool(calls_of(session) or skills_of(session))


def call_tree(nodes, running_only):
    """Return (prefix, node) pairs in tree order. Each node is under the last call that can have made it.
    With running_only, keep only the running calls, their skills, and the calls above them."""
    nodes, root = [dict(node, children=[]) for node in nodes], {"kind": "root", "children": []}
    for index, node in enumerate(nodes):
        parent_of(node, nodes[:index], root)["children"].append(node)
    if running_only:
        keep_running(root)
    return flatten(root, "", " ")[1:]


def keep_running(node):
    """Remove the calls that are done, unless a running call is under them. Keep the skills of running calls."""
    running = node["kind"] == "call" and is_running(node)
    node["children"] = [child for child in node["children"]
                        if (child["kind"] == "skill" and running) or (child["kind"] == "call" and keep_running(child))]
    return running or bool(node["children"])


def parent_of(node, earlier, root):
    """Return the last earlier call that can have made the node, else the root. A node with no caller
    and no call id is of the main agent: it skips the search, which is slow in a long tree."""
    if not node["caller"] and not node.get("call"):
        return root
    return next((call for call in reversed(earlier) if made_by(call, node)), root)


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


def running_text(call):
    return f"▶ {call['agent']} {call['task']}  {sessions.duration(run_time(call))}"


def quiet_text(quiet):
    return f"quiet {sessions.duration(quiet)}"


def new_rows(session, seen_time):
    """Return the log rows that came after the last look. The hooks append the rows in time order, so the
    search stops at the first row from the end that is not new: a screen asks this for each session."""
    rows = session["rows"]
    count = next((number for number, row in enumerate(reversed(rows)) if sessions.row_time(row) <= seen_time), len(rows))
    return rows[len(rows) - count:]


def node_is_new(node, seen_time):
    """Say if the call or skill began or ended after the last look."""
    return node["start"] > seen_time or (node.get("end") or 0) > seen_time


def new_mark(is_new):
    """Return the 2 cells before a badge. They stay blank when nothing is new, so the columns do not shift."""
    return ("* ", "orange bold") if is_new else ("  ", "")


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


def call_mark(call, quiet=None):
    """Return ▶ for a running call, ▶! for a running call that is stuck (see quiet_seconds), ✓ for a call
    that is done, ✗ for a failed call, else ·."""
    if is_running(call):
        return ("▶!", "yellow bold") if is_stuck(quiet) else ("▶ ", "green bold")
    if not call["end"]:
        return ("· ", "dim")
    return ("✗ ", "red bold") if call["failed"] else ("✓ ", "dim")


def node_badge(node):
    """Return the ST cell of a tree line: AGENT for a subagent call, SKILL for a skill load."""
    if node["kind"] == "skill":
        return (" SKILL ", "yellow")
    return (" AGENT ", "white on_blue" if is_running(node) else "red" if node["failed"] else "blue")


def node_segments(node, quiet=None):
    if node["kind"] == "skill":
        detail = f"  {node['detail']}" if node["detail"] else ""
        return [("◆ ", "yellow"), (node["skill"], "yellow bold"), (detail, "dim")]
    return call_segments(node, quiet)


def call_segments(call, quiet=None):
    """Return a mark, the agent in the color of its model, the task, and the run time or result.
    A stuck call adds how long it was quiet."""
    took = sessions.duration(run_time(call))
    tail = f"  {took}  {call['result']}" if call["end"] else f"  {took}"
    stuck = [("  " + quiet_text(quiet), "yellow bold")] if is_running(call) and is_stuck(quiet) else []
    color = MODEL_COLORS.get(call["model"], "white")
    settings = call["model"] + (f":{call['effort']}" if call["effort"] else "")
    settings += ", resumed" if call["resumed"] else ""
    return [call_mark(call, quiet), (call["agent"], color + " bold"), (f" ({settings}) ", "dim"),
            (call["task"], ""), (tail, "dim")] + stuck


def now_segment(session, size, quiet):
    """Return what the session needs, else its stuck agent, else its running agent, else its last result.
    quiet is {call id: quiet seconds} of the session."""
    calls = calls_of(session)
    running = [call for call in calls if is_running(call)]
    stuck = [call for call in running if is_stuck(quiet.get(call["id"]))]
    ended = [call for call in calls if call["end"]]
    if needs_you(session):
        return (fit(needs_you(session), size), "yellow")
    if stuck:
        return (fit(f"▶! {stuck[-1]['agent']} {quiet_text(quiet[stuck[-1]['id']])}", size), "yellow")
    if running:
        return (fit(running_text(running[-1]), size), "green")
    if ended:
        return (fit(f"{ended[-1]['agent']}: {ended[-1]['result']}", size), "dim")
    return (fit("", size), "")


# Views. Each view returns (top, body, focus, bottom). Only the body scrolls, and the focus
# range of body lines stays visible.


METER_FIXED_WIDTH = 11  # The label, "[" and "]" of a meter.


def header_lines(app, width):
    """Return htop meters: sessions by status, agent calls today, and agent time today by model."""
    size = max(min(width // 3, 40), 10)
    counts = Counter(session["status"] for session in app.every)
    since = today_start()
    calls = [call for s in app.every for call in calls_of(s) if call["start"] >= since]
    running, models = sum(map(is_running, calls)), model_times(calls)
    statuses = " ".join(f"{counts[s]} {text.lower()}" for s, (text, _) in STATUS_LOOK.items() if counts[s])
    model_text = "  ".join(f"{name} {sessions.duration(seconds)}" for name, seconds in models)
    status_parts = [(counts[status], color) for status, (_, color) in STATUS_LOOK.items()]
    model_parts = [(seconds, MODEL_COLORS.get(name, "white")) for name, seconds in models]
    new_count = app.new_count()
    new_badge = [(f" {new_count} new ", "black on_orange bold")] if new_count else []
    stuck_badge = [(f" {app.stuck_count()} stuck ", "black on_orange bold")] if app.stuck_count() else []
    badges = new_badge + stuck_badge
    badge_width = sum(sum(map(char_width, text)) for text, _ in badges)
    if METER_FIXED_WIDTH + size + len(statuses) + 2 + badge_width > width:
        statuses = ""  # In a narrow terminal the badges matter more than the status counts.
    status_text = [(" " + statuses + " ", "")] if statuses else [(" ", "")]
    return [(align_right(meter("Sessions", status_parts, min(size, max(width - METER_FIXED_WIDTH - badge_width - 1, 4)))
                         + status_text + badges, time.strftime("%H:%M:%S"), width), ""),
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
    for labels in (keys, [(key, SHORT_LABELS.get(label, label)) for key, label in keys], [(KEY_SYMBOLS.get(key, key), "") for key, _ in keys]):
        if sum(len(key) + len(label) + 3 for key, label in labels) <= width - SORT_NOTE_WIDTH:
            return labels
    return [(KEY_SYMBOLS.get(key, key), "") for key, _ in keys]


def key_bar(app, keys, width):
    if app.typing:
        return [([("Search: ", "cyan bold"), (app.query + "▏", "")], "")]
    if app.deleting or app.notice:
        return [([(f"Delete {app.deleting['title']}? y/n" if app.deleting else app.notice, "yellow bold")], "")]
    segments = [part for key, label in key_labels(keys, width)
                for part in ((key, KEY), (f" {label}  " if label else "  ", ""))]
    return [(segments + [(", ".join(filter(None, key_notes(app))), "yellow")], "")]


def key_notes(app):
    """Return the texts that the key bar shows after the keys: the sort order, the filters, and the search."""
    search = app.query and f'"{app.query}"'
    if app.view in ("inbox", "digest"):
        return []
    if app.view == "agents":
        return [search]
    return [f"sort: {app.sort_order}", app.status_filter, search, "with done/exited" if app.show_done else "",
            "running agents only" if app.running_only else ""]


def empty_lines(app):
    if not app.every:
        return [([("  No session files found. Run: sessions.py check", "yellow")], "")]
    return [([("  No sessions to show. Press a to show done and exited sessions, or change f or /.", "")], "")]


# The fixed columns of a wide row: the new mark 2, the badge 7, the title 24, a space, NOW 30, and UPD 6. The
# last column of the screen stays empty (see paint), so the NAME column gets the width less these and 1.
WIDE_FIXED_WIDTH = 2 + 7 + 24 + 1 + 30 + 6 + 1


def wide_list(app, width, height):
    goal_width = max(width - WIDE_FIXED_WIDTH, 10)

    def row(session, row_style):
        return [([new_mark(app.session_is_new(session)), badge(session["status"]),
                  (fit(f"{app.fold_mark(session)} {session['title']}", 23) + " ", "bold"),
                  (fit(sessions.label(session), goal_width), ""), (" ", ""), now_segment(session, 30, app.quiet_of(session)),
                  (sessions.clock(session["updated"])[:5].rjust(6), "dim")], row_style)]
    head = f"{'':9}{fit('  SESSION', 24)}{fit('NAME', goal_width)}{fit(' NOW', 31)}   UPD"
    body, focus = list_body(app, row, width)
    panel = panel_lines(app.sessions[app.selected], width) if app.sessions and height >= PANEL_MIN_HEIGHT else []
    top = header_lines(app, width) + [BLANK, ([(head, "")], COLUMN_HEADER)]
    return top, body, focus, panel + new_note(app, width) + tier_note(app, width) + tool_note(app, width) + key_bar(app, LIST_KEYS, width)


def new_note(app, width):
    """Return the note that explains the marks, for a wide list that has marks."""
    if not app.new_count():
        return []
    text = f"* new event since your last look ({sessions.clock(app.seen.all_seen)[-5:]}). Enter on a session clears its marks."
    return [BLANK] + [([("  " + part, "dim")], "") for part in textwrap.wrap(text, max(width - 4, 20))]


def tier_note(app, width):
    """Return the legend of the marks of a running agent, only while an agent is stuck."""
    if not app.stuck_count():
        return []
    minutes = QUIET_AFTER // 60
    if width < NARROW_WIDTH:
        return [([("▶!", "yellow bold"), (f" quiet {minutes} min   ", "dim"), ("·", "dim bold"), (" 2 h", "dim")], "")]
    return [BLANK, ([("  Tiers  ", "dim"), ("▶", "green bold"), (" normal   ", "dim"), ("▶!", "yellow bold"),
                     (f" quiet {minutes} min (transcript file not written)   ", "dim"), ("·", "dim bold"),
                     (" no end after 2 h (exists today)", "dim")], "")]


def narrow_list(app, width):
    def card(session, row_style):
        clock = "  " + sessions.clock(session["updated"])
        title = cut(session["title"], width - 1 - 2 - 7 - 3 - len(clock))  # The title makes room for the clock.
        return [([new_mark(app.session_is_new(session)), badge(session["status"]),
                  (f" {app.fold_mark(session)} {title}", "bold"), (clock, "dim")], row_style),
                ([("     " + sessions.label(session), "")], row_style),
                ([("     ", ""), now_segment(session, width - 6, app.quiet_of(session))], row_style)]
    body, focus = list_body(app, card, width)
    return header_lines(app, width) + [BLANK], body, focus, tier_note(app, width) + tool_note(app, width) + key_bar(app, LIST_KEYS, width)


def list_body(app, session_lines, width):
    """Return the lines of each session, each followed by its agent tree, and the range of the selected
    session and its tree."""
    body, focus = [], None
    for index, session in enumerate(app.sessions):
        start, selected = len(body), index == app.selected
        body += session_lines(session, SELECTED if selected else "")
        body += session_tree(session, app.fold_of(session), app.tree_look(session, selected), width)
        if selected:
            focus = (start, len(body) - 1)
    return body or empty_lines(app), focus


class TreeLook(NamedTuple):
    """What the tree lines of one session need from the app."""
    running_only: bool
    seen_time: float
    quiet: dict  # {call id: quiet seconds}
    tools: dict  # {call id: (tool name, argument, seconds)}, only for the selected session


def session_tree(session, fold, look, width):
    """Return the tree lines of the session for its fold: none, the current turn, or all turns, newest first.
    The current turn has the calls and skills since the last prompt, and older calls that run or ended unseen."""
    if fold == "folded":
        return []
    if fold == "turn":
        return tree_lines(turn_nodes(session, look.seen_time), look, width)
    lines = []
    for prompt, nodes in history_turns(session):
        tree = tree_lines(nodes, look, width)
        if tree or not look.running_only:
            lines += ([prompt_line(prompt, look.seen_time, width)] if prompt else []) + tree
    return lines


def tree_lines(nodes, look, width):
    """Return one line for each call and skill in tree order, and a tool line under each running call that
    has a tool in look.tools."""
    lines = []
    for prefix, node in call_tree(nodes, look.running_only):
        lines.append(([new_mark(node_is_new(node, look.seen_time)), node_badge(node), (" " + prefix, "dim")]
                      + node_segments(node, look.quiet.get(node.get("id"))), ""))
        if node.get("id") in look.tools and is_running(node):
            lines.append(tool_line(prefix, look.tools[node["id"]], width))
    return lines


def prompt_line(row, seen_time, width):
    """Return the line of a prompt in the history: its time and its text."""
    return ([new_mark(sessions.row_time(row) > seen_time), (" YOU   ", "yellow"),
             (cut(f" {row[0][11:16]} {row[4]}", max(width - 10, 10)), "")], "")


def tool_line(prefix, tool, width):
    """Return the dim line of the tool in use. It keeps the tree line of the prefix and starts under the agent name."""
    name, argument, seconds = tool
    tree = prefix[:-3] + ("   " if prefix.endswith("└─ ") else "│  ")
    text = f"⚙ {name}{': ' + argument if argument else ''}  {sessions.duration(seconds)}"
    return ([(" " * 9, ""), (" " + tree + "  ", "dim"), (cut(text, max(width - len(tree) - 12, 10)), "dim")], "")


def tool_note(app, width):
    """Return the note that explains the ⚙ line, only while the list shows one."""
    if not app.shows_tools():
        return []
    text = "⚙ tool in use (a guess from the last tool call without result), selected session only"
    return [([(text if width >= NARROW_WIDTH else "⚙ tool in use (a guess)", "dim")], "")]


def panel_lines(session, width):
    """Return 7 lines about the selected session, for under the wide list."""
    calls = calls_of(session)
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
    updated, title = f"  updated {sessions.clock(session['updated'])}", f"  {session['title']}"
    room = width - 1 - 7 - 1 - len(title) - len(updated)  # The label makes room for the title and the time.
    top = [([badge(session["status"]), (" " + cut(sessions.label(session), max(room, 0)), "bold"), (title, ""),
             (updated, "dim")], ""),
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
    return [([(row[0][5:] + "  ", "dim"), (f"{row[1]:<9}", EVENT_COLORS.get(row[1], "")),
              ("  ".join(part for part in row[2:] if part.strip("- ")), "")], "") for row in reversed(rows)]


def agent_text(item):
    return f"{item['call']['agent']} {item['call']['task']} {item['session']['title']}".lower()


def model_setting(call):
    """Return the model and its effort as "sonnet:med"."""
    return call["model"] + (f":{EFFORT_SHORT.get(call['effort'], call['effort'])}" if call["effort"] else "")


def agent_columns(width):
    """Return the (title, size) of the columns of the agents view. Under NARROW_WIDTH, the task is dropped,
    and in a very narrow terminal the model too."""
    if width >= NARROW_WIDTH:
        return [("AGENT", 11), ("MODEL", 11), ("SESSION", 14), ("TASK", width - 45), ("RUN", 6)]
    columns = [("AGENT", 10), ("SESSION", 13), ("MODEL", 9), ("RUN", 5)]
    return columns if width >= MIN_MODEL_WIDTH else [column for column in columns if column[0] != "MODEL"]


def agent_cell(item, title, narrow):
    """Return the text and style of one cell of a running agent."""
    call = item["call"]
    if title == "AGENT":
        return call["agent"], MODEL_COLORS.get(call["model"], "white") + " bold"
    if title == "MODEL":
        return (call["model"] if narrow else model_setting(call)), "dim"
    if title == "SESSION":
        return item["session"]["title"], ""
    if title == "TASK":
        return call["task"] + (f"  {quiet_text(item['quiet'])}" if is_stuck(item["quiet"]) else ""), ""
    return sessions.duration(run_time(call)).rjust(5), ""


def agent_row(item, columns, narrow):
    cells = [agent_cell(item, title, narrow) for title, _ in columns]
    last = len(columns) - 1
    segments = [(fit(text, size) if index == last else fit(text, size - 1) + " ", style)
                for index, ((text, style), (_, size)) in enumerate(zip(cells, columns))]
    return [call_mark(item["call"], item["quiet"])] + segments


def agents_heading(items, narrow):
    count, in_sessions = len(items), len({item["session"]["path"] for item in items})
    if narrow:
        return [("Running agents", "cyan bold"), (f" {count}", "")]
    agents, places = ("agent" if count == 1 else "agents"), ("session" if in_sessions == 1 else "sessions")
    return [("Running agents", "cyan bold"), (f"  {count} {agents} in {in_sessions} {places}, longest run first", "")]


def agents_footer(app, items, width):
    """Return the note that done and waiting agents are not listed, and the open sessions that run no agent."""
    busy = {item["session"]["path"] for item in running_agents(app.every)}
    idle = [s["title"] for s in app.every if s["status"] not in sessions.CLOSED_STATUSES and s["path"] not in busy]
    text = "Done and waiting agents are not listed."
    text += f" Sessions without a running agent: {', '.join(idle)}." if idle else ""
    return [BLANK] + [([("  " + part, "dim")], "") for part in textwrap.wrap(text, max(width - 4, 20))]


def agents_view(app, width):
    """Return the running agents of all sessions, longest run first, one line each."""
    items, narrow = app.agent_items(), width < NARROW_WIDTH
    columns, selected = agent_columns(width), app.agent_index(items)
    head = "  " + "".join(fit(title if title != "RUN" else title.rjust(size - 1), size) for title, size in columns)
    top = header_lines(app, width) + [BLANK, (agents_heading(items, narrow), ""), BLANK, ([(head, "")], COLUMN_HEADER)]
    body = [(agent_row(item, columns, narrow), SELECTED if index == selected else "")
            for index, item in enumerate(items)]
    if not items:
        message = "  No running agent matches the search." if app.query else "  No agent runs now."
        body = [([(message, "")], "")]
    bottom = agents_footer(app, items, width) + key_bar(app, AGENT_KEYS, width)
    return top, body, (selected, selected) if items else None, bottom


def ended_calls_text(session):
    """Return the ended calls of the current turn as "✓ writer draft API docs 4m, ..."."""
    calls = [node for node in turn_nodes(session) if node["kind"] == "call" and node["end"]]
    return ", ".join(f"{call_mark(call)[0]}{call['agent']} {call['task']} {sessions.duration(run_time(call))}"
                     for call in calls)


def inbox_title(title, size):
    """Return the title if it fits, else its name without the branch, cut to size."""
    return title if len(title) <= size else cut(title.split(" / ")[0], size)


def inbox_entry(session, selected, width):
    """Return the lines of one waiting session: badge line, goal, the full needs text, and the ended calls.
    The narrow card follows the phone mockup: shorter wait text, no Goal label, no heading, no calls."""
    narrow = width < NARROW_WIDTH
    indent, wrap_width = (3, width - 6) if narrow else (8, width - 10)
    pad, waited = " " * indent, sessions.duration(time.time() - session["header_time"])
    wait_text = f"{waited} wait" if narrow else f"waiting {waited} since {sessions.clock(session['header_time'])[-5:]}"
    title_room = width - len(badge(session["status"])[0]) - len(wait_text) - 3
    lines = [([badge(session["status"]), (" " + inbox_title(session["title"], title_room), "bold"), ("  " + wait_text, "")],
              SELECTED if selected else "")]
    if session["goal"]:
        lines.append(([(pad + ("" if narrow else "Goal "), "dim"), (cut(session["goal"], wrap_width), "dim")], ""))
    questions = session_questions(session)
    if questions and not narrow:
        lines.append(([(pad, ""), ("Needs you", "yellow bold")], ""))
    text_pad = pad if narrow else pad + "  "
    for question in questions:
        lines += [([(text_pad + part, "yellow")], "") for part in textwrap.wrap(question, wrap_width)]
    ended = ended_calls_text(session)
    if ended and not narrow:
        lines.append(([(pad + "Agents ", "dim"), (cut(ended, width - indent - 8), "dim")], ""))
    return lines + [BLANK]


def inbox_footer(app, waiting, width):
    working = [s["title"] for s in app.every if s["status"] == "working"]
    text = "No session waits for you." if not waiting else "No other session waits." if len(waiting) == 1 else ""
    text += f" Working sessions: {', '.join(working)}." if working else ""
    return [([("  " + part, "dim")], "") for part in textwrap.wrap(text.strip(), max(width - 4, 20))]


def inbox_view(app, width):
    """Return the sessions that wait for the user, the longest wait first, with the full needs text."""
    waiting, narrow = waiting_sessions(app.every), width < NARROW_WIDTH
    selected = app.inbox_index(waiting)
    if narrow:
        heading = [("Inbox", "cyan bold"), (f" {len(waiting)} needs you", "")]
    else:
        heading = [("Waiting inbox", "cyan bold"),
                   (f"  {len(waiting)} of {len(app.every)} sessions needs you, longest wait first", "")]
    top = header_lines(app, width) + [BLANK, (heading, ""), BLANK]
    body, focus = [], None
    for index, session in enumerate(waiting):
        start = len(body)
        body += inbox_entry(session, index == selected, width)
        if index == selected:
            focus = (start, len(body) - 1)
    return top, body, focus, inbox_footer(app, waiting, width) + key_bar(app, INBOX_KEYS, width)


def digest_view(app, width):
    """Return the digest: the same lines that sessions.py digest prints, with the session list reloaded."""
    def quiet_of(session, call):
        return app.quiet_of(session).get(call["id"])

    body = [(line, "") for line in digest_lines(app.every, quiet_of, time.time(), min(width, DIGEST_WIDTH))]
    top = [([("Digest", "cyan bold"), (" " + time.strftime("%H:%M"), "dim")], "")]
    note = [BLANK, ([("Also in a shell: sessions.py digest", "dim")], "")]
    return top, body, None, note + key_bar(app, DIGEST_KEYS, width)


def help_view(width):
    """Return the list of all keys."""
    body = []
    for key, text in HELP_KEYS:
        wrapped = textwrap.wrap(text, max(width - 14, 10))
        body += [([("  " + fit(key if number == 0 else "", 8), KEY if number == 0 else ""), ("  " + part, "")], "")
                 for number, part in enumerate(wrapped)]
    return [([("Keys", "cyan bold")], ""), BLANK], body, None, [([("Press any key to close.", "dim")], "")]


def build_screen(app, width, height):
    if app.help:
        return help_view(width)
    if app.view == "inbox":
        return inbox_view(app, width)
    if app.view == "digest":
        return digest_view(app, width)
    if app.view == "detail" and app.sessions:
        return detail_view(app, width)
    if app.view == "agents":
        return agents_view(app, width)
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

    def __init__(self, load_sessions=sessions.load_sessions, seen=None, finder=None):
        # All three are given from outside, so that tests need no session files, do not write the real seen file,
        # and do not look at the real transcripts.
        self.load_sessions = load_sessions
        self.finder = finder or TranscriptFinder(PROJECTS_ROOT)
        self.tool_cache = ToolCache()
        self.quiet = {}  # session path -> {call id: seconds since its transcript changed}; see reload
        self.tools = {}  # session path -> the result of tools_of, until the next reload
        self.seen = seen or SeenState(SEEN_FILE, time.time())
        self.view, self.tab, self.selected, self.first = "list", "summary", 0, 0
        self.folders = []  # The sessions folders of the last load: the only places where a delete may remove files.
        self.deleting = None  # The session that waits for y or n.
        self.notice = ""  # A short message for the key bar until the next key.
        self.help = False  # The help overlay: it shows over any view and the next key closes it.
        self.inbox_selected = 0
        self.agent_selected = 0  # The agents view has its own index: its rows are agents, not sessions.
        self.running_only = False
        self.folds = {}  # session path -> index in FOLDS, for the sessions that the user folded or unfolded
        self.show_done, self.query, self.typing, self.status_filter = False, "", False, None
        self.loaded_with = None  # The list_settings of the last reload.
        self.every, self.sessions = [], []
        self.sort_index = 0  # In sessions.SORT_ORDERS. It stays when the filter or the search changes.

    @property
    def sort_order(self):
        return sessions.SORT_ORDERS[self.sort_index]

    def list_settings(self):
        """Return the settings that choose and order the sessions of the list. A change needs a reload."""
        return self.show_done, self.sort_order, self.status_filter, self.query

    def reload(self, keep=None):
        """Read the session files again. Keep the same session selected, or select the session at path keep."""
        self.loaded_with = self.list_settings()
        path = keep or (self.sessions[self.selected]["path"] if self.sessions else None)
        self.folders, every, shown = self.load_sessions(self.show_done, self.sort_order)
        self.every = with_calls(every)
        by_path = {session["path"]: session for session in self.every}
        self.sessions = [by_path[session["path"]] for session in shown if self.matches(session)]
        self.quiet = quiet_times(self.finder, self.every, time.time())
        self.tools = {}
        paths = [session["path"] for session in self.sessions]
        self.selected = paths.index(path) if path in paths else min(self.selected, max(len(paths) - 1, 0))

    def quiet_of(self, session):
        return self.quiet.get(session["path"], {})

    def fold_of(self, session):
        return FOLDS[self.folds.get(session["path"], FOLDS.index("turn"))]

    def fold_mark(self, session):
        """Return ▸ for a folded tree, ▾ for an open tree, or a space for a session without a tree."""
        if not has_tree(session):
            return " "
        return "▸" if self.fold_of(session) == "folded" else "▾"

    def fold(self, step):
        """Fold the tree of the selected session one level (step -1), or unfold it one level (step 1)."""
        path = self.sessions[self.selected]["path"]
        level = FOLDS.index(self.fold_of(self.sessions[self.selected])) + step
        self.folds[path] = max(0, min(level, len(FOLDS) - 1))

    def tree_look(self, session, selected):
        return TreeLook(self.running_only, self.seen_time(session), self.quiet_of(session),
                        self.tools_of(session) if selected else {})

    def tools_of(self, session):
        """Return {call id: (tool name, argument, seconds)} for the running calls of the session. It reads the
        transcripts of this session once for each reload, and a file again only when its size or time changed."""
        if session["path"] not in self.tools:
            self.tools[session["path"]] = self.read_tools(session)
        return self.tools[session["path"]]

    def read_tools(self, session):
        now, found = time.time(), {}
        for call in (call for call in calls_of(session) if is_running(call)):
            path = self.finder.transcript(session.get("session_id", ""), call)
            tool = self.tool_cache.current_tool(path, now)
            found.update({call["id"]: tool} if tool else {})
        return found

    def shows_tools(self):
        """Say if the list shows a tool line: the selected session has one, and its tree is not folded."""
        if self.view != "list" or not self.sessions:
            return False
        session = self.sessions[self.selected]
        return self.fold_of(session) != "folded" and bool(self.tools_of(session))

    def stuck_count(self):
        return sum(is_stuck(seconds) for calls in self.quiet.values() for seconds in calls.values())

    def seen_time(self, session):
        return self.seen.seen_time(session["path"])

    def session_is_new(self, session):
        return bool(new_rows(session, self.seen_time(session)))

    def new_count(self):
        return sum(len(new_rows(session, self.seen_time(session))) for session in self.every)

    def mark_seen(self, session_path=None):
        """Mark one session, or all sessions, as seen now, and save. Only these keys write the file."""
        if session_path:
            self.seen.mark_session(session_path, time.time())
        else:
            self.seen.mark_all(time.time())
        self.seen.save()

    def agent_items(self):
        """Return the running agents that the search matches, longest run first."""
        found = [item for item in running_agents(self.every) if self.query.lower() in agent_text(item)]
        return [dict(item, quiet=self.quiet_of(item["session"]).get(item["call"]["id"])) for item in found]

    def agent_index(self, items):
        """Return the selected index in the agent items, kept inside the list when agents end."""
        return min(self.agent_selected, max(len(items) - 1, 0))

    def inbox_index(self, waiting):
        return min(self.inbox_selected, max(len(waiting) - 1, 0))

    def open_inbox_session(self):
        waiting = waiting_sessions(self.every)
        if waiting:
            self.jump_to(waiting[self.inbox_index(waiting)]["path"])

    def jump_to(self, session_path):
        """Show the list with the session selected. If the search, the filter, or a hidden done status
        hides the session, clear them and show the done sessions."""
        self.show("list")
        self.reload(session_path)
        if session_path not in [session["path"] for session in self.sessions]:
            self.query, self.status_filter, self.show_done = "", None, True
            self.reload(session_path)

    def matches(self, session):
        text = f"{session['title']} {session['name']} {session['goal']}".lower()
        return self.query.lower() in text and self.status_filter in (None, session["status"])

    def handle(self, key):
        """Change the state for one key. Return False to quit."""
        self.notice = ""
        if self.deleting:
            self.finish_delete(key)
        elif self.help:
            self.help = False
        elif self.typing:
            self.type_search(key)
        elif key == "?":
            self.help = True
        elif key == "q" and self.view in ("agents", "inbox", "digest"):
            return False
        elif key in ("q", "\x1b") and self.view != "list":
            self.show("list")
        elif key == "\x1b" and (self.query or self.status_filter):
            self.query, self.status_filter = "", None
        elif key in ("q", "\x1b"):
            return False
        elif key in STEPS:
            self.move(STEPS[key])
        elif key in FOLD_STEPS and self.view == "list" and self.sessions:
            self.fold(FOLD_STEPS[key])
        elif key in ("\n", "\r", curses.KEY_ENTER) and self.view == "agents":
            self.open_agent()
        elif key in ("\n", "\r", curses.KEY_ENTER) and self.view == "inbox":
            self.open_inbox_session()
        elif key in ("\n", "\r", curses.KEY_ENTER) and self.view == "digest":
            self.open_inbox_session()
        elif key in ("\n", "\r", curses.KEY_ENTER) and self.sessions and self.view != "detail":
            self.mark_seen(self.sessions[self.selected]["path"])
            self.show("detail")
        elif key == "m" and self.view in ("list", "digest"):
            self.mark_seen()
        elif key == "x" and self.view == "list" and self.sessions:
            self.ask_delete(self.sessions[self.selected])
        elif key == "g" and self.view in ("list", "agents"):
            self.show("list" if self.view == "agents" else "agents")
        elif key == "n" and self.view != "detail":
            self.show("list" if self.view == "inbox" else "inbox")
        elif key == "d" and self.view != "detail":
            self.show("list" if self.view == "digest" else "digest")
        elif self.view != "list" and key in ("t", "f", "a", "s") or self.view in ("detail", "inbox", "digest") and key == "/":
            pass  # A reload would change the list under the detail, and these keys do not act on the agents.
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

    def ask_delete(self, session):
        if session["status"] == "working":
            self.notice = f"{session['title']} is running: not deleted."
        else:
            self.deleting = session

    def finish_delete(self, key):
        """Delete the asked session only for y. The session files are the .md and the .log beside it."""
        session, self.deleting = self.deleting, None
        if key != "y":
            return
        markdown = session["path"]
        files = [markdown, markdown.with_suffix(".log")]
        folders = {os.path.realpath(folder) for folder in self.folders}
        if any(os.path.dirname(os.path.realpath(file)) not in folders for file in files):
            self.notice = f"{session['title']} is outside the sessions folder: not deleted."
            return
        for file in files:
            try:
                os.remove(os.path.realpath(file))
            except FileNotFoundError:
                pass  # An orphan row has no log, or a hook already removed a file.
        self.seen.save()  # It drops the entries of files that no longer exist.
        self.reload()

    def show(self, view):
        if "agents" in (self.view, view):
            self.query = ""  # The search of one view must not filter the other.
        self.view, self.tab, self.first = view, "summary", 0

    def open_agent(self):
        items = self.agent_items()
        if items:
            self.jump_to(items[self.agent_index(items)]["session"]["path"])

    def move(self, step):
        if self.view == "detail":
            self.first = max(self.first + step, 0)
        elif self.view == "inbox":
            waiting = waiting_sessions(self.every)
            self.inbox_selected = max(0, min(self.inbox_index(waiting) + step, len(waiting) - 1))
        elif self.view == "agents":
            items = self.agent_items()
            self.agent_selected = max(0, min(self.agent_index(items) + step, len(items) - 1))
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
            self.selected = self.agent_selected = 0


def make_style():
    """Return a function that turns a style such as "bold yellow" into a curses attribute."""
    pairs = {}
    orange = ORANGE_256 if curses.has_colors() and curses.COLORS >= 256 else curses.COLOR_YELLOW
    colors = dict(COLORS, orange=orange)

    def style(name):
        words = name.split()
        attribute = (curses.A_BOLD if "bold" in words else 0) | (curses.A_DIM if "dim" in words else 0)
        foreground = next((colors[word] for word in words if word in colors), -1)
        background = next((colors[word[3:]] for word in words if word.startswith("on_")), -1)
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


def read_keys(window):
    """Return the keys of the user: wait REFRESH_MS for the first key, then take the keys that already wait.
    So a burst of keys, for example a held j, gives one draw and not one draw for each key."""
    keys = []
    window.timeout(REFRESH_MS)
    while True:
        try:
            keys.append(window.get_wch())
        except curses.error:
            return keys  # No more keys, or no key before the timeout: draw again.
        window.timeout(0)


def run(window):
    if curses.has_colors():
        curses.use_default_colors()
    try:
        curses.curs_set(0)
    except curses.error:
        pass  # Some terminals cannot hide the cursor.
    style, app, lines, loaded = make_style(), App(seen=SeenState(SEEN_FILE, time.time())), [], 0.0
    while True:
        height, width = window.getmaxyx()
        try:
            # Read the files only each REFRESH_MS, or when a key changed the list: a key that moves only draws.
            if time.monotonic() - loaded >= REFRESH_MS / 1000 or app.list_settings() != app.loaded_with:
                app.reload()
                loaded = time.monotonic()
            lines, app.first = compose(build_screen(app, width, height), height, app.first)
        except (IndexError, ValueError):
            pass  # A file in the middle of a write: keep the last good screen.
        paint(window, lines, style)
        if not all(app.handle(key) for key in read_keys(window)):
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
