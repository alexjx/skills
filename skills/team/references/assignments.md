# Assignment workflow

## Staff the roles

Discover the [authorized worker templates](workers.md) with `job templates`. Use `job worker add` for new capacity. It creates a [managed worktree](job-schema.md#task-directory-and-worktrees) unless you supply an existing workspace.

For new jobs, select a capable technical lead and inexpensive coding workers. The lead handles design, review and integration. Use temporary review subagents within the agreed model permissions. Record each designated slot's model, provider, client, workspace, template and reset permission in the plan. The orchestrator runs in the current terminal and shares its model with any roles it covers. Verify that session first. If it cannot meet the agreed model choice, arrange the correct session before initialization.

Use `hc ls --json` to identify existing panels. Use `job bind <slot> <terminal>` for an approved existing panel, or `job launch <slot>` with [a selected template](job-schema.md#model-selection). Verify the active provider and model from client status or startup output on launch, binding, reset and resume. Include the observation in context evidence. If unclear or mismatched, reconcile before dispatch. Never silently downgrade review or switch local work to a hosted provider.

For a new small model, start with one complete outcome. Confirm the client can receive and reply to assignments, edit in its worktree and run checks. If context overflows, trim unrelated readings or move the checkpoint to a capable approved worker. Split only into independently verifiable outcomes that together preserve all required checks.

## Worker context isolation

As orchestrator, prefer a new worker session for each independent assignment. Never carry conversation history into unrelated work, even within the same job. Reuse a session only for continuation, corrections or directly related work where the retained context clearly helps. An idle slot or a shared repository alone does not justify reuse.

Inspect the prompt with `hc read --lines 0 <terminal>` before dispatch, including after binding or recovering a terminal.

- **Fresh session.** Verify that the session has no prior task history. Record `job context <slot> --fresh --evidence '<observation>'`. This command only records the observation. It does not clear history.
- **Related work.** When switching stages, record `job context <slot> --item <stage> --evidence '<observation and reason for reuse>'`. Identify the shared outcome or dependency and how the retained context helps.
- **Unrelated or uncertain context.** Start a new session or use an approved `job reset <slot> --evidence '<observation>'` after confirming the worker is free and the prompt has no draft or dialog. Verify and record fresh context before dispatch. If freshness cannot be verified, use a new session.

## Prepare and dispatch

1. Start with the [settled decisions](design.md#consolidate-for-execution), baseline and [blueprint criteria](roles/designer.md#prepare-the-blueprint). Before verifying local or delegated design, run `job design preview <outcome> --artifact <absolute-path>` for each linked outcome. Walk the user’s example using only the displayed brief, slice and baseline. Can the worker locate the wiring, implement the contract and demonstrate the expected result without choosing product behavior or architecture? Correct gaps before approval. Include missing in-scope code in the brief and schedule separately owned prerequisites in `depends_on`. Repeat after changes. Record the inspected file with `job record-blueprint <design> --artifact <absolute-path> --evidence '<walkthrough>'` locally or `job resolve` for delegated design. This unlocks implementation when dependencies are satisfied.
2. Use [generated stage IDs](job-schema.md#stages). Verify [worker context isolation](#worker-context-isolation) before dispatching each ready stage with `job dispatch <stage> --to <slot>`. Dispatch sends the brief, scoped readings, acceptance checks and commands directly. The worker runs `job ack --assignment <id>` and confirms `started=true` before work. Reuse unchanged readings in a continuing session. Include new findings, decisions and checks. Record fresh context after a reset. Use `job start --assignment <id>` only to recover missing context.

## Resolve handoffs

Every delegated role must run the supplied `job report` command and confirm the returned `.report` ID. The CLI validates the outcome and saves it before notifying the orchestrator. The supplied command handles parent notification even when a template suggests `hc send`. Never send a separate message. Ignore informal progress, checkpoint and “stuck” messages. Do not acknowledge, relay them to the user, inspect code or coach the worker. The watchdog resumes idle workers. For a `WORKER_OUTCOME` with a report ID, use the ledger to reconcile uncertain delivery. Only the orchestrator advances a handoff with `job review` or `job resolve`.

During implementation leave the worker to finish. Avoid inspecting partial commits, issuing step-by-step directions or routing choices to the designer. For `BLOCKED`, verify the named provider, prevented action and exhausted alternatives against the assigned authority and [missing prerequisites](queue.md#discover-and-schedule-prerequisites). For a scope question, compare the cited conflict with the user’s goal. Decide whether the disputed step applies within existing authority, record the decision and resume the full outcome. Confirm any change to user requirements with the user. Unfinished work, runnable tests and requests to continue do not justify an external block. Reject placeholder revisions.

For incomplete work the team can advance, use `job resolve <assignment-id> retry --reason <reason> --evidence '<checkpoint, correction and remaining acceptance checks>'`. Authorize completion of the original brief. Keep intermediate commits and test runs local. Give the worker the missing information and let them choose the fix.

- Use `decision`, `dependency` or `review` only for a **new** decision, dependency or review finding. Identify it in the evidence. Otherwise classify the cause as `checkpoint`, `boundary`, `authority`, `context`, `runtime` or `other`.
- On the second and each further consecutive retry without such a change on the same stage, include `--diagnosis '<cause and correction>'`. Compare both handoffs with the original brief. Check the assignment boundary, conflicting stop instructions, missing authority, context exhaustion or interruption. Correct the cause before redispatch. For example, withdraw a request to pause after each commit and restore authority through all checks.

### Verification and recovery

- Use `job status` to inspect delivery and ready assignments. Use `job message <assignment-id>` for the delivered text, `job message <assignment-id> --brief` for the full saved brief as orchestrator, or `job message <assignment-id>.report` for a missing outcome. Open detailed evidence when it affects verification or recovery.
- Use `job resolve <assignment-id> verified --artifact '<path or revision>' --evidence '<checks>'` for a verified outcome. Use `--progress` when evidence shows progress during an unresolved round. Use `--recovered` for an inspected checkpoint when a report is unavailable. Restore an interrupted coding assignment with a retry to obtain its final `READY` report.
- If a stage genuinely needs outside input, use `job resolve <assignment-id> blocked --evidence '<specific external input>' --prerequisites '<what was checked>'`. For an unassigned stage whose dependencies are satisfied, use `job stage-block <stage> --evidence '<specific external input>' --prerequisites '<what was checked>'`. Leave its dependents waiting and continue independent work. [Blocking the entire job](team-server.md#stop-on-completion-or-a-human-blocker) requires a separate decision.
- When delivery is ambiguous, inspect the saved message and receiving terminal. Use `job delivery <message-id> observed --evidence '<receipt>'` after confirming receipt, or `job delivery <message-id> retry --evidence '<inspection>'` after confirming it did not arrive. The command reuses the saved message and ID. Reconcile an active assignment before replacing its worker.
- Use `job reopen <item> --evidence '<reason>'` to clear a blocker or invalidate verification and dependent work. Use `job sync-checklist` for linked rows and record evidence for unlinked rows in the plan.

## Design revisions

The worker chooses compatible defaults within scope and discloses assumptions at review. For saved legacy design questions, restore that authority with `retry --reason authority`. When the user changes requirements or review establishes a contract defect, register the revision from the orchestrator terminal.

```sh
job design revise architecture --reason "User changed the invalidation contract"
```

Use the affected **contract ID** (`architecture` above) for shared changes. Use the blueprint item ID only for a local change within an unchanged contract. By default the script persists a suspension for the design and its transitive dependents, then requests interruption of affected workers. Use `--drain` only to let current turns finish. Either way, preserve the checkpoints. The old design cannot authorize further dispatches, first opens or verification while suspended. Independent tasks may continue.

1. Inspect each pending assignment and terminal. A requested interruption can be unconfirmed. For `still_working` or `unknown`, verify the actual client state before reassigning anything. Explain any unresolved interruption to the user.
2. Preserve reports and revisions. Resolve obsolete assignments as `retry --reason decision` with evidence, adding `--recovered` only for an inspected checkpoint without a delivered report. Do not mark obsolete work verified.
3. Run `job reopen <design-id> --evidence '<changed requirements and checkpoints>'` after reconciling affected assignments. This invalidates downstream verification, records the revision and restores design work. Sync the checklist and review affected user acceptance checks.
4. For a shared change, [repeat independent review](roles/reviewer.md#review-shared-design) for each invalidated contract in dependency order. Update affected blueprints. Verify and record the new snapshot, revise [queue entries](queue.md) as necessary, and resume affected implementation. Check whether earlier candidate changes can be reused.

## Review and integrate

1. On `READY`, run `job review <assignment-id>` without a preliminary code review. This records the candidate for review. For `local`, the lead [reviews the candidate](roles/reviewer.md#review-the-result) with a fresh subagent by default. For existing jobs with a designated reviewer the CLI dispatches the handoff. For `pending`, prepare the indicated reviewer and dispatch the returned stage when eligible. If delivery fails, inspect `job status --next` before retrying. Only the reviewer's approval of the exact candidate unlocks integration. Use `job record-review <stage> --artifact '<revision>' --evidence '<checks>'` locally or resolve the delegated review report.
2. Return required main-path corrections together with the reviewer’s detailed evidence. Keep unplanned edge cases out of rework and ask the user separately whether to schedule them. For delegated review or integration, resolve the assignment as `retry --reason review` with evidence, then reopen the verified coding item. The CLI attaches the original candidate review report on redispatch. For integration failures include the relevant findings in the reopening evidence. For local findings use `job reopen <coding-item> --review-finding --evidence '<candidate, findings and checks>'`. Mark affected unlinked checklist rows pending. Send the original worker the candidate and findings with the full acceptance criteria intact. Give any replacement the checkpoint, prior evidence and workspace context. Review the revised candidate.
3. The lead (or saved legacy reviewer) [integrates and verifies](roles/reviewer.md#integrate-the-approved-candidate) the approved revision. Run only essential integration checks after focused unit tests. Record source and integrated revisions, results and any deferred exhaustive feature checks with their owner and next verification phase. If integration requires a candidate change, repeat rework and review.
4. As orchestrator, trace each acceptance check to the integrated changes and actual results. Reuse the reviewer’s evidence. Reopen only for gaps in the agreed requirements.
5. After verified integration, follow the configured tracker's delivery workflow for each ticket listed by `job item <outcome>`. Check its acceptance criteria and authorization first. Link the integrated revision and verification evidence where appropriate. Respect PR-based closure. Keep intermediate reports, retries and internal coordination in Team. Check current tracker state before retrying, and report any outstanding update separately from successful integration.

## Close a worker

A report ends a worker's turn. Keep the coding session and worktree available through verified integration and retain any legacy designer needed for revisions. Use `job worker show <slot>` to check the current terminal and active assignment. Inspect the queue item for previous handoffs.

When the role's final handoff is verified and the session is idle, done, or exited, reconcile the assignment and run `job release <slot>`. For a terminal launched by this job, run `hc kill <terminal>` if it is live, then `hc rm <terminal>` once it has exited. A pre-existing terminal returns to its owner after release.

Once the worker has left its managed checkout, [remove that worktree](job-schema.md#task-directory-and-worktrees). Keep workers with open assignments on the roster. Leave recovery to the Team Server. A stopped turn or unreachable terminal alone never calls for leader intervention.
