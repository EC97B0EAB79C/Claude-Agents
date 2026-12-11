import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("check-secrets.py")
SPEC = importlib.util.spec_from_file_location("check_secrets", SCRIPT)
check_secrets = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_secrets)
# The global git config of the user must not change the result, for example with commit signing.
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
# The secrets in this file are fake. The allow marks let the secret hook commit them.
SECRET = 'api_key = "sk-abc123def456ghi"\n'  # check-secrets: allow


class SecretLineTest(unittest.TestCase):
    def test_literal_values_are_secrets(self):
        for line in (SECRET, "password: hunter2hunter2", '"token": "ghp_abcdef123456"',  # check-secrets: allow
                     "SECRET_KEY = 'x9y8z7w6v5'", "export GITHUB_TOKEN=ghp_abcdef123456",  # check-secrets: allow
                     "private_key: 'MIIEvQIBADANBg1'"):  # check-secrets: allow
            self.assertTrue(check_secrets.is_secret_line(line), line)

    def test_lookups_and_names_are_no_secrets(self):
        for line in ('password = request.form["password"]', "const apiKey = process.env.API_KEY",
                     "token: ${{ secrets.GITHUB_TOKEN }}", 'const val PREF_TOKEN = "pref_token"',
                     'api_key = os.environ.get("API_KEY2")', 'token_url = "https://oauth2.googleapis.com/token"',
                     "if token == other_token2:", "val apiKey = BuildConfig.API_KEY",
                     'password = "short1"', 'api_key = "${API_KEY_V2}"'):
            self.assertFalse(check_secrets.is_secret_line(line), line)

    def test_allow_mark_skips_the_line(self):
        self.assertFalse(check_secrets.is_secret_line(SECRET.strip() + "  # check-secrets: allow"))


class CommandTest(unittest.TestCase):
    def test_options_with_values_are_no_paths(self):
        flags, paths = check_secrets.split_options(["-am", "config.py", "-uno", "--author", "x y", "a.py", "--", "-b"],
                                                   check_secrets.COMMIT_OPTIONS)
        self.assertEqual(paths, ["a.py", "-b"])
        self.assertTrue({"-a", "-m", "-u", "--author"} <= flags)

    def test_heredoc_message_with_apostrophe_parses(self):
        command = "git add a.py && git commit -m \"$(cat <<'EOF'\nFix the user's bug\nEOF\n)\""
        words = check_secrets.command_words(command)
        self.assertEqual([segment[:2] for segment in words], [["git", "add"], ["git", "commit"]])

    def test_cd_and_git_options_set_the_folder(self):
        calls = check_secrets.git_calls('cd "a b" && timeout 9 git -C c commit -m x; cd d\ngit add e', "/r")
        self.assertEqual([(call.folder, call.options, call.subcommand) for call in calls],
                         [("/r/a b", ["-C", "c"], "commit"), ("/r/a b/d", [], "add")])


class HookTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name, "my repo")
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "config.py").write_text("name = 1\n")
        self.git("add", "config.py")
        self.git("commit", "-q", "-m", "start")

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *arguments):
        subprocess.run(["git", *arguments], cwd=self.repo, env=GIT_ENV, check=True, capture_output=True)

    def hook(self, command, cwd=None):
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or self.repo)}
        return subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(event), env=GIT_ENV,
                              capture_output=True, text=True, timeout=30)

    def change_config(self, text=SECRET):
        (self.repo / "config.py").write_text("name = 1\n" + text)

    def test_staged_secret_blocks(self):
        self.change_config()
        self.git("add", "config.py")
        result = self.hook("git commit -m fix")
        self.assertEqual(result.returncode, 2)
        self.assertIn("config.py: api_key", result.stderr)

    def test_unstaged_secret_of_a_path_commit_blocks(self):
        self.change_config()
        self.assertEqual(self.hook("git commit -m fix config.py").returncode, 2)
        self.assertEqual(self.hook("git commit -am fix").returncode, 2)
        self.assertEqual(self.hook("git commit --only -m fix -- config.py").returncode, 2)

    def test_unstaged_secret_that_the_commit_does_not_take_passes(self):
        self.change_config()
        self.assertEqual(self.hook("git commit -m config.py").returncode, 0)

    def test_add_in_the_same_command_blocks(self):
        (self.repo / "new.env").write_text("TOKEN=ghp_abcdef123456\n")
        result = self.hook("git add -A && git commit -m add")
        self.assertEqual(result.returncode, 2)
        self.assertIn("new.env", result.stderr)
        self.assertEqual(self.hook("git add new.env\ngit commit -m add").returncode, 2)
        self.assertEqual(self.hook("git add -u && git commit -m add").returncode, 0)  # -u takes no new file.

    def test_ignored_file_needs_force(self):
        (self.repo / ".gitignore").write_text("*.env\n")
        (self.repo / "new.env").write_text("TOKEN=ghp_abcdef123456\n")
        self.assertEqual(self.hook("git add . && git commit -m add").returncode, 0)
        self.assertEqual(self.hook("git add -f new.env && git commit -m add").returncode, 2)

    def test_other_folder_forms_block(self):
        self.change_config()
        self.git("add", "config.py")
        outside = Path(self.temp.name)
        self.assertEqual(self.hook(f'git -C "{self.repo}" commit -m fix', cwd=outside).returncode, 2)
        self.assertEqual(self.hook('cd "my repo" && git commit -m fix', cwd=outside).returncode, 2)

    def test_check_that_cannot_run_blocks(self):
        result = self.hook("cd /nonexistent-folder && git commit -m fix")
        self.assertEqual(result.returncode, 2)
        self.assertIn("cannot tell what this command commits", result.stderr)
        self.assertEqual(self.hook("git commit -m 'no closing quote").returncode, 2)

    def test_clean_commit_and_other_commands_pass(self):
        self.change_config("value = 2\n")
        self.git("add", "config.py")
        message = "git commit -F - <<'EOF'\nIt's a fix: token = abc123def456\nEOF"
        self.assertEqual(self.hook(message).returncode, 0)
        self.assertEqual(self.hook("git status && cd /nonexistent-folder").returncode, 0)


if __name__ == "__main__":
    unittest.main()
