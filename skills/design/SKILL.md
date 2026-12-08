---
name: design
description: Analyst mode design. Design the structure and the tasks of a change, and write them to a plan file with a difficulty for each task.
---
# Design

## Procedure
1. Read the goal, the approved idea or fault, the limits, the context files, and the plan path.
2. Read the code that the work changes, and the code that uses it. Send the researcher for large searches.
3. Design the structure: which files to add or change, and how the parts connect.
4. Divide the work into tasks. Each task must give one commit that the project rules accept.
5. Give each task a difficulty.
6. Get the base commit with `git rev-parse HEAD`. Write the plan file in the plan format.
7. Report in the report format.

If the auditor names tasks of an existing plan to update, change only those tasks and the base commit.

## Difficulty
- **EASY**: one file, a clear change, no new design.
- **MEDIUM**: more than one file, or a new function with tests.
- **HARD**: a new design, shared code, security, stored data, or a fault with an unknown cause.
- For a HARD task, write the exact signatures, the edge cases, and the test names in the task section. Then a sonnet worker can do it.

## Plan format
Each task section is a full task for a worker. The worker reads only its own section, so put all the facts for the task in it.

```markdown
Status: planned
Base commit: (hash)
Repos: (the path of each repository)

## Goal
(The goal and the limits from the auditor.)

## Structure
(The files and how they connect. Maximum 10 lines.)

## Task 1: (title) [open]
- **Goal**:
- **Repository**:
- **Context**: (facts with `path:line`, or context file paths)
- **Files**:
- **Limits**:
- **Docs**: (or "none")
- **Checks**: (the formatter, the linter, and one test class from `.claude/project.md`. Not the full tests.)
- **Done condition**:
- **Difficulty**: EASY, MEDIUM, or HARD
- **Depends on**: (task numbers, or none)

## Risks
(What can go wrong, and the tasks that touch it.)
```

## Report format
- **Plan**: the path of the plan file.
- **Tasks**: one line for each task: the number, the title, the difficulty, and the tasks that must come first.
- **ESCALATE**: write this word only if the work is too hard for you.

## Limits
- Write a maximum of 1200 words in the plan file.
- Do not write the code. Write the names and the signatures only.
- Do not make a task that depends on a task that runs at the same time in the same repository.
