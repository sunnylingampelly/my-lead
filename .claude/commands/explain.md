---
description: Explain how a Lead Orbit feature works end to end (UI → API → services → database → background jobs), with file links, for onboarding or an interview
argument-hint: "<feature, e.g. 'meeting recording' or 'lead scoring'>"
---

Explain how "$ARGUMENTS" works in this codebase, for an engineer new to the project.

1. Find the code: the frontend module, the API route, the service functions, the models and any Celery tasks.
   Use the Explore agent if it spans many files.
2. Write the explanation in this order:
   - What it does for the user (2 sentences).
   - The flow as a numbered list or a mermaid diagram, from click to database and back, naming each file with a
     clickable link.
   - Key design decisions and why (cost, privacy, reliability), quoting the docstrings that state them.
   - How it is tested (test file names, and what the tests fake: AI, payments, email).
   - Two or three questions an interviewer might ask about it, each with a short answer.
3. State only what the code shows. If something isn't in the code (for example a vendor contract), say it is
   not verified.
