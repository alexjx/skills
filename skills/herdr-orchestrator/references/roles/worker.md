# Implementation worker

Herdr records the implementation worker as `role: coder`.

1. **Before coding.** Verify the starting revision and walk the approved design through the affected entry points. Ask about any missing or conflicting design detail before editing the affected code. For a port, inspect the pinned source and preserve the user instructions and source behavior specified in the brief.
2. **During coding.** Implement the approved design, including wiring and focused tests. Make local coding choices within the design. If the code exposes a new decision about behavior, interfaces, scope, or acceptance, pause the affected work and ask the planning or design owner to clarify it. The orchestrator owns these decisions by default and consults any separate owner named in the plan.
3. **Request a decision.** Use the assignment reply command with a `BLOCKED` report to the orchestrator. Give the exact design section or code path, the question to resolve, and the current checkpoint, if any. Keep the session and worktree available. Resume the affected work once the orchestrator sends the decision.
4. **Verify the result.** Run the specified checks and report the exact candidate revision, results, and any unverified acceptance criteria. For review rework, start from the prior candidate, address the findings, and rerun the affected checks. Keep the session and worktree available until integration is verified.
