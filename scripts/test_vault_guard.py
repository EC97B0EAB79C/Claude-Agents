import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("vault-guard.py")
SPEC = importlib.util.spec_from_file_location("vault_guard", SCRIPT)
vault_guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vault_guard)


class VaultGuardTest(unittest.TestCase):
    """A master vault with Daily and Work, a project, and ../vault with links to the master folders, as
    link-vault.sh makes them."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.master, self.project, self.vault = root / "master", root / "project", root / "vault"
        for folder in (self.master / "Daily", self.master / "Work", self.project, self.vault):
            folder.mkdir(parents=True)
        for name in ("Daily", "Work"):
            (self.vault / name).symlink_to(self.master / name)

    def tearDown(self):
        self.temp.cleanup()

    def blocked(self, session_folder, target, environment=None):
        event = {"cwd": str(session_folder), "tool_input": {"file_path": str(target)}}
        return vault_guard.is_blocked(event, {"CLAUDE_PROJECT_DIR": str(session_folder), **(environment or {})})

    def test_project_session_cannot_change_daily(self):
        for target in (self.vault / "Daily" / "2026-12-15.md", self.master / "Daily" / "new.md", "../vault/Daily/a.md"):
            self.assertTrue(self.blocked(self.project, target), target)

    def test_project_session_can_change_other_files(self):
        for target in (self.vault / "Work" / "task.md", self.project / "Daily" / "a.md", self.project / "main.py"):
            self.assertFalse(self.blocked(self.project, target), target)

    def test_vault_session_can_change_daily(self):
        target = self.master / "Daily" / "2026-12-15.md"
        self.assertFalse(self.blocked(self.vault, target))
        self.assertFalse(self.blocked(self.master / "Work", target, {"VAULT_DIR": str(self.vault)}))
        self.assertFalse(self.blocked(self.master, target))  # The master holds the target of the Daily link.

    def test_global_vault_dir_guards_other_projects(self):
        other = Path(self.temp.name) / "deep" / "other"
        other.mkdir(parents=True)
        self.assertTrue(self.blocked(other, self.vault / "Daily" / "a.md", {"VAULT_DIR": str(self.vault)}))

    def test_notebook_path_and_no_path(self):
        event = {"cwd": str(self.project), "tool_input": {"notebook_path": str(self.vault / "Daily" / "a.ipynb")}}
        self.assertTrue(vault_guard.is_blocked(event, {}))
        self.assertFalse(vault_guard.is_blocked({"cwd": str(self.project), "tool_input": {}}, {}))

    def test_hook_exit_code_and_message(self):
        event = {"cwd": str(self.project), "tool_input": {"file_path": str(self.vault / "Daily" / "a.md")}}
        result = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(event), capture_output=True,
                                text=True, env={"CLAUDE_PROJECT_DIR": str(self.project)})
        self.assertEqual(result.returncode, 2)
        self.assertIn("read only in this session", result.stderr)


if __name__ == "__main__":
    unittest.main()
