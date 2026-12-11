---
name: herdr-orchestrator
description: Coordinate explicitly requested Herdr jobs from worker assignment through review, integration, and closure.
disable-model-invocation: true
---

# Herdr orchestrator

If a saved assignment points here, use the [guide for your assigned role](#roles) and the reply command from that assignment. For a saved planner assignment, use [Plan the job](#plan-the-job).

## Set up or resume a job

Start a Herdr job only when the user explicitly asks to use Herdr. Every job assigns substantive work to at least one worker. Use Herdr for one substantial assignment or several independent assignments that can run in parallel. Handle a small standalone task in the current session.

Before initializing a new job, explicitly ask the user to designate the orchestrator, designer, reviewer, and coding workers. The user may name the orchestrator as designer, reviewer, or both. Wait for the user to fill any open roles before starting. On resumption, use the recorded designations and ask about any change in ownership.

Read `hc --skill` for command usage and follow [Wait for messages](#wait-for-messages) for Herdr job coordination. Record the user's role choices in the [job manifest](references/job-schema.md#manifest), then run `job start` in the orchestrator terminal before planning or resuming coordination. Keep one job ID, manifest, ledger, Markdown plan, and watchdog for the user's goal.

## Roles

| Role | Owns |
| --- | --- |
| Orchestrator | Requirements, planning, dispatch, and job completion. Takes design or review duties when designated. |
| [Designer](references/roles/designer.md) | Architecture, interfaces, components, data flow, workflows, and scoped implementation blueprints. |
| [Coding worker](references/roles/worker.md) | Implementation, wiring, tests, and requested code fixes. |
| [Reviewer](references/roles/reviewer.md) | Brief approval, candidate review, integration, and verification. |

## Plan the job

Record the original requirements, outcomes, scope, and acceptance checks. Agree on concurrency and escalation. [Staff the approved slots](references/assignments.md#staff-the-roles) and record assignment dependencies in the manifest. [Verify watchdog readiness](references/watchdog.md#orchestrator-setup) before dispatch.

On resumption, use `status`, the plan, and saved messages to reconcile open handoffs and write ownership before reassigning work.

## Dispatch and verify

1. Run `status` at job start, after each report, and on recovery. Check [work item sizing](references/job-schema.md#work-item-sizing) before accepting a plan or dispatching a new or revised item.
2. [Complete design, verify the blueprint, and dispatch approved coding briefs](references/assignments.md#prepare-and-dispatch). Refill eligible slots as work becomes ready.
3. [Resolve handoffs](references/assignments.md#resolve-handoffs), route [open design decisions](references/assignments.md#design-questions-and-revisions) to the designer, and [review and integrate](references/assignments.md#review-and-integrate) the exact candidate. If `status` reports stalled work, inspect prior attempts and change approach or report the blocker.
4. After verified integration, [close workers](references/assignments.md#close-a-worker) and follow the [completion procedure](references/watchdog.md#stop-on-completion-or-a-human-blocker). Publishing and merging require user authorization.

## Wait for messages

Finish unblocked reviews you own and dispatch eligible work before yielding. When progress depends on a worker, yield and resume on the next worker report or watchdog notification. Skip `hc wait`, sleep, and polling for worker results. Follow the [recovery steps for each watchdog event](references/watchdog.md#behavior-and-recovery).
