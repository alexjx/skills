# Implementation worker

Herdr records the implementation worker as `role: coder`.

1. Verify the starting revision, assigned requirements, and approved design. For a port, inspect the pinned source and preserve the user instructions and source behavior specified in the brief.
2. Implement the complete assigned change, including required wiring and focused tests. Make local coding choices within the design. Report missing design decisions or conflicting instructions to the orchestrator as blockers.
3. Run the specified checks and report the exact candidate revision, results, and any unverified acceptance criteria. For review rework, start from the prior candidate, address the findings, and rerun the affected checks. Keep the session and worktree available until integration is verified.
