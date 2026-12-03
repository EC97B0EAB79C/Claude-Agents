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
   - Write instructions as commands: "Open the config file. Set `PORT` to 8080."
3. Be consistent.
   - Use one term for one concept. If you write "job", do not write "task" for the same thing.
   - Put project terms in the glossary.
   - Write commands, paths, and code names in `monospace`.
4. Be specific.
   - Give real values, paths, and commands. Do not write "configure the server as needed".
   - Show the result that the reader must see: "The terminal shows `Server started on port 8080`."
5. Explain the reasons.
   - The code shows what the program does. The document must show why.
   - Write each design decision and the options that you did not use.
6. Make the document easy to scan.
   - Use headings, numbered steps, and tables.
   - Put a warning before the step that it applies to.

## Structure
Use these sections in this order. If a section has no content, write "None" and keep the heading.

| # | Section | Contents |
|---|---------|----------|
| 1 | Overview | What the program does, who uses it, and why it exists. One paragraph. |
| 2 | Quick start | The minimum steps to install and run. A new person must finish in 30 minutes. |
| 3 | Architecture | The main parts and how they connect. Add a simple diagram, the data flow, and the external dependencies (databases, APIs, services). |
| 4 | Code structure | The folder layout. What each main folder or module contains. |
| 5 | Configuration | All settings and environment variables. Where the secrets are stored. Never write a secret. |
| 6 | Operation | How to build, test, deploy, and monitor. |
| 7 | Troubleshooting | Each known error, its cause, and its fix. |
| 8 | Design decisions | Important choices and their reasons. Use short entries with a date. |
| 9 | Known issues and open tasks | Bugs, technical debt, and unfinished work. Put the most important first. |
| 10 | Contacts and access | Owners of related systems. The accounts and permissions that people need. How to get them. |
| 11 | Glossary | Project terms and abbreviations. |

## Handover
1. Keep the documents in the code repository, for example `README.md` and a `docs/` folder. They then change together with the code.
2. Add a short code comment only where the logic is not clear. The document gives the big picture.
3. Ask one colleague to do the setup with only the document. Correct each step where they have a problem.
4. Plan one or two walkthrough sessions. Some knowledge is easier to give by talk.
