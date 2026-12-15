# Assignment workflow

## Staff the roles

Discover the [authorized worker templates](workers.md) with `job templates`. Use `job worker add` for new capacity. It creates a [managed worktree](job-schema.md#task-directory-and-worktrees) unless you supply an existing workspace.

Record each designated slot's model, provider, client, workspace, template and reset permission in the plan. The orchestrator runs in the current terminal and shares its model with any roles it covers. Verify that session first. If it cannot meet the agreed model choice, arrange the correct session before initialization.

Use `hc ls --json` to identify existing panels. Use `job bind <slot> <terminal>` for an approved existing panel, or `job launch <slot>` with [a selected template](job-schema.md#model-selection). Verify the active provider and model from client status or startup output on launch, binding, reset and resume. Include the observation in context evidence. If unclear or mismatched, reconcile before dispatch. Never silently downgrade review or switch local work to a hosted provider.

For a new small model, start with one bounded outcome before scaling out. Confirm the client can receive and reply to assignments, edit in its worktree and run checks. If context overflows or the worker stalls, narrow the delivered blueprint, supply a concrete example or split at a testable boundary. If the same failure recurs, preserve the checkpoint and use the agreed reassignment path.

## Worker context isolation

As orchestrator, prefer a new worker session for each independent assignment. Never carry conversation history into unrelated work, even within the same job. Reuse a session only for continuation, corrections or directly related work where the retained context clearly helps. An idle slot or a shared repository alone does not justify reuse.

Inspect the prompt with `hc read --lines 0 <terminal>` before dispatch, including after binding or recovering a terminal.

- **Fresh session.** Verify that the session has no prior task history. Record `job context <slot> --fresh --evidence '<observation>'`. This command only records the observation. It does not clear history.
- **Related work.** When switching stages, record `job context <slot> --item <stage> --evidence '<observation and reason for reuse>'`. Identify the shared outcome or dependency and how the retained context helps.
- **Unrelated or uncertain context.** Start a new session or use an approved `job reset <slot> --evidence '<observation>'` after confirming the worker is free and the prompt has no draft or dialog. Verify and record fresh context before dispatch. If freshness cannot be verified, use a new session.

## Prepare and dispatch

1. Give the designer the requirements, baseline and [blueprint criteria](roles/designer.md#prepare-the-blueprint). Inspect the [blueprint](roles/designer.md#prepare-the-blueprint) against the baseline and each outcome brief. Record the paths, contracts and cases checked. Return unresolved decisions or unsupported assumptions to the designer before verification. For local design use `job record-blueprint <design> --artifact <absolute-path> --evidence '<checks>'`. For delegated design use `job resolve`.
2. Use [generated stage IDs](job-schema.md#stages). Verify [worker context isolation](#worker-context-isolation) before dispatching each ready stage with `job dispatch <stage> --to <slot>`. Dispatch sends the task, scoped readings, checks and both commands directly. The assigned worker runs `job ack --assignment <id>` and confirms `started=true` before working. This records acceptance without reloading context. A continuing session reuses unchanged readings and brief text from its previous reported assignment. Always include new findings, decisions and checks in the handoff. Mark fresh context after a reset or lost history. Only if needed, the assigned worker can recover the full saved brief and readings with `job start --assignment <id>`.
3. The reviewer [checks the brief](roles/reviewer.md#before-implementation-dispatch) before implementation. For local review inspect `job item <stage>`, perform the work, then use `job record-review <stage> --artifact '<brief ID or revision>' --evidence '<checks>'` for each accepted reviewer stage. For a separate reviewer verify the reported result with `job resolve`. Return incomplete briefs for revision before approval.

## Resolve handoffs

Every delegated role must run the supplied `job report` command and confirm the returned `.report` ID. The CLI validates the outcome and saves it before notifying the orchestrator. Never substitute `hc send`. If a notification arrives without a ledger entry, have the worker submit the original report command. If the ledger already contains the report, reconcile its delivery instead of restarting work. Only the orchestrator resolves a handoff through `job resolve`.

Check the substance of each report even when its format passes validation. If a worker asks permission to continue, leaves runnable tests undone or offers unsupported claims, immediately resolve as `retry` with the missing checks and next authorized action. Redispatch as soon as the queue and worker allow. Never accept a placeholder revision or treat unfinished work alone as an external blocker.

- Use `job status` to inspect delivery and ready assignments. Use `job message <assignment-id>` for the delivered text, `job message <assignment-id> --brief` for the full saved brief as orchestrator, or `job message <assignment-id>.report` for a missing outcome. Open detailed evidence when it affects verification or recovery.
- Use `job resolve <assignment-id> verified --artifact '<path or revision>' --evidence '<checks>'` for a verified outcome. Use `--progress` when evidence shows progress during an unresolved round. Use `--recovered` when you verified a checkpoint and the report is unavailable.
- A worker's `BLOCKED` report requests investigation. Inspect the checkpoint, code and [missing prerequisites](queue.md#discover-and-schedule-prerequisites). Use `job resolve <assignment-id> retry --evidence '<checkpoint and next step>'` for work the team can advance. Reassign only after the cause is addressed.
- If a stage genuinely needs outside input, use `job resolve <assignment-id> blocked --evidence '<specific external input>' --prerequisites '<what was checked>'`. For an unassigned stage whose dependencies are satisfied, use `job stage-block <stage> --evidence '<specific external input>' --prerequisites '<what was checked>'`. Leave its dependents waiting and continue independent work. [Blocking the entire job](team-server.md#stop-on-completion-or-a-human-blocker) requires a separate decision.
- When delivery is ambiguous, inspect the saved message and receiving terminal. Use `job delivery <message-id> observed --evidence '<receipt>'` after confirming receipt, or `job delivery <message-id> retry --evidence '<inspection>'` after confirming it did not arrive. The command reuses the saved message and ID. Reconcile an active assignment before replacing its worker.
- Use `job reopen <item> --evidence '<reason>'` to clear a blocker or invalidate verification and dependent work. Use `job sync-checklist` for linked rows and record evidence for unlinked rows in the plan.

## Design questions and revisions

Investigate with the designer before deciding that outside input is needed. A `DESIGN QUESTION` cannot be resolved as `blocked`. If the designer confirms an external prerequisite, record that investigation with `job resolve <assignment-id> retry`, then use `job stage-block` on the dependency-ready stage with the specific input and evidence.

Route each `DESIGN QUESTION` with its reason, impact, evidence and checkpoint to the designated designer. Prefer the larger model for design when staffing small coding workers within the approved model choices. If you hold the designer role, answer it yourself. If the designer confirms the approved blueprint answers the question, record the reference and resolve the coding assignment as `retry`. If a user changes the design or the designer must revise a contract, immediately register that intent from the orchestrator terminal.

```sh
job design revise design --reason "User changed the invalidation contract"
```

The first `design` is the command and the second is the design ID. By default the script persists a suspension for the design and its transitive dependents, then requests interruption of affected workers. Use `--drain` only to let current turns finish. Either way, preserve the checkpoints. The old design cannot authorize further dispatches, first opens or verification while suspended. Independent tasks may continue.

1. Inspect each pending assignment and terminal. A requested interruption can be unconfirmed. For `still_working` or `unknown`, verify the actual client state before reassigning anything. Explain any unresolved interruption to the user.
2. Preserve reports and revisions. Resolve obsolete assignments as `retry` with evidence, adding `--recovered` only for an inspected checkpoint without a delivered report. Do not mark obsolete work verified.
3. Run `job reopen <design-id> --evidence '<changed requirements and checkpoints>'` after reconciling affected assignments. This invalidates downstream verification, records the revision and restores design work. Sync the checklist and review affected user acceptance checks.
4. Have the designer update the blueprint. Verify and record the new snapshot, revise [queue entries](queue.md) as necessary, and get fresh brief approval before resuming affected implementation. Check whether earlier candidate changes can be reused.

## Review and integrate

1. For `READY`, pass the review context, candidate and checks to the reviewer. Return unsupported claims for continued work. The delegated review brief includes the worker’s report when available. For local review, use the received report. If missing, recover it with `job message <assignment-id>.report`. Locate the reported revision in the worker workspace, compare its changed paths with the approved scope, check for uncommitted work and inspect the test evidence. Resolve the coding stage only when the candidate is reproducible. This unlocks [independent review](roles/reviewer.md#review-the-result). Use the same immutable revision ID for the candidate and its approval.
2. For requested changes, resolve any active review or integration assignment as `retry`, then reopen the verified coding item and mark affected unlinked checklist rows pending. Put the prior candidate, actionable findings, and checks in the implementation context and prefer the original worker when available. For a replacement, give the new worker the exact checkpoint, prior evidence and workspace context. Review the revised candidate.
3. The same reviewer [integrates and verifies](roles/reviewer.md#integrate-the-approved-candidate) the approved revision. Run only essential integration checks after focused unit tests. Record source and integrated revisions, results and any deferred exhaustive feature checks with their owner and next verification phase. If integration requires a candidate change, repeat rework and review.
4. As orchestrator, trace each acceptance check to the integrated changes and actual results. Inspect the reviewer's independent evidence and reproduce high-risk or disputed behavior in the integrated workspace. Reopen the affected stage for gaps or contradictions. When also reviewing, reuse your own checks where they still apply.

## Close a worker

A report ends a worker's turn. Keep the coding session and worktree available through verified integration and keep the designer available for design revisions. Use `job worker show <slot>` to check the current terminal and active assignment. Inspect the queue item for previous handoffs.

When the role's final handoff is verified and the session is idle, done, or exited, reconcile the assignment and run `job release <slot>`. For a terminal launched by this job, run `hc kill <terminal>` if it is live, then `hc rm <terminal>` once it has exited. A pre-existing terminal returns to its owner after release.

Once the worker has left its managed checkout, [remove that worktree](job-schema.md#task-directory-and-worktrees). If a worker exits early, keep it on the Team Server roster while reconciling its assignment and verifying the last checkpoint. Resume the same worker if possible. Otherwise record why and follow the plan's reassignment process using the checkpoint, prior reports, and outstanding findings.
