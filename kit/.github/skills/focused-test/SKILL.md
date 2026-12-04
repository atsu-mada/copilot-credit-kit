---
name: focused-test
description: Run only the tests related to the files changed in this task and get a short pass/fail summary with the first failure, instead of running the whole suite and reading its log. Use after every code change, before reporting that code works, and when a test fails.
---

# Focused test

A full test log stays in the context and is sent again with every later step.
Run the related tests only, and read the short report.

## Steps

1. After editing, run:
   `python3 .github/skills/focused-test/scripts/focused_test.py`
   It finds the changed files with git and picks the related tests:
   pytest (`test_<name>.py` / `<name>_test.py`), vitest `related`, jest
   `--findRelatedTests`, or `go test` on the changed packages.
2. Read the report: one `PASS`/`FAIL` line, the runner's summary, and on failure
   the **first failure only** (40 lines). The full log is saved under
   `.copilot-credit/test-logs/`; open it with a line range only if the first
   failure is not enough.
3. Fix that failure, then run the same command again. After two failed attempts
   on the same error, stop and report what you tried instead of retrying.
4. Run with `--all` once at the end of a larger change, or when the report says
   `SKIP` (no related test found). Use `--cmd "<command>"` for other runners;
   the compact report still applies.

Do not run the full suite after every small edit, and do not paste test logs into the chat.
