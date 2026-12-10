#!/usr/bin/env python3
"""PreToolUse hook for Bash: stop a git commit that would add a line that looks like a secret.

The hook reads each git add and git commit of the command, in the folder that the cd commands and
git -C before it give. It checks what they put in the commit: the staged changes, and also the
changes in the working tree for commit -a, for the paths of a commit, and for the paths of a git add,
new files included. Exit code 2 blocks the command, and Claude Code shows the message on stderr to
the agent. If the hook cannot read the command or the diff, it blocks too: a check that fails must
not let a secret through. A line that holds ALLOW_MARK is not checked.
"""
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass

ALLOW_MARK = "check-secrets: allow"
# A secret name, then ":", "=", ":=" or "=>", then the value: a quoted string or one word.
SECRET_ASSIGNMENT = re.compile(r"""(api[_-]?key|secret|token|passw(or)?d|private[_-]?key)\w*["'`\]]?\s*(:=|=>|[:=])\s*"""
                               r"""(?P<value>"[^"\s]+"|'[^'\s]+'|`[^`\s]+`|[^\s"'`]+)""", re.I)
UNQUOTED_TOKEN = re.compile(r"^[\w+/=.~-]+$")  # Not a lookup such as request.form["x"], f(x) or ${{ x }}.
LOOKUP = re.compile(r"^(\$|process\.env|import\.meta\.env|os\.environ|os\.getenv|System\.getenv|ENV\b|env\.|secrets\.)", re.I)
MIN_SECRET_LENGTH = 8
SEPARATORS = set(";&|()\n")
# A here-document: its text is program input, not shell words, and an apostrophe in it would stop shlex.
HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(['\"]?)([\w.-]+)\1([^\n]*)\n.*?^[ \t]*\2[ \t]*$", re.S | re.M)
GIT_VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env")
WHOLE_TREE = ":/"  # The pathspec of all files of the repository, from any folder in it.
DIFF = ["diff", "-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/"]
GIT_TIMEOUT = 5  # Seconds for each git call. settings.json gives the hook 30 seconds.
MAX_FILE_BYTES = 1024 * 1024  # Of a new file, only this much is checked.
MAX_SHOWN_HITS = 10


class CheckFailed(Exception):
    """The hook cannot tell what the command commits."""


@dataclass(frozen=True)
class OptionSpec:
    """The options of a git subcommand that take a value, so that a value is not read as a path."""
    short_values: str  # Letters whose value is the rest of the word, else the next word.
    short_attached: str  # Letters whose optional value can only be the rest of the word.
    long_values: frozenset  # Long options whose value is after "=", else the next word.


COMMIT_OPTIONS = OptionSpec("mFCct", "uS", frozenset({
    "--message", "--file", "--reuse-message", "--reedit-message", "--fixup", "--squash", "--author", "--date",
    "--template", "--cleanup", "--trailer", "--pathspec-from-file"}))
ADD_OPTIONS = OptionSpec("", "", frozenset({"--chmod", "--pathspec-from-file"}))


@dataclass(frozen=True)
class GitCall:
    """One git add or git commit of the command."""
    folder: str  # The folder that the shell runs it in.
    options: list  # The git options before the subcommand, such as -C <folder>.
    subcommand: str
    arguments: list


def is_secret_line(line):
    return ALLOW_MARK not in line and any(is_secret_value(match["value"]) for match in SECRET_ASSIGNMENT.finditer(line))


def is_secret_value(value):
    """Say if the value of a secret name is a literal that looks like a key: at least 8 characters with a letter
    and a digit. A lookup, such as process.env.API_KEY or ${{ secrets.TOKEN }}, is no secret."""
    quoted = len(value) > 1 and value[0] in "\"'`"
    text = value[1:-1] if quoted else value.rstrip(",;")
    if not quoted and not UNQUOTED_TOKEN.match(text):
        return False
    return (len(text) >= MIN_SECRET_LENGTH and re.search(r"[A-Za-z]", text) is not None
            and re.search(r"\d", text) is not None and not LOOKUP.match(text) and "://" not in text)


def command_words(command):
    """Return the words of each simple command, split at ;, &&, ||, |, & and new lines."""
    lexer = shlex.shlex(HEREDOC.sub(lambda match: match[3], command), posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    segments = [[]]
    for word in lexer:
        if word and set(word) <= SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(word)
    return [words for words in segments if words]


def git_calls(command, cwd):
    """Return the git add and git commit calls of the command, in order."""
    folder, calls = cwd, []
    for words in command_words(command):
        if words[0] in ("cd", "pushd"):
            target = words[1] if len(words) > 1 else "~"
            folder = os.path.join(folder, os.path.expanduser(os.path.expandvars(target)))
            continue
        # The first word that is git, so that a wrapper such as timeout or env does not hide it.
        start = next((index for index, word in enumerate(words) if os.path.basename(word) == "git"), None)
        if start is not None:
            calls.append(git_call(words[start + 1:], folder))
    return [call for call in calls if call.subcommand in ("add", "commit")]


def git_call(words, folder):
    """Split the words after git into the git options, the subcommand, and its arguments."""
    index = 0
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in GIT_VALUE_OPTIONS else 1
    subcommand = words[index] if index < len(words) else ""
    return GitCall(folder, words[:index], subcommand, words[index + 1:])


def split_options(arguments, spec):
    """Return the option names and the pathspecs of the arguments of a git subcommand."""
    flags, paths, index = set(), [], 0
    while index < len(arguments):
        word, index = arguments[index], index + 1
        if word == "--":
            return flags, paths + arguments[index:]
        if word.startswith("--"):
            name = word.partition("=")[0]
            flags.add(name)
            index += int(name in spec.long_values and "=" not in word)
        elif word.startswith("-") and word != "-":
            index += short_options(word[1:], spec, flags)
        else:
            paths.append(word)
    return flags, paths


def short_options(letters, spec, flags):
    """Add the options of a word such as -am to flags. Return 1 if the next word is the value of an option."""
    for position, letter in enumerate(letters):
        flags.add("-" + letter)
        if letter in spec.short_attached:
            return 0
        if letter in spec.short_values:
            return 0 if letters[position + 1:] else 1
    return 0


def run_git(call, arguments):
    """Return the output of git, run in the folder and with the git options of the call."""
    try:
        result = subprocess.run(["git", *call.options, *arguments], cwd=call.folder, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        raise CheckFailed(f"git {arguments[0]} in {call.folder}: {error}") from error
    if result.returncode != 0:
        raise CheckFailed(result.stderr.strip() or f"git {arguments[0]} ended with exit code {result.returncode}")
    return result.stdout


def diff_lines(diff):
    """Return (file, line) for each added line of a git diff."""
    file, in_hunk, found = "", False, []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif not in_hunk and line.startswith("+++ "):
            file = line[4:].removeprefix("b/")
        elif in_hunk and line.startswith("+"):
            found.append((file, line[1:]))
    return found


def commit_lines(call):
    """Return the added lines that the commit takes: the staged changes, and for -a or paths the working tree."""
    flags, paths = split_options(call.arguments, COMMIT_OPTIONS)
    if "--pathspec-from-file" in flags:
        paths = [WHOLE_TREE]
    lines = diff_lines(run_git(call, DIFF + ["--cached"]))
    if flags & {"-a", "--all"}:
        lines += diff_lines(run_git(call, DIFF))
    elif paths:
        lines += diff_lines(run_git(call, DIFF + ["--", *paths]))
    return lines


def add_lines(call):
    """Return the added lines that git add stages: the changed files, and the new files unless -u."""
    flags, paths = split_options(call.arguments, ADD_OPTIONS)
    if "--pathspec-from-file" in flags or (not paths and flags & {"-A", "--all", "-u", "--update"}):
        paths = [WHOLE_TREE]
    if not paths:
        return []
    lines = diff_lines(run_git(call, DIFF + ["--", *paths]))
    if not flags & {"-u", "--update"}:
        lines += new_file_lines(call, paths, forced=bool(flags & {"-f", "--force"}))
    return lines


def new_file_lines(call, paths, forced):
    """Return (file, line) for each line of the untracked files that git add stages. With -f, also ignored files."""
    listing = ["ls-files", "-z", "--others", "--full-name"] + ([] if forced else ["--exclude-standard"])
    names = [name for name in run_git(call, listing + ["--", *paths]).split("\0") if name]
    if not names:
        return []
    top = run_git(call, ["rev-parse", "--show-toplevel"]).strip()
    return [(name, line) for name in names for line in file_lines(os.path.join(top, name))]


def file_lines(path):
    """Return the lines of the start of a text file. A binary file and a folder have no lines to check."""
    try:
        with open(path, "rb") as file:
            start = file.read(MAX_FILE_BYTES)
    except IsADirectoryError:
        return []  # A git repository inside the work tree: git add stages a link, not its files.
    if b"\0" in start[:8000]:
        return []
    return start.decode("utf-8", "replace").splitlines()


def secret_hits(command, cwd):
    """Return (file, line) for each line that looks like a secret and that the commit of the command takes."""
    calls = git_calls(command, cwd)
    commits = [index for index, call in enumerate(calls) if call.subcommand == "commit"]
    if not commits:
        return []
    lines = []
    for call in calls[:commits[-1] + 1]:
        lines += commit_lines(call) if call.subcommand == "commit" else add_lines(call)
    return list(dict.fromkeys(hit for hit in lines if is_secret_line(hit[1])))


def stop(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def main():
    event = json.load(sys.stdin)
    command = (event.get("tool_input") or {}).get("command", "")
    if "commit" not in command:
        return
    try:
        hits = secret_hits(command, event.get("cwd") or os.getcwd())
    except Exception as error:  # Any fault: block, because an unchecked commit can hold a secret.
        stop(f"Commit stopped: the secret check cannot tell what this command commits ({error}).\n"
             "Run each cd and git init in its own command first, then run the git commit again.")
    if hits:
        stop("\n".join(["Commit stopped: these added lines look like secrets."]
                       + [f"  {file}: {line.strip()[:200]}" for file, line in hits[:MAX_SHOWN_HITS]]
                       + ["Remove the secrets, or ask the user. If the user says that a line is no secret,",
                          f'add a comment with "{ALLOW_MARK}" to that line.']))


if __name__ == "__main__":
    main()
