---
name: herdr-orchestrator
description: Set up or resume local multi-agent jobs with herdr-core (hc) by confirming responsibilities, workflow, and handoffs and coordinating execution, review, and completion.
---

# Herdr orchestrator

Only the orchestrator dispatches work. Keep one job ID, [job manifest and ledger](references/job-schema.md), Markdown plan, and watchdog for the user's goal.

## Execute your assignment

1. Follow `Read first`. Check the sender, receiving role, and permitted scope against the job plan and [role definitions](references/job-schema.md#role-execution). Report `BLOCKED` for missing inputs or a role or scope conflict.
2. Do the assigned work yourself. Planners and designers own all investigation, drafting, and decisions for their assignments. Apply this rule when following other skills or examples from `hc --skill`.
3. Write the outcome and run the reply command supplied in your assignment. Include the result, exact artifact or revision, checks, and a `Skills read` section listing the material you actually read. Start a blocker with `BLOCKED` and name the input needed. End the turn after delivery is confirmed.

## Set up or resume a job

Run `hc --skill`. Use the [job CLI](references/job-schema.md#job-cli) to initialize or load the job. Agree on roles, workspaces, scopes, concurrency, acceptance criteria, escalation, and launch or reset permissions. Record the user's decisions in the plan and the approved slots and dependencies in the manifest.

Size assignments using [work item sizing](references/job-schema.md#work-item-sizing). For coding slices, default to planning and design → implementation → review → integration. Follow the plan's named review owner when setting up or resuming the job. Create a reviewer work item only when the plan assigns that review to a worker. Record the required phase dependencies. Leave unstaffed work pending. Use [worker commands](references/workers.md) to bind or launch approved slots and record verified context.

Start or reuse the [watchdog](references/watchdog.md#orchestrator-setup) before dispatch. Resume from `status`, the plan, and the saved messages. Reconcile unresolved handoffs and write ownership before reassigning work.

## Dispatch and verify

1. Run `status` at job start, after each report, and on recovery. Dispatch ready independent items that match the plan's ownership, prerequisites, and limits. Refill freed slots in the same turn.
2. Inspect the exact artifact or revision and evidence in each worker outcome. Check work item sizing before accepting a plan. Use `resolve` to record the decision and make verified inputs available to dependent assignments. Route corrections to their owners.
3. When the plan names you as review owner, personally inspect the exact candidate, run the checks needed for judgment, and record the revision, verdict, findings, and evidence in the plan. When the plan assigns a worker to review, dispatch the exact candidate, criteria, and evidence to that worker and verify the returned verdict applies to that candidate. When review is required, advance to integration only after the named owner approves the revision. Have the integration owner verify the result and record the integrated revision.
4. Update the checklist with `sync-checklist` for linked rows and verified evidence for any additional acceptance checks. Use `reopen` when evidence becomes invalid. After two unresolved rounds without progress, inspect prior attempts and change approach or report the specific blocker.
5. Verify the final result, then record `complete` with the verification evidence. Publishing and merging require user authorization.

## Wait for messages

Dispatch ready work and complete any unblocked review you own before yielding. Let the watchdog poll. Resume on the next notification when further progress depends on a worker. Leave blocked items pending, and record `block` if only human input can advance the job.

- On `WATCHDOG_RECONCILE`, use `status` to account for every worker. Check pending reports, checkpoints, and artifacts before treating an inactive worker's assignment as complete. Inspect missing delivery with one targeted `hc read` when needed. Finish reconciliation before dispatch or delivery.
- On `WATCHDOG_ORCHESTRATOR_WORKING`, stop polling. Hand off code work with verified checkpoints and dispatch ready items. If all workers are inactive, reconcile first. Yield when the next action depends on a report.
- On `WATCHDOG_WORKER_ERROR`, use the supplied `hc read` command to inspect the failed worker. Preserve completed work and recover from the verified checkpoint or follow the agreed reassignment process.
