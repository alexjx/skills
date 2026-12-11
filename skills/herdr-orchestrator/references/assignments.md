# Assignment workflow

## Staff the roles

Use the roles designated by the user. Agree on each slot's client, workspace, write scope, launch command, and reset permission. Use `hc ls --json` to identify existing panels. Use `job bind <slot> <terminal>` for an approved existing panel, or `job launch <slot>` to launch the configured client. The orchestrator uses its own terminal for any additional role the user assigns it.

Inspect the ready prompt with `hc read --lines 0 <terminal>`. Record it with `job context <slot> --fresh --evidence '<observation>'` or use `--item <item>` for verified related context. Use `job reset <slot> --evidence '<observation>'` for an approved reset only after confirming the worker is free and the prompt has no draft or dialog. Inspect the resulting session before recording its context.

## Prepare and dispatch

Preserve the original user instructions and clarifications in the plan or an accessible linked source. Map each current requirement to an outcome and acceptance check. Record which instructions a later decision supersedes.

1. Give the designer the requirements, target baseline, and blueprint acceptance criteria. Verify the result against the [designer's deliverables](roles/designer.md#prepare-the-blueprint). Resolve a separate designer's assignment as verified with the blueprint's absolute path in `--artifact`. If you are the designated designer, author the blueprint yourself and use `job record-blueprint <item> --artifact <path> --evidence '<checks>'`.
2. Give each coding worker one implementation outcome. Use `context` for exact requirements and blueprint sections, starting revisions, and rework decisions. Use `inputs` for additional artifacts and `skills` for task-specific reading. Put the required changes and wiring in `action`, and expected results and evidence in `done_when`.
3. The reviewer [approves the implementation brief](roles/reviewer.md#before-implementation-dispatch) before dispatch. If you are the reviewer, record approval in the plan. A separate reviewer uses the [manifest dependencies](job-schema.md#separate-reviewer).
4. Use `job dispatch <item> --to <slot>`. The assigned terminal opens the brief and its required reading with the supplied `job start` command. Coding assignments receive the verified blueprint contents with the role guide.

## Resolve handoffs

- Use `job status` to inspect delivery, openings, and ready assignments. In the orchestrator terminal, `job message <assignment-id>` shows the saved notice and brief. Add `.report` to inspect the outcome. Open detailed evidence when it affects verification or recovery.
- Use `job resolve <assignment-id> verified --artifact '<path or revision>' --evidence '<checks>'` for a verified outcome. Use `retry` or `blocked` otherwise. Use `--progress` when evidence shows progress during an unresolved round. Use `--recovered` when you verified a checkpoint and the report is unavailable.
- When delivery is ambiguous, inspect the saved message and receiving terminal. Use `job delivery <message-id> observed --evidence '<receipt>'` after confirming receipt, or `job delivery <message-id> retry --evidence '<inspection>'` after confirming it did not arrive. The command reuses the saved message and ID. Reconcile an active assignment before replacing its worker.
- Use `job reopen <item> --evidence '<reason>'` to clear a blocker or invalidate verification and dependent work. Use `job sync-checklist` for linked rows and record evidence for unlinked rows in the plan.

## Design questions and revisions

Read the worker's `BLOCKED` report and checkpoint. If the approved blueprint already answers the question, record the exact reference and resolve the assignment as `retry`. If the designer needs to decide, resolve the coding assignment as `blocked` and preserve its session and worktree. Reconcile any other active dependents before reopening the design item.

Have the same designer revise the blueprint and [verify it again](#prepare-and-dispatch). Reopen any blocked coding items that can resume. Have the reviewer approve any affected brief before redispatch. Include the changed blueprint sections and checkpoint in the assignment context and resume the original worker.

## Review and integrate

1. Verify the exact worker candidate and test evidence as review inputs. The reviewer [reviews that revision](roles/reviewer.md#review-the-result) and records the verdict.
2. For requested changes, resolve any active review or integration assignment as `retry`, then reopen the verified coding item and mark affected unlinked checklist rows pending. Send the prior candidate, actionable findings, and checks to the original coding worker in the same session and worktree. Review the revised candidate.
3. The same reviewer [integrates and verifies](roles/reviewer.md#integrate-the-approved-candidate) the approved revision. If integration requires a candidate change, repeat the rework and review steps.

## Close a worker

A report ends a worker's turn. Keep the coding session and worktree available through verified integration and keep the designer available for design revisions. Use `job worker <slot>` to check terminal ownership and recorded assignments.

When the role's final handoff is verified and the session is idle, done, or exited, reconcile the assignment and run `job release <slot>`. For a terminal launched by this job, run `hc kill <terminal>` if it is live, then `hc rm <terminal>` once it has exited. A pre-existing terminal returns to its owner after release.

If a worker exits early, keep it on the watchdog roster while reconciling its assignment and verifying the last checkpoint. Resume the same worker if possible. Otherwise record why and follow the plan's reassignment process using the checkpoint, prior reports, and outstanding findings.
