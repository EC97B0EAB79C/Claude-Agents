---
name: doc-writing
description: Rules to write project documentation, such as a README or a docs folder, for a reader who does not know the code. Use it with writing-style. Also use it for handover documents.
---
# Doc writing
Use these rules to write project documentation. Load `writing-style` also. The rules of `writing-style` apply to each sentence.

## Rules
1. Write for the reader.
   - Find out who reads the document. Some readers know the domain but not the code. Some know neither.
   - Write down what is obvious to you. The reader does not know it.
2. Use short sentences.
   - Write one idea in each sentence.
   - Write instructions as commands.
   - Bad: "The server should be started with the script." Good: "Run `./start.sh`."
3. Be consistent.
   - Use one term for one concept. If you write "job", do not write "task" for the same thing.
   - Put project terms in the glossary.
   - Write commands, paths, and code names in `monospace`.
4. Be specific.
   - Give real values, paths, and commands.
   - Bad: "Configure the server as needed." Good: "Set `PORT` to 8080 in `.env`."
   - Show the result that the reader must see: "The terminal shows `Server started on port 8080`."
5. Check the facts.
   - Run each command before you write it. Open each path before you write it.
   - If you cannot check a fact, write "Not checked" next to it.
6. Explain the reasons.
   - The code shows what the program does. The document must show why.
   - Write each design decision and the options that you did not use.
7. Make the document easy to scan.
   - Use headings, numbered steps, and tables.
   - Put a warning before the step that it applies to.

## Structure
Use the sections of this table in this order. For a small project, use only Overview, Quick start, and Configuration. Merge or skip other sections that have no content. Do not write empty headings.

| # | Section | Contents |
|---|---------|----------|
| 1 | Overview | What the program does, who uses it, and why it exists. One paragraph. |
| 2 | Quick start | The minimum steps to install and run. A new person must finish in 30 minutes. |
| 3 | Architecture | The main parts and how they connect. Add a diagram, the data flow, and the external dependencies (databases, APIs, services). |
| 4 | Code structure | The folder layout. What each main folder or module contains. |
| 5 | Configuration | All settings and environment variables. Where the secrets are stored. Never write a secret. |
| 6 | Operation | How to build, test, deploy, and monitor. |
| 7 | Troubleshooting | Each known error, its cause, and its fix. |
| 8 | Design decisions | Important choices and their reasons. Use short entries with a date. |
| 9 | Known issues and open tasks | Bugs, technical debt, and unfinished work. Put the most important first. |
| 10 | Contacts and access | Owners of related systems. The accounts and permissions that people need. How to get them. |
| 11 | Glossary | Project terms and abbreviations. |

## Files
- Put Overview and Quick start in `README.md`. Keep it short.
- Put each other section in its own file in `docs/`, for example `docs/architecture.md`. Link each file from the README.
- Draw diagrams as text, for example with Mermaid in a code block. Git shows the changes, and no image tool is needed.

## Test the draft
Do this after the first draft.
1. Start a clean container or a clean clone.
2. Follow the Quick start with only the document. Do not use other knowledge.
3. Write down each step that fails or is not clear.
4. Correct the document. Do the test again until all steps pass.
5. In the report, name each step that you could not test.

## Final checklist
Check each item before you finish.
- Each instruction has fewer than 20 words. Each description has fewer than 25 words.
- Each concept has one term. Each project term is in the glossary.
- Each command and path was checked.
- No secret is in the text.
- Each warning is before its step.

## Handover
1. Keep the documents in the code repository. They then change together with the code.
2. Add a short code comment only where the logic is not clear. The document gives the big picture.
3. Ask one colleague to do the setup with only the document. Correct each step where they have a problem.
4. Plan one or two walkthrough sessions. Some knowledge is easier to give by talk.
