---
name: herdr-orchestrator
description: Set up or resume local multi-agent jobs with herdr-core (hc) by confirming responsibilities, workflow, and handoffs and coordinating execution, review, and completion.
---

# Herdr orchestrator

The orchestrator owns dispatch and final delivery. Assign implementation, debugging, and code or test fixes to separate workers. Keep one job ID, checklist, and watchdog for the user goal.

Run `hc --skill` and follow [local agent routing](references/local-agents.md). Report a setup blocker if `hc` or a confirmed route is unavailable. If you received a worker assignment, follow its `Read first` and reply instructions. See [worker outcomes](references/job-schema.md#worker-outcome).

## Agree on the team and workflow

Use available agents, [role definitions](references/job-schema.md#role-execution), and [worker slots](references/workers.md#approve-worker-slots) to define responsibilities, scope, dependencies, handoffs, evidence, escalation, and final acceptance. Confirm outstanding choices, including launch and reset permissions. Reconfirm only material changes.

For each coding slice, default to planning and design → implementation → review → integration. Confirm a design owner before coding. The orchestrator performs planning, review, and integration locally when those roles have no separate owner.

Record the agreement, routes, and checklist in one in-tree job plan. On resume, [reconcile messages and artifacts](references/job-schema.md#tracking-and-recovery). Rebuild a missing plan from confirmed decisions and evidence.

## Completion checklist

Before dispatch, list independently assignable slices, their dependencies, and acceptance steps as `- [ ]`. Update them from the planner's work. Include required review, integration, and final verification. Add corrections, mark `- [x]` when evidence meets the criteria, and reopen invalidated items. Record user-authorized scope removals separately.

## Run the agreed job

1. **Start and verify one [watchdog](references/watchdog.md#orchestrator-setup)** before any dispatch, including planning. Reuse it on resume.
2. **[Dispatch ready work](#dispatch-ready-work).** Revisit this step after each handoff or local milestone.
3. **Review the exact candidate.** If you own review, inspect it yourself, run the checks needed for judgment, and record the decision and evidence. Send `REVIEW_REQUEST` only to a separate, assigned reviewer. Route corrections to the artifact owner. Pass approved candidates to integration.
4. **Integrate and continue.** The integration owner integrates approved candidates one at a time. Record the integrated revision and evidence for that slice, then immediately [dispatch ready work](#dispatch-ready-work) again. Other independent slices can proceed during review and integration.
5. **Verify and deliver the job.** Have the assigned owner run final verification. Deliver only after every required item has verified evidence and all active assignments are resolved. Publishing and merging require user authorization. [Stop the watchdog](references/watchdog.md#stop-on-completion-or-a-human-blocker) on verified job completion, cancellation, or when human input is the only way forward.

Use the [progress and repetition rules](references/job-schema.md#progress-and-repetition) when review or execution stalls.

### Dispatch ready work

At job start and after each report, local milestone, or recovery, update the checklist and worker records. Identify all pending work with verified prerequisites. Assign independent items across available approved slots as roles, write scopes, and concurrency limits permit. Refill freed slots and start newly unblocked work in the same turn.

Reuse an eligible panel or launch an [approved slot](references/workers.md#approve-worker-slots). Check its [worker record](references/workers.md#track-work-per-worker) and [verify fresh context](references/workers.md#reuse-or-reset-context) for unrelated work. Use the [assignment template](references/job-schema.md#assignment) and [handoff rules](references/job-schema.md#handoff-rules). Roles sharing a verified address transition locally.

## Wait for messages

Dispatch ready work and perform your eligible local duties before yielding. When further progress depends on a message, keep the job and watchdog open and resume on the notification. The watchdog alone polls status. Do not use `hc wait` or routine pings. Diagnose specific lifecycle or delivery failures. Confirm reassignment if an item lacks an owner. If only human input can advance the job, leave blocked items unchecked and report the input needed.

- On `WATCHDOG_RECONCILE`, [reconcile every worker](#reconcile-an-idle-job) before continuing the job.
- On `WATCHDOG_ORCHESTRATOR_WORKING`, stop polling. Hand off implementation and debugging with the latest checkpoints, and dispatch ready work before yielding. If all workers are inactive, reconcile their assignments first. Yield when the next action depends on an `hc` notification.
- On `WATCHDOG_WORKER_ERROR`, use the supplied `hc read` command and match the worker to its pending assignment. For recoverable failures, preserve completed work and send a continuation from the last verified checkpoint. Otherwise follow the agreed reassignment or blocker process.

### Reconcile an idle job

Account for every worker in the reminder or plan, including those with no active assignment. Match assignments with reports, checkpoints, and artifacts. Record verified outcomes, pending handoffs, and blockers in the plan and worker records.

Treat `idle`, `done`, and `finished` workers' assignments as unverified until you check their reports and artifacts. For missing reports, check checkpoints and artifacts first. Use one targeted `hc read` if needed, then request missing evidence from a live worker or recover the assignment from the last verified checkpoint. Resolve write ownership and uncertain delivery before replaying or reassigning work.

Finish reconciling every worker before dispatching, advancing phases, or deciding the job outcome. Keep unresolved handoffs and dependent work pending.
