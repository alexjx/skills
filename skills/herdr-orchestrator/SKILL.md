---
name: herdr-orchestrator
description: Coordinate explicitly requested Herdr jobs from worker assignment through review, integration, and closure.
disable-model-invocation: true
---

# Herdr orchestrator

If a saved assignment points here, use the [guide for your assigned role](references/job-schema.md#role-guides) and the reply command from that assignment.

## Set up or resume a job

Start a Herdr job only when the user explicitly asks to use Herdr. Every job assigns substantive work to at least one worker. Use Herdr for one substantial assignment or several independent assignments that can run in parallel. Handle a small standalone task in the current session.

Only the orchestrator dispatches work. Read `hc --skill` for command usage and follow [Wait for messages](#wait-for-messages) for Herdr job coordination. Use the [job CLI](references/job-schema.md#job-cli). Keep one job ID, manifest, ledger, Markdown plan, and watchdog for the user's goal.

Run most jobs with the orchestrator and one or more implementation workers. As orchestrator, own [planning and design](references/planning-and-design.md), review the brief and candidate yourself, and integrate the approved revision. The worker implements, tests, and handles requested changes. Assign [review and integration](references/job-schema.md#review-and-integration) to another reviewer only when the approved plan names one.

Agree on responsibilities, concurrency, acceptance criteria, escalation, and [worker slots](references/workers.md). Record approved slots and dependencies in the [manifest](references/job-schema.md#manifest). Leave unstaffed work pending and [verify watchdog readiness](references/watchdog.md#orchestrator-setup) before dispatch.

On resumption, use `status`, the plan, and saved messages to reconcile open handoffs and write ownership before reassigning work.

## Dispatch and verify

1. Run `status` at job start, after each report, and on recovery. Check [work item sizing](references/job-schema.md#work-item-sizing) before accepting a plan or dispatching a new or revised item.
2. Prepare each [assignment handoff](references/handoffs.md#prepare-the-assignment). Have the review owner [check the implementation brief](references/roles/reviewer.md#before-implementation-dispatch) before dispatch. Refill eligible slots while keeping implementation workers available for their current changes through integration.
3. [Resolve design questions](references/handoffs.md#resolve-a-design-question) that workers raise before or during implementation. Inspect each exact artifact or revision and its evidence before [resolving the handoff](references/job-schema.md#handoffs-and-recovery). For code, follow the [review and integration workflow](references/job-schema.md#review-and-integration) and return requested changes to the same implementation worker. Update the [plan checklist](references/job-schema.md#plan-checklist). If `status` reports an item as stalled, inspect prior attempts and change approach or report the blocker.
4. After integration is verified, [release the implementation worker's slot and close its terminal if this job launched it](references/workers.md#close-a-worker). Follow the [procedure for completion or a human blocker](references/watchdog.md#stop-on-completion-or-a-human-blocker). Publishing and merging require user authorization.

## Wait for messages

Finish unblocked reviews you own and dispatch eligible work before yielding. When progress depends on a worker, yield and resume on the next worker report or watchdog notification. Skip `hc wait`, sleep, and polling for worker results. Follow the [recovery steps for each watchdog event](references/watchdog.md#behavior-and-recovery).
