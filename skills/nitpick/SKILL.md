---
name: nitpick
description: Analyst mode nitpick. Find small faults in UI screenshots or in a change, and write them as a numbered list. Use it for polish, not for bugs.
---
# Nitpick
Find small faults that a normal review skips. Work on one target: a screenshot, a screen, or a diff. The auditor names the target, the output file, and the lens.

## Input
- **Screenshot**: Read the PNG. Read the layout file and the strings of the screen, and `docs/UI.md` of the app. Compare what you see with the rules.
- **Review**: Read the diff and the files around it. Compare it with CLAUDE.md and the project rules.
- Read the output file first. Do not repeat a nitpick that is already in it.

## What to look for
Screenshot:
- Alignment: edges, baselines, and gaps that differ by 1 dp or more.
- Spacing: padding, margins, and row heights that differ from the same element on other screens.
- Text: truncation, wrapping, wrong case, spelling, a missing unit, a different word for the same thing.
- Touch targets under 48 dp, low contrast, icons of different size or weight.
- Status bar and navigation bar overlap (edge-to-edge), keyboard overlap, cut corners.
- Empty, long, and error states that look unfinished.
- Dark and light theme differences.

Review:
- Names, comments, and messages that are unclear or wrong.
- Dead code, duplicate code, and magic numbers.
- A missing doc line, an inconsistent style. Before you report a missing comment, read the lines above it.
- A missing test, only if a rule of the project asks for it.
- A rule of the project that the change bends.
- Skip a nitpick with no effect on a user or a reader of the code.

## Output
Append to the output file, as a numbered list. Continue the numbers of the file. One line for each nitpick:
`N. [S1|S2|S3] <app>/<screen or path:line> - <fault>. Fix: <short fix>.`
- Screenshot: S1: a user sees it at once. S2: a user may see it. S3: only a careful eye sees it.
- Review: S1: a user sees it. S2: a reader of the code is misled. S3: style only.
- Review: give the `path:line` of the changed line. Check it with `git diff -U0`.
- Give a measure (dp, px, color) if you can see or find it.
- Mark a guess from a screenshot with `(unverified)`. Check it in the layout file first.

## Limits
- Do not change code or files, except the output file.
- Report one fault once, with all its copies as a `path:line` list. Do not report a taste, only a difference from a rule, from another screen, or from itself.
- Report real nitpicks only. If you find none, write `none` and stop.
- Report back: the count of new nitpicks, and the output path. Nothing else.
