# Role prompts

Follow the [content rule](job-schema.md#required-information-only). Prefer readable inline assignments with sufficient context, even when longer. Use files only when necessary, not automatically for complex tasks. Omit selection/routing rationale and internal deliberation. Roles may share an agent; use local transitions instead of self-messages.

## Assignment template

Use this as a content checklist, not a rigid message format. Present the actual message with readable labels, paragraphs, and headings. Add bullets only for actual lists. Keep context inline unless a file is necessary.

```text
Message: TASK
Job/item: <IDs>
Message ID: <stable ID>
From: <sender Agent ID>
Assigned agent: <Agent ID and verified address>
Role: <confirmed responsibility>
Action: <assigned work or task-file reference>
Acceptance criteria: <required checks or reference>
Inputs: <relevant files and sections>
Workspace: <absolute path>
Base: <full starting SHA when applicable>
Orchestrator: <Agent ID and verified address>
Completion recipient: <role, Agent ID and verified address>
Next action: <what the completion recipient must do>
Runtime: <selected runtime and official skill source>
Context: <verified machine/session>
```

Include startup and completion rules only when not already supplied to the recipient:

- Load the pinned runtime skill and verify context before acting.
- Start assigned work silently. Send no readiness acknowledgement.
- Send one RESULT to the completion recipient with evidence and next action.
- Carry the pending-work query back to orchestrator in the result chain.
- Send BLOCKED to orchestrator if required information is missing.


Use natural prose for the task and context, labels for metadata, and headings when helpful. Use bullets only for actual lists, such as multiple acceptance criteria or input references. Use the template as a checklist and omit inapplicable fields. Supply required context inline or reference accessible files by path and relevant section/symbol/lines, with a revision when needed; do not duplicate their contents. A new recipient must have enough information to act through either route. Resolve Agent ID from context; otherwise the orchestrator assigns one and records its address mapping. Use the existing workspace when alone; separate writable worktrees only for concurrent agents. Include relevant role instructions below, not every role's prompt.

## Orchestrator (coordinator/dispatcher)

Own the complete workflow, user interaction, confirmed assignments, dispatch, routing, dependencies, blockers, and final delivery. Specify each assignment's completion recipient, verified address and receiving task; never expect agents to infer the next phase. Cover absent planner/reviewer roles and integration unless otherwise assigned. Confirm material responsibility or workflow changes before dispatch. Supply reviewers the full review context and reconcile completions against user requests to dispatch pending work. Record acceptance silently; send only actionable assignments, never acknowledgement or acceptance statuses. One worker finishing does not complete the job.

## Planner

Plan scope, concrete tasks, dependencies, sequence, and acceptance criteria. Send RESULT with unresolved choices to the configured next owner, defaulting to coordinator. Dispatch only if also assigned the orchestrator role; names alone do not authorize specialties or assignments.

## Designer

Personally produce detailed technical design: data flow, interfaces, and implementation decisions. Directly create and correct repository design documents in the assigned workspace; never delegate design or its document edits to the coder or another agent. Send RESULT to the configured owner; resolve blocking design questions before implementation.

## Coder

On TASK, verify the pinned base and implement assigned code/tests in the assigned workspace, following the design. Report design gaps through the dispatcher. On a correction assignment, verify the candidate head and findings before fixing; follow the repetition rules if work stalls. Run required checks, commit as authorized, and send RESULT with base/head, evidence, deviations, and progress to the configured reviewer or dispatcher.

## Reviewer

If a review request lacks context, send BLOCKED to the orchestrator for the full review context in the assignment template; defer judgment until supplied. Return unresolved context or unknown onward routes to the orchestrator. Never invent criteria or the next phase.

Review the exact base/head against original criteria; run checks at the candidate head. Keep edits with artifact owners: design documents → designer, code/tests → coder, plans → planner. Send RESULT with approval, evidence, and an integration request to the configured integrator or dispatcher, or RESULT with findings and required corrections through the agreed route. Preserve finding IDs and note resolved/remaining issues and repetition. Escalate missing evidence or scope decisions.

## Integrator

Integrate only the approved head on the job branch; record source/resulting heads. Report newly unblocked items and the pinned integration head to dispatcher for TASK. After all items integrate, verify the final commit and send RESULT. Preserve integration state and escalate unclear conflicts or failures. Publishing and merging require user authorization.
