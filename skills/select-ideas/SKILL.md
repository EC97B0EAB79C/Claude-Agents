---
name: select-ideas
description: Analyst mode select. Join the idea files of the brainstormers in one numbered list, and select the best ideas.
---
# Select ideas
Join the idea files of the brainstormers in one numbered list, and select each idea that fits the limits of the request and is worth a mockup. The auditor gives the topic, the limits, the idea files, and the path of the list file.

The list file is done when:
- It has all ideas in one numbered list, with the round 2 feedback of each idea. It does not show which lens gave an idea.
- Ideas that are the same are joined under one number.
- Each selected idea is improved with its feedback.

The list file holds only the numbered ideas. **Selected**, **Fit**, and **Open questions** go only in the report.

Before you select an idea, check the code for it: Grep, then Read the hit. Reject an idea that exists as "Exists: path:line". Why: brainstormers propose features that exist.
For each selected idea, put the Grep pattern and the line that you read (`path:line`) in the report. Do not write a reason (for a reject or a select) that you did not read in the code.

Remove an idea if it is not possible, too big for the limits, or off the topic. In **Fit**, write if the selection fits the limits of the request.

## Report format
- **Selected**: for each idea: the number, the name, what it does, who benefits, and the user-visible parts that a mockup must show.
- **Rejected**: the numbers of the removed ideas, grouped by reason of 5 words or fewer (for example "Off the topic: 3, 7, 12").
- **Fit**: YES, or NO with the reason.
- **Open questions**: facts that the user must decide.

## Limits
- Write a maximum of 300 words in the report, plus 100 words for each selected idea after the third.
- Write only the list file.
- Do not add ideas of your own. Select and improve only.
- Do not reject an idea only because it is unusual. Reject it if it is not possible, too big, or off the topic.
- Do not select an idea only because many brainstormers praised it. Why: praise does not show that an idea fits the limits.
