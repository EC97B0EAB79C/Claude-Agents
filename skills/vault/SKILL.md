---
name: vault
description: Rules for work on the Obsidian vault in `../vault/`. Load it before you read, search, write, or organize vault notes.
---
# Vault
This project gives you access to my Obsidian vault. Use these rules for all work on the vault.

The vault folder is `../vault`. If the variable `VAULT_DIR` is set, use it in place of `../vault` in all paths. `<claude-dir>` is `.claude` in a project, or `~/.claude` for a global install.

## Setup

Run `<claude-dir>/scripts/link-vault.sh [--create] MASTER_VAULT [FOLDER...]` from the project root. The default folders are `Daily Work template`. The script does these tasks:

- It links the folders into `../vault/`, and links the vault folder `Agent` as `../vault/Agent`.
- It writes `../vault/.gitignore`, so git ignores all notes.
- It adds the vault paths to `additionalDirectories` and the deny rules for Daily and template to `settings.json`.

The option `--create` makes missing folders in the master vault.

## Layout

| Path | Content | Access |
|------|---------|--------|
| `../vault/Daily` | Daily notes and work timer entries | Read only |
| `../vault/Work/task` | One note for each task. Name: `{start-date} name`. Sections: Task, Progress, Details | Read and write |
| `../vault/Work/issues` | Memos about issues | Read and write |
| `../vault/Work/knowledge` | Knowledge base. It has the folders `setup` and `tool` | Read and write |
| `../vault/template` | Note templates | Read only |
| `../vault/Agent` | Index, reports, and guide. It is a folder of the vault, so it syncs with the vault | Read and write |

The link script adds deny rules for Daily and template to `settings.json`. A symbolic link does not stop writes.

## Start of each session

1. Read `../vault/Agent/vault-guide.md`.
2. If it is missing, run the `vault-manager` agent with the subcommand `first-run`.

## Find notes

Do not read the whole vault. Use the index and search tools. Do this before you ask me a question.

1. Read `../vault/Agent/index.md`. It has one line for each note.
2. Search with `rg -L --no-ignore` for a keyword. The file `../vault/.gitignore` hides all notes from a plain `rg`. Open only the notes that match.
3. To list tags, run `<claude-dir>/scripts/list-tags.sh ../vault`. It reads inline tags and frontmatter tags. Do not store the list in a file.
4. Use only tags that already exist. If you need a new tag, ask me.

## Write notes

Write a note without being asked in these cases:

- You finish a task step. Add it to Progress of the task note.
- You solve an issue. Write it in `../vault/Work/issues`.
- You learn a fact that I will need again. Write it in `../vault/Work/knowledge`.

Rules for automatic notes:

- Search for an existing note first. Update it. Do not make a copy.
- Do not write small facts or facts that you are not sure of.
- Never write a secret in a note. Secrets are keys, passwords, and tokens.
- After you write, tell me the note path in one line.

Rules for all notes:

- Keep the sections Task, Progress, and Details in each task note.
- When you add to Progress, add a wikilink to the daily note of that day. Example: `[[2026-06-17]]`.
- Link only to notes that exist. Check with `rg -L --no-ignore` before you write a link.
- If a concept has no note, write the link and add it to `../vault/Agent/forward-references.md`.

## Outdated notes

Many notes, for example tool notes, are old. Update them.

- Use the tools in the project repository to check facts. Do not guess.
- Record each update in `../vault/Agent/update-log.md`.
- Do not delete notes. Ask before you merge or move notes.

## Vault manager agent

The `vault-manager` agent runs these subcommands:

- `first-run`: learn the vault, write `../vault/Agent/vault-guide.md`, then run `organize`.
- `organize`: fix structure, update outdated notes, and build `../vault/Agent/index.md`.
- `lint`: find faults and write `../vault/Agent/lint-report.md`. Run it each week.
- `ask`: answer a question from the notes. It changes no note.
- `note`: write or update a note from a task result, a solved issue, or a fact.

If you are not sure, ask me. Do not guess a tag, a link, or a path.
