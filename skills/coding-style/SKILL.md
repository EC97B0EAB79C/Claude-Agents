---
name: coding-style
description: Rules for code. Load it before you write or change code.
---
# Coding style
Match the code around the change: comment density, names, and idioms. Use the rules below for new code, and where the code has no clear style. Why: a fixed rule can be wrong for a codebase.

1. **Use names that show intent.** A reader must understand a variable, function, or class from its name alone. Do not use abbreviations or general names such as `data`, `temp` or `manager`.
2. **Give each function one task.** Keep functions short, approximately 20 to 30 lines. Use 3 parameters or fewer.
3. **Give each class and module one responsibility.** Put code that changes for the same reason in one location. Separate code that changes for different reasons.
4. **Keep dependencies few and in one direction.** Depend on interfaces, not on implementation details. Give a class its dependencies from outside, so that tests can replace them.
5. **Write each piece of logic once.** If the same logic occurs three times, move it into one function. Do not combine code that only looks similar.
6. **Write only the code that you need now.** Do not add code for possible future needs. Delete unused code, and do not keep it in comments.
7. **Make side effects visible.** Use pure functions and immutable data when possible. Do not use global state that can change.
8. **Handle errors in one consistent way.** Stop early with a clear error message. Do not use special return values such as `-1` to show an error.
9. **Write comments that tell why.** Let the code show what it does. When you change the code, update its comments.
10. **Change code in small steps, with test and tools.** Run the formatter, the linter, and the tests for the code that you changed. Do not run a check again after it passes, unless you changed the code. Clean only the lines that you change. Report other faults. Why: a small diff is easy to review.
