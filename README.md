# Claude-Agents

A set of Claude Code agents and skills. One main agent, the auditor, splits each request into steps. Specialist agents do each step. The auditor decides from their reports.

Clone this repository as the `.claude` folder of a project.

```mermaid
flowchart TD
    user(["User request"]) --> auditor["auditor<br/>chooses steps, decides"]

    subgraph understand ["Understand"]
        researcher["researcher<br/>facts"]
    end

    subgraph ideas ["Idea flow (open requests)"]
        brainstormers["brainstormer-fast, -high, -web<br/>and duke"]
        planner["planner<br/>selects ideas"]
        brainstormers --> planner
    end

    subgraph build ["Build"]
        architect["architect<br/>plan file"]
        worker["worker or worker-copilot<br/>code and documents"]
        reviewer["reviewer<br/>finds faults"]
        architect --> worker --> reviewer
    end

    clerk["clerk<br/>branch, checks, commits, progress file"]

    auditor --> researcher
    auditor --> ideas
    auditor --> architect
    auditor -.-> clerk
    auditor -.->|ask, note| vaultManager
    reviewer -->|faults| auditor
    researcher -->|facts| auditor
    build -.->|facts| researcher
    ideas -.->|facts| researcher
    planner -->|ideas| auditor

    skills["skills<br/>writing-style, coding-style,<br/>idea-flow, multi-repo-fault, vault"]
    skills -.-> auditor
    skills -.-> worker

    vaultManager["vault-manager<br/>first-run, organize, lint,<br/>ask, note"]
    vault[("Obsidian vault<br/>linked into ../vault/")]
    vaultManager <--> vault
```

## Nested subagents

All subagents except the clerk and vault-manager can send the researcher (haiku) for facts. They cannot send other agents. Each one gives the number of researcher calls in its report, and the auditor logs it.
In a subagent file, Claude Code ignores the list in `Agent(...)`, so `Agent(researcher)` lets the subagent send any agent. The rule in the body of each agent file is the only limit.

## Use

Start the auditor as the main agent:

```
claude --agent auditor
```

## Skills

| Skill | Use |
|---|---|
| `writing-style` | Rules for all text that a human reads. |
| `coding-style` | Rules for code. |
| `idea-flow` | Two idea rounds, then select ideas, mockups, and approval. |
| `multi-repo-fault` | Fix one repository first, then copy the fix to the others. |
| `vault` | Rules for work on the Obsidian vault. |

## Vault

The `vault-manager` agent keeps an Obsidian vault in order. It has five subcommands: `first-run`, `organize`, `lint`, `ask`, and `note`.

1. Run `.claude/scripts/link-vault.sh [--create] MASTER_VAULT` from the project root.
2. Ask `vault-manager` to run `first-run`.

The script links the vault folders into `../vault/`. To use another folder, for example in a global `~/.claude` install, set `VAULT_DIR` to an absolute path. It writes `../vault/.gitignore`, so git ignores all notes. It also adds the vault paths and the read-only rules to `settings.json`.

Two scripts help agents find notes without an LLM:

- `.claude/scripts/vault-index.py ../vault` runs once each day. It writes `Agent/index.md` with the index date and one line for each note, with the `summary:` from its frontmatter. Agents search the index with `rg` and do not read all of it. When an agent changes a summary, it appends a new line to the index. The daily run removes these lines. It also moves the entries of earlier days from `Agent/daily-log.md` to `Agent/update-log.md`, with one line for each date and note.
- `.claude/scripts/vault-outline.py NOTE` shows the H1 to H3 headings of a note with their lines. Agents read only the section that they need.
