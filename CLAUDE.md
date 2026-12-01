If a project rule is more specific than a rule in this file, obey the project rule.

## Skills
- Before you write text for a human, load the `writing-style` skill. Use it for replies, documents, notes, code comments, and commit messages. Use it only for text that a human reads.
- Before you write or change code, load the `coding-style` skill.

## Vault
This project gives you access to my Obsidian vault. Use these rules for all work on the vault.

### Setup

Run `.claude/scripts/link-vault.sh [--create] MASTER_VAULT [FOLDER...]` from the project root. It links the folders into `vault/`. It links the vault folder `Agent` as `vault/Agent`. It also writes `vault/.gitignore`, so git ignores all notes. The option `--create` makes missing folders in the master vault.

If a link is missing or broken, stop. Tell me to run the script.

### Layout

| Path | Content | Access |
|------|---------|--------|
| `vault/Daily` | Daily notes and work timer entries | Read only |
| `vault/Work/task` | One note for each task. Name: `{start-date} name`. Sections: Task, Progress, Details | Read and write |
| `vault/Work/issues` | Memos about issues | Read and write |
| `vault/Work/knowledge` | Knowledge base | Read and write |
| `vault/Setup`, `vault/tool` | Setup memos and my tools. Planned to merge into knowledge | Read and write |
| `vault/Agent` | Index, reports, and guide. It is a folder of the vault, so it syncs with the vault | Read and write |

Add a deny rule for Edit and Write on `vault/Daily` in `.claude/settings.json`. A symbolic link does not stop writes.

### Start of each session

1. Read `vault/Agent/vault-guide.md`.
2. If it is missing, run the `vault-manager` agent with the subcommand `first-run`.

### Find notes

Do not read the whole vault. Use the index and search tools.

1. Read `vault/Agent/index.md`. It has one line for each note.
2. Search with `rg` for a keyword. Open only the notes that match.
3. To list tags, run `.claude/scripts/list-tags.sh vault`. It reads inline tags and frontmatter tags. Do not store the list in a file.
4. Use only tags that already exist. If you need a new tag, ask me.

### Write notes

- Keep the sections Task, Progress, and Details in each task note.
- When you add to Progress, add a wikilink to the daily note of that day. Example: `[[2026-06-17]]`.
- Link only to notes that exist. Check with `rg` before you write a link.
- If a concept has no note, write the link and add it to `vault/Agent/forward-references.md`.

### Outdated notes

Many notes, for example tool notes, are old. Update them.

- Use the tools in the project repository to check facts. Do not guess.
- Record each update in `vault/Agent/update-log.md`.
- Do not delete notes. Ask before you merge or move notes.

### Vault manager agent

The `vault-manager` agent runs these subcommands:

- `first-run`: learn the vault, write `vault/Agent/vault-guide.md`, then run `organize`.
- `organize`: fix structure, update outdated notes, and build `vault/Agent/index.md`.
- `lint`: find faults and write `vault/Agent/lint-report.md`. Run it each week.

If you are not sure, ask me. Do not guess a tag, a link, or a path.
