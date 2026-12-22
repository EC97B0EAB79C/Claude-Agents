---
name: idea-flow
description: The auditor steps for open requests. Quick ideas for one screen or feature. Idea flow for a larger topic - one idea round (two if needed), select ideas, show them, make mockups, and get approval.
---
# Quick ideas
For an open request about one screen or one feature.
1. Send one brainstormer (`deep`) with the topic, the files, and the limits. Ask for 5 ideas or fewer. For ideas from similar products, use `web`, unless the topic has private data.
2. Ask the user which ideas to keep, and if they want mockups. For mockups, do steps 7 to 9 of the Idea flow.

# Idea flow
Do these steps in order. Use the limits of the auditor. The ideas stay in files in `.claude/context/`. You see only the paths, the counts, and the selection.

## Steps
1. Send the researcher for the facts of the topic. Tell it to write them to `.claude/context/ideas-<topic>-facts.md`. The file lists each user action that exists in the topic area, with `path:line` (row controls, long-press and swipe actions, menu items, snackbar actions, shortcuts, widgets), and says what each `path:line` points to (for example "class at", "layout at"). The file also lists each total, sum, subtitle, and chronometer that a screen shows, and each rule that copies data (for example tags or billable on start or resume). Why: brainstormers propose a feature that exists, if the file lists only screens and settings.
2. Round 1: send one brainstormer for each lens at the same time. Give each the topic, the limits, the lens, the facts file, and its idea file `.claude/context/ideas-<topic>-<lens>.md`.

   | Lens | Model | Effort |
   |---|---|---|
   | fast | haiku | low |
   | deep | sonnet | medium |
   | web | sonnet | low |
   | contrarian | sonnet | low |

   - If the user asks for no internet access, or the topic has private data, do not send the web lens.
   - For a large topic, send more than one web lens, each with a different part of the topic. Without the web lens, do this with the deep lens.
3. Send the analyst (`select`) with the idea files, the limits, and the list file `.claude/context/ideas-<topic>.md`. For a large topic, use opus.
4. Do round 2 only if the analyst selects fewer than 3 ideas, or the user asks for many ideas:
   - Send the same brainstormers at the same time, with the list file. Each one adds feedback and new ideas to its idea file.
   - Send the analyst (`select`) again.
5. If **Fit** is NO, send the analyst back one time with the reason. If it is still NO, show the ideas and the problem to the user, and ask how to continue.
6. Show the user each selected idea in one line, and the open questions of the analyst. Ask for each idea: mockup or drop.
   - If the user drops all ideas, ask: another round, or stop. If the user stops, set Status to done.
7. Send one worker (model sonnet) for each idea that gets a mockup. The task: make a mockup of the idea.
   - If the project rules say where and how to make mockups, follow them. They can ask for a commit with a proposal.
   - If the project has no mockup rules, write the mockup in `.claude/mockups/` of the session folder. Do not commit it. Name the session folder as the **Repository**, because workers run all commands in the Repository of the task.
   - Choose the form from the project: a page for a web app, a screen for a mobile app, sample output for a command-line tool, sample requests and replies for an API. If the project has no user-visible part, use a short text description.
   - Give each mockup worker its own file names, so that two workers never write the same file.
   - Write "Checks: none (do not run the build or the tests)" in the mockup task. The worker checks the mockup itself, for example it opens each image.
8. Show the user each idea name and its mockup path. Ask for each idea: approve, change, or drop.
9. For a change, send the user's words to the same mockup worker with SendMessage. Then ask again (step 8).
   - A change can ask for variants, for example "show 3 places for the icon".
   - Write each round in Decisions of the session file.
10. If the project rules want mockups in a commit, commit the mockups of the approved ideas now, before the code.
    - Then continue with step 1 of the auditor Loop. The analyst (`design`) uses model opus. Give it each approved idea and its mockup path.
