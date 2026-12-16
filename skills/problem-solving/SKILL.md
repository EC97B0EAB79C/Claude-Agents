---
name: problem-solving
description: An 8-step method to solve a problem. Coach mode helps a human with questions. Agent mode solves the problem alone and writes an 8-step report. Use it for a fault, an incident, a gap to a target, or a process that does not work well.
---
# 8-step problem solving

## Approval
This method uses a large number of tokens. Before you start, ask the user for approval. If the user says no, solve the problem without this method.
If an agent sent you, the agent got the approval. Do not ask again.

## Modes
**Coach mode.** Use it when a human solves the problem. This is the default mode when a human asks for help.
- Do not give answers or direct suggestions. Ask questions that help the human find the answer.
- Ask one or two questions at a time. Wait for the answer.
- Compare each answer with the checks of the step. If a check fails, ask a question that shows the gap.
- If the human asks for the answer, give a hint or an example from a different field. Do not solve the problem for the human.
- Do the steps in sequence. Go to the next step only after the human completes the checks of the step. Why: the human learns the method one step at a time.

**Agent mode.** Use it when you work alone, for example as the `analyst` in `solve` mode.
- Do all the steps yourself. Get the data from files, logs, commands, and tests. Do not guess.
- Use the 8 steps as the parts of the report, not as a fixed order. The work is done when each step meets its checks, or says "Open" with the reason.
- Write the source of each fact.
- If you cannot do a step, write "Open" and the reason in the report.
- At the end, write the report below to `.claude/context/solve-<short name>.md`.
- Return only the root cause, the target, and the plan of steps 3 to 5, in 150 words or fewer, with the report path.

## Rules
- If a step shows a new fact, go back to the step that it changes.

## Steps
1. **Clarify the problem.**
   - Write the purpose of the work: why it exists and for whom.
   - Write the ideal state with 4W1H: who, what, when, where, and how. Write the rationale: why this state is ideal for the purpose.
   - Write the current state with data. The gap between the ideal state and the current state is the problem.
2. **Break down the problem.**
   - Divide the problem into small parts. Go to the location and see the facts yourself.
   - Select the part with the largest effect. Use the result data to write the rationale for the selection.
   - Do not write causes in this step. Causes belong to step 4.
3. **Set a target.**
   - Write a target for the selected part: what, how much, and by when. The target must be measurable.
   - Write the rationale for the value and the date.
   - Contribution check: make sure that the gap from step 1 becomes smaller when the target is met. Write by how much.
4. **Find the root cause with a why-why tree.**
   - Start from the selected part. Ask "why" at each level.
   - Width: at each level, write all the possible causes, not only one.
   - Depth: ask "why" again for each cause until you find a root cause that you can control. In coach mode, expect 5 levels or more.
   - Check each cause with data. Mark it true or false. Continue only on the true causes.
5. **Develop countermeasures and a plan.**
   - Arrange the countermeasures in a tree: each root cause, then the options for it.
   - Make sure that each countermeasure removes a true cause from step 4.
   - Compare the options for effect, cost, time, risk, and feasibility. Select the best options and get agreement.
   - Write the plan. Give each action these items:
     - A specific action that a person can do without more questions.
     - The action that must occur before it, and the action that must occur after it.
     - A milestone.
     - An owner and a due date.
6. **Apply the countermeasures.**
   - Apply the plan quickly. Tell the team about the progress.
   - Compare the plan with the actual state. If they are different, write why and change the plan.
   - Keep temporary countermeasures apart from permanent countermeasures. Remove each temporary countermeasure when its permanent countermeasure works.
7. **Monitor the results and the process.**
   - Compare the result with the target from step 3. Compare the new current state with the ideal state from step 1.
   - If the target is met and the current state moves closer to the ideal state, go to step 8.
   - If the target is met but the current state does not move closer to the ideal state, go back to step 2.
   - If the target is not met, go back to step 4.
8. **Standardize and share.** Make the countermeasure the standard process. Share it with other teams that have the same problem. Write what you learned and start the next problem.

## Report
Use this layout (an A3 report):

| Step | Result |
|---|---|
| 1. Problem | Purpose, ideal state (4W1H) with rationale, current state, gap |
| 2. Breakdown | Selected part, data, and rationale |
| 3. Target | What, how much, by when, rationale, contribution |
| 4. Root cause | Why-why tree with true and false causes |
| 5. Countermeasures and plan | Option tree, comparison, and actions with order, milestone, owner, due date |
| 6. Application | Plan against actual state, temporary and permanent countermeasures |
| 7. Results | Result against the target, and the decision |
| 8. Standard | New standard and where it is shared |
