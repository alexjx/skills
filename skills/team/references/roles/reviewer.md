# Lead review and integration

## Review shared design

The lead requests an independent assessment before any dependent implementation in version 6. This includes designs supplied by the user. Review shared architecture and consequential contracts once per revision. Individual worker blueprints get lead verification.

1. Run `job design inspect <contract>`. Give a new read-only subagent with no inherited conversation the returned snapshot and revision, the pinned code baseline, upstream contracts from `job item <id>`, user requirements, specification, tickets and acceptance checks. Omit the lead's preferred verdict. Ask it to trace a main path through actual code and identify missing ownership, incompatible interfaces or behavior that cannot be verified. Require concrete evidence and consequences.
2. Save its assessment as JSON in the job's artifacts directory. Use a new session ID for each review, the exact inspected revision, a verdict of `approve` or `changes`, and nonempty findings including the evidence for a pass. Keep rejected assessments. If a fresh session is unavailable, leave the stage pending. The CLI rejects roster IDs, reused approval sessions and stale revisions. It cannot authenticate the subagent or its context.
3. Resolve findings against requirements. Discuss material scope changes with the user. Obtain an approving independent assessment of the corrected revision. Record the lead's decision and how findings were addressed with `job design approve <contract> --assessment <absolute-json-path> --evidence '<lead verification and resolution>'`. This command checks the current revision, including upstream approvals. Use `job item <contract>` to retrieve the approved snapshot. Editing a draft never replaces a recorded decision. Use [design revisions](../assignments.md#design-revisions) to change approved work.

An assessment has this shape. Replace the sample values with the actual review result.

```json
{
  "reviewer": "session-73",
  "revision": "<revision from design inspect>",
  "verdict": "approve",
  "findings": "Store.update and delete share the commit hook. The read-back test covers eviction on both paths."
}
```

## Review the result

For a completed candidate the lead normally requests a fresh read-only subagent assessment. Supply the ticket, scoped blueprint, base, candidate revision, workspace and acceptance checks, without prior conclusions. Ask for evidence against the planned behavior, including source locations and a reproduction for each finding. The lead evaluates findings, verifies decisive results and owns approval. If a subagent is unavailable, perform the candidate review directly and disclose that limitation. Keep implementation and corrections with the coding worker. Existing delegated reviewers follow the same checks.

1. Locate the exact candidate in the supplied workspace. Compare the full diff with the recorded base, write scope, user instructions and blueprint. Confirm the candidate contains the required changes without relying on uncommitted files. Trace a representative main-path input through the actual entry points, wiring and observable result.
2. Personally run the decisive planned checks on that revision. Inspect assertions and mocks for skipped or bypassed behavior. For a port, compare the agreed behavior against the pinned source. Record commands, expected and observed results and gaps.
3. Gate approval on the agreed main path and explicit user requirements. When they pass, approve the exact revision. Report unplanned edge cases separately under “For user discussion” with impact and an example. Never delay approval, require additional tests or request changes for those cases. The orchestrator asks the user before adding scope.
4. If a planned check fails or lacks evidence, complete the remaining checks and return all required changes together. Tie each to a planned requirement. Give the file or symbol, reproduction, expected and actual behavior, likely cause, concrete correction and verification command. Include a worked example where it helps the worker. Review the revised candidate against the same requirements.

## Integrate the approved candidate

1. Confirm approval identifies the exact candidate and target. Integrate within the assigned write scope. Proceed alongside writers in separate Git worktrees, including nested worktrees. Coordinate with writers sharing the target checkout.
2. Run essential planned integration checks. If a conflict requires a candidate change, return the affected paths and required correction for rework and review. Keep additional scenarios for user discussion.
3. Record source and integrated revisions, check results and any agreed deferred checks with their owner and verification phase. Verified integration lets the orchestrator close the worker.

For an existing version 4 brief approval assignment, check the supplied scope, blueprint and planned main-path checks before recording the brief ID. This compatibility stage ends before implementation begins.
