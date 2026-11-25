---
name: herdr-orchestrator
description: Set up or resume local multi-agent jobs with herdr-core (hc) by confirming responsibilities, workflow, and handoffs and coordinating execution, review, and completion.
---

# Herdr orchestrator

The orchestrator owns dispatch and final delivery. Assign implementation, debugging, and code or test fixes to separate workers. Keep one job ID, checklist, and watchdog for the user goal.

Run `hc --skill` and follow [local agent routing](references/local-agents.md). Report a setup blocker if `hc` or a confirmed route is unavailable. If you received a worker assignment, follow its `Read first` and reply instructions. See [worker outcomes](references/job-schema.md#worker-outcome).

## Agree on the team and workflow

Use available agents, [role definitions](references/job-schema.md#role-execution), and [worker slots](references/workers.md#approve-worker-slots) to define responsibilities, scope, dependencies, handoffs, evidence, escalation, and final acceptance. Confirm outstanding choices, including launch and reset permissions. Reconfirm only material changes.

For coding jobs, default to planning and design → implementation → review → integration. Confirm a design owner before coding. The orchestrator performs planning, review, and integration locally when those roles have no separate owner.

Record the agreement, routes, and checklist in one in-tree job plan. On resume, [reconcile messages and artifacts](references/job-schema.md#tracking-and-recovery). Rebuild a missing plan from confirmed decisions and evidence.

## Completion checklist

Before dispatch, list tasks and acceptance steps as `- [ ]`. Update them from the planner's tasks and dependencies before implementation. Include required review, integration, and verification. Add corrections, mark `- [x]` when evidence meets the criteria, and reopen invalidated items. Record user-authorized scope removals separately.

After each result, update the checklist and act on the next eligible item. Finish when every required item has verified evidence. Leave human-blocked items unchecked and report the input needed.

## Run the agreed job

1. **Start and verify one [watchdog](references/watchdog.md#orchestrator-setup)** before any dispatch, including planning. Reuse it on resume and [stop it](references/watchdog.md#stop-on-completion-or-a-human-blocker) on completion, cancellation, or a human blocker.
2. **Prepare the worker.** Use an [approved panel](references/workers.md#approve-worker-slots), check its [worker record](references/workers.md#track-work-per-worker), and [verify fresh context](references/workers.md#reuse-or-reset-context) for unrelated work.
3. **Dispatch and report.** Use the [assignment template](references/job-schema.md#assignment) and follow the [handoff rules](references/job-schema.md#handoff-rules). Include the required reading and ready-to-run reply command. Roles sharing a verified address transition locally.
4. **Review the exact candidate.** If you own review, inspect it yourself, run the checks needed for judgment, and record the decision and evidence. Send `REVIEW_REQUEST` only to a separate, assigned reviewer. Route corrections to the artifact owner. Pass approved candidates to integration.
5. **Verify and deliver.** The completion owner verifies the result. The orchestrator checks the plan and delivers it. Publishing and merging require user authorization.

Use the [progress and repetition rules](references/job-schema.md#progress-and-repetition) when review or execution stalls.

## Wait for messages

When eligible workers are busy and approved slots are full, leave slices pending and continue your assigned duties. If the next action depends on a message, yield the turn and resume on the notification. The watchdog alone polls status. Do not use `hc wait` or routine pings. Diagnose specific lifecycle or delivery failures. Confirm reassignment or report a blocker if an item lacks an owner.

- On `WATCHDOG_RECONCILE`, [reconcile every worker](#reconcile-an-idle-job) before continuing the job.
- On `WATCHDOG_ORCHESTRATOR_WORKING`, stop polling workers and rely on incoming `hc` notification messages for results and blockers. Re-read this skill, keep implementation with the assigned workers, and yield the turn when the next action depends on a report.
- On `WATCHDOG_WORKER_ERROR`, use the supplied `hc read` command and match the worker to its pending assignment. For recoverable failures, preserve completed work and send a continuation from the last verified checkpoint. Otherwise follow the agreed reassignment or blocker process.

### Reconcile an idle job

Account for every worker in the reminder or plan, including those with no active assignment. Match assignments with reports, checkpoints, and artifacts. Record verified outcomes, pending handoffs, and blockers in the plan and worker records.

An `idle` or `done` status leaves a task unverified. For missing reports, check checkpoints and artifacts first. Use one targeted `hc read` if needed, then request missing evidence. Resolve write ownership and uncertain delivery before replaying or reassigning work.

Finish reconciling every worker before dispatching, advancing phases, or deciding the job outcome. Keep unresolved handoffs and dependent work pending.
