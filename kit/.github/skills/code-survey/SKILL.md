---
name: code-survey
description: Survey a code base cheaply before reading it - build a compact index of files, line counts, and top-level symbols, and grep across files with a script instead of opening them. Use at the start of any code investigation, analysis, review, or report about a repository or directory.
---

# Code survey

Reading whole files is the most expensive thing an agent does: every line read
stays in the context and is sent again with each later step. Build an index first
and open only what the index points to.

## Steps

1. Build the index (stdout is a 2-line summary; the table goes to a file):
   `python3 .github/skills/code-survey/scripts/survey.py <path> -o .copilot-credit/survey.md`
   Add `--grep '<regex>'` to list matching lines across all files in the same run.
2. Read `.copilot-credit/survey.md` once. Pick the files that matter.
3. Open files **with a line range** around the symbol you need, not whole files.
   Files over 400 lines must be read with a range (a hook enforces this).
4. When many files must be read, delegate each group to the `credit-surveyor`
   agent and ask for a YAML fragment back (see below). The subagent's reading
   does not stay in your context.
5. Put findings straight into the report YAML (`yaml-report-html` skill), not
   into long chat messages.

## YAML fragment to ask subagents for

```yaml
file: src/app.py
purpose: one line
findings:
  - {line: 42, kind: bug, text: 例外を握りつぶしている}
symbols: [main, load_config]
```

Ask for at most 15 findings per file, no code quotes longer than 5 lines.
