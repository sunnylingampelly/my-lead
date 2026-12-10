---
description: Run backend tests (all, or the files/keyword given) against the local test database and explain failures
argument-hint: "[test file(s) or -k expression]"
allowed-tools: Bash, Read, Grep
---

Use the `test-runner` agent to run the backend tests for: $ARGUMENTS

If no arguments were given, pick the test files for the modules changed in `git status --short backend`. If
nothing in the backend changed, run the whole suite in the background.

Afterwards, report pass/fail counts and, for each failure, whether the test or the code is wrong. Don't change
code unless the user asks.
