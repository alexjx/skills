---
name: herdr-orchestrator
description: Set up or resume local multi-agent jobs with herdr-core (hc) by confirming responsibilities, workflow, and handoffs and coordinating execution, review, and completion.
---

# Herdr orchestrator

Keep one orchestrator responsible for the user, dispatch, and final delivery. Assign implementation, debugging, and code or test fixes to separate workers. A **job** is the overall user goal. Keep one job ID, checklist, and active watchdog across its tasks.

Read the CLI's built-in guide with `hc --skill` and use `hc` for discovery, messaging, and recovery. Follow [local agent routing](references/local-agents.md) for project scope and terminal IDs. Report a setup blocker when `hc` or a confirmed route is unavailable.

## Agree on the team and workflow

Inspect available agents and existing user instructions. Use the [role definitions](references/job-schema.md#role-execution) and [worker slots](references/workers.md#approve-worker-slots) to propose responsibilities, scope, and expected outputs. Confirm unresolved responsibilities, launch and reset permissions, dependencies, handoffs, evidence, escalation, and final acceptance. Treat explicit choices as confirmed and reconfirm only material changes.

For coding jobs, the default sequence is planning and design → implementation → review → integration. The orchestrator covers planning, review, and integration when those roles have no separate owner. Confirm a design owner before coding. An agent holding multiple roles performs each assigned duty locally and records the resulting evidence. A worker is any separately dispatched agent.

Record the agreement, routes, and checklist in one in-tree job plan. Include its absolute path in every assignment. On resume, [reconcile messages and artifacts](references/job-schema.md#tracking-and-recovery) before replaying work. Rebuild a missing plan from the confirmed agreement and available evidence.

## Completion checklist

Before dispatch, list tasks and acceptance steps as `- [ ]` in the job plan. Reconcile the list with the planner's tasks and dependencies before implementation. Include required review, integration, and final verification. Add corrections as unchecked work, mark `- [x]` when evidence meets the item's criteria, and reopen items invalidated by later findings. Record user-authorized scope removals separately.

After each result or blocker, reconcile the checklist and act on the next eligible item. When a report is needed, [yield for messages](#wait-for-messages). Declare completion once every required item has verified evidence and the requested work is accounted for. When human input is the only way forward, leave blocked items unchecked and report the blocker.

## Run the agreed job

1. **Start and verify one [watchdog](references/watchdog.md#orchestrator-setup)** before dispatching any task, including planning. Reuse it on resume. Keep it running through handoffs and waits, and [stop it](references/watchdog.md#stop-on-completion-or-a-human-blocker) on verified completion, cancellation, or a human blocker.
2. **Prepare the worker.** Use an approved panel or launch an approved slot through `hc`. Check its [worker record](references/workers.md#track-work-per-worker). Reuse context for related work and [verify a fresh conversation](references/workers.md#reuse-or-reset-context) for unrelated work.
3. **Dispatch and report.** Follow the [handoff rules](references/job-schema.md#handoff-rules) and copy the [assignment template](references/job-schema.md#assignment) into every outgoing message. Send essential context through `hc` and link an in-tree file for complex design. The worker completes the required reading and sends one verified outcome or blocker. Roles sharing a verified address transition locally.
4. **Review the exact candidate.** If the orchestrator owns review, it personally inspects the candidate against the criteria, runs the checks needed for judgment, and records its decision and evidence in the plan. Send `REVIEW_REQUEST` only to a different agent assigned as reviewer. Keep review pending until the evidence is sufficient. Route corrections to the artifact owner and advance approved candidates to integration.
5. **Verify and deliver.** The completion owner verifies the final result. The orchestrator checks the plan and delivers the result. Publishing and merging require user authorization.

Use the [progress and repetition rules](references/job-schema.md#progress-and-repetition) when review or execution stalls.

## Wait for messages

When eligible workers are busy and the approved slots are full, leave the slice pending and continue other confirmed duties. If the next action depends on a message, yield the turn and resume on the notification. The watchdog alone polls status. Do not invoke `hc wait` or send routine pings. Use targeted diagnosis after a lifecycle or delivery-failure notification. Confirm a reassignment or report a blocker if the team lacks an owner.

- On `WATCHDOG_RECONCILE`, [reconcile every worker](#reconcile-an-idle-job) before continuing the job.
- On `WATCHDOG_ORCHESTRATOR_WORKING`, stop polling workers and rely on incoming `hc` notification messages for results and blockers. Re-read this skill, keep implementation with the assigned workers, and yield the turn when the next action depends on a report.
- On `WATCHDOG_WORKER_ERROR`, inspect the named worker with the supplied `hc read` command. Match the worker to its current assignment and keep the checklist item pending. For a recoverable failure such as a transient API error, preserve completed work and send the worker a continuation from its last verified checkpoint. If that route is unavailable, follow the agreed reassignment or blocker process.

### Reconcile an idle job

Before dispatching more work or making a final job decision, account for every worker named in the reminder or recorded in the job plan. Match each worker's outstanding assignments against reports, checkpoints, and artifacts. Update the plan and worker records with verified outcomes, pending handoffs, or blockers. Include workers with no outstanding assignments.

An `idle` or `done` status alone leaves the assignment unverified. When a report is missing, check the available checkpoint and artifacts. If needed, inspect the specific worker's terminal once with `hc read` to diagnose the missing handoff and request the missing evidence. Resolve prior write ownership and uncertain delivery before replaying or reassigning an assignment.

Finish the full worker reconciliation before starting the next phase or dispatching a new slice. Keep unresolved handoffs and their dependent work pending. Then use the checklist to resume eligible work, yield until a needed report arrives, or record the final job decision.
