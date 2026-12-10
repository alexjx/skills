---
name: herdr-orchestrator
description: Set up or resume local multi-agent jobs with herdr-core (hc) by confirming responsibilities, workflow, and handoffs and coordinating execution, review, and completion.
---

# Herdr orchestrator

## When you receive an assignment

Follow the assignment's `Read first`, execution, and reply instructions. Check your scope against the [role definitions](references/job-schema.md#role-execution). Those boundaries also apply when another skill or the `hc` manual describes delegation.

## Set up or resume a job

Only the orchestrator dispatches work. Read `hc --skill` and use the [job CLI](references/job-schema.md#job-cli). Keep one job ID, manifest, ledger, Markdown plan, and watchdog for the user's goal.

Agree on responsibilities, concurrency, acceptance criteria, escalation, and [worker slots](references/workers.md). Record user decisions in the plan and approved slots and dependencies in the [manifest](references/job-schema.md#manifest). For coding, default to planning and design, implementation, review, then integration. Leave unstaffed work pending and [verify watchdog readiness](references/watchdog.md#orchestrator-setup) before dispatch.

On resumption, use `status`, the plan, and saved messages to reconcile open handoffs and write ownership before reassigning work.

## Dispatch and verify

1. Run `status` at job start, after each report, and on recovery. Check [work item sizing](references/job-schema.md#work-item-sizing) before accepting a plan or dispatching a new or revised item.
2. Dispatch eligible items that match the plan and satisfy the [review and integration gate](references/job-schema.md#review-and-integration). Refill freed slots in the same turn.
3. Inspect each exact artifact or revision and its evidence before [resolving the handoff](references/job-schema.md#handoffs-and-recovery). Route corrections to the owners and update the [plan checklist](references/job-schema.md#plan-checklist). If `status` reports an item as stalled, inspect prior attempts and change approach or report the blocker.
4. Follow the [procedure for completion or a human blocker](references/watchdog.md#stop-on-completion-or-a-human-blocker). Publishing and merging require user authorization.

## Wait for messages

Finish unblocked reviews you own and dispatch eligible work before yielding. When progress depends on a worker, let the watchdog monitor and resume on the next notification. Follow the [recovery steps for each watchdog event](references/watchdog.md#behavior-and-recovery).
