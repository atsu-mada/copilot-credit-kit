# AI credit rules (copilot-credit-kit)

This text is sent with every request, so it stays short. Details are in the skills.

- Survey before reading: use the `code-survey` skill; open files with line ranges.
- Reports and HTML pages: write YAML and render with the `yaml-report-html` skill. Never hand-write `.html`.
- Delegate bulk file reading to the `credit-surveyor` agent; ask for YAML fragments back.
- Keep chat answers short; put results in files and report the path.
- After a failure, read the error and change something before retrying.
- Long tool output is cut by a hook; the full text is saved under `.copilot-credit/outputs/` — read it with a range only if needed.
