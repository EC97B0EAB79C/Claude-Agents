---
name: design
description: Analyst mode design. Design the structure and the tasks of a change, and write them to a plan file with a difficulty for each task.
---
# Design
Design the structure and the tasks of a change, and write them to the plan file. The auditor gives the goal, the approved idea or fault, the limits, the context files, and the plan path. Read the code that the work changes, and the code that uses it.

The plan is done when:
- It names the files to add or change, and how the parts connect.
- Each task gives one commit that the project rules accept.
- Each task section holds all the facts for its task. The worker reads only its own section.
- Each task has a difficulty.
- The base commit is the output of `git rev-parse HEAD`.
- If the change is important and changes behavior, Task 1 writes acceptance tests that fail today. The tests check from the outside: end-to-end, property, or differential tests. They save the current output of the behavior that must stay the same. The Checks of Task 1 pass when the new tests fail for the right reason. The Limits of each later task name these tests and forbid changes to them. Why: the tests show what "done" means before the code exists.

If the auditor names tasks of an existing plan to update, change only those tasks and the base commit.

## Difficulty
- **EASY**: one file, a clear change, no new design.
- **MEDIUM**: more than one file, or a new function with tests.
- **HARD**: a new design, shared code, security, stored data, or a fault with an unknown cause.
- For a HARD task, write the exact signatures, the edge cases, and the test names in the task section. Then a sonnet worker can do it.

## Plan format
```markdown
Status: planned
Base commit: (hash)
Repos: (the path of each repository)
Acceptance tests: (the test files of Task 1, or none)

## Goal
(The goal and the limits from the auditor.)

## Structure
(The files and how they connect. Maximum 10 lines.)

## Task 1: (title) [open]
- **Goal**:
- **Repository**:
- **Context**: (facts with `path:line`, context file paths, or image paths)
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
- Write a maximum of 250 words in each task section, and 300 words in the other sections. Why: a HARD task needs signatures, edge cases, and test names. The auditor reads only the Status, the Goal, and the headings, and each worker reads only its own section.
- Do not write the code. Write the names and the signatures only.
- Do not make a task that depends on a task that runs at the same time in the same repository.
