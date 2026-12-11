"""The time of the last look at each session. Only the viewer writes this file, and it holds times only."""
import json
import os
from pathlib import Path

import sessions

SEEN_FILE = Path.home() / ".claude" / "sessions-seen.json"
VERSION = 1


def session_key(session_path):
    return os.path.realpath(session_path)


def is_time(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class SeenState:
    def __init__(self, path, now):
        self.path = Path(path)
        self.all_seen = now  # A missing or bad file starts at now, so old sessions show no marks.
        self.sessions = {}
        self.load()

    def load(self):
        try:
            content = json.loads(self.path.read_text())
            all_seen = content["all"]
            seen = content["sessions"]
            if not is_time(all_seen) or not isinstance(seen, dict):
                return
        except (OSError, ValueError, KeyError, TypeError):
            return
        self.all_seen = all_seen
        self.sessions = {key: value for key, value in seen.items() if is_time(value)}

    def seen_time(self, session_path):
        return max(self.all_seen, self.sessions.get(session_key(session_path), 0))

    def mark_session(self, session_path, now):
        self.sessions[session_key(session_path)] = now

    def mark_all(self, now):
        self.all_seen = now
        self.sessions = {}

    def save(self):
        """Keep the state in memory if the write fails, so the viewer goes on."""
        self.sessions = {key: value for key, value in self.sessions.items() if os.path.exists(key)}
        content = {"version": VERSION, "all": self.all_seen, "sessions": self.sessions}
        try:
            sessions.write_atomic(self.path, json.dumps(content))
        except OSError:
            pass
