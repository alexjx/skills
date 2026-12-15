---
name: team
description: Coordinate a software engineering team through design, implementation, review, integration, and verification using Herdr.
disable-model-invocation: true
---

# Team

For every delegated stage, run the supplied `job ack` before work and `job report` at handoff. Work from the inline brief and retained context. Only the job CLI updates the ledger. A chat message, file or terminal state cannot advance the workflow. Legacy planners follow [Plan the job](#plan-the-job).

## Set up or resume a job

Start a Herdr job only when the user invokes `/team` or explicitly requests Herdr. Invoking `/team` authorizes Herdr use for that job. Delegate at least one substantial implementation outcome. Handle small standalone tasks in the current session.

Before initialization confirm the user's [role and model choices](references/assignments.md#staff-the-roles). Propose large, capable models for orchestration, design and review, and the smallest inexpensive tool-capable models that can handle the coding assignments, including local models. The orchestrator may also design, review, or both. Wait for open roles to be filled. On resume keep the recorded role choices and template permissions. Within those permissions use [worker commands](references/workers.md) to change capacity or switch providers as directed.

Follow the [job CLI](references/job-schema.md#job-cli) to initialize one manifest, ledger, Markdown plan and Team Server per goal. Use `job templates` to discover Herdr clients. Record the user-approved template names per role and the design and review owners, then run `job start` in the orchestrator terminal before planning or resuming. It returns additional role guides. Consult `hc --skill` only for unfamiliar direct Herdr operations.

## Roles

| Role | Owns |
| --- | --- |
| Orchestrator | Requirements, planning, assignment sizing, coordination, acceptance and closure |
| [Designer](references/roles/designer.md) | Implementation-ready blueprint covering architecture, components, interfaces, implementation and verification. Owns design revisions |
| [Coding worker](references/roles/worker.md) | Implementation, wiring, focused tests and fixes |
| [Reviewer](references/roles/reviewer.md) | Brief approval, candidate review, integration and essential checks |

## Plan the job

Preserve user instructions and clarifications, scope, outcomes and acceptance checks in the plan. Agree on concurrency and escalation.

Before finalizing the [execution queue](references/queue.md), review [work item sizing](references/job-schema.md#work-item-sizing). Start with cohesive implementation responsibilities and attach all applicable acceptance checks. Consolidate adjacent assignments to reduce repeated context loading, worker communication, review cycles and integration overhead. Account for both coding worker and reviewer capacity. Prefer fewer autonomous assignments when splitting offers little measurable benefit.

[Staff the roles](references/assignments.md#staff-the-roles), [declare outcomes](references/job-schema.md#manifest) and run `job scaffold` and `job lint`. [Verify Team Server readiness](references/team-server.md#orchestrator-setup) before dispatch.

Maintain the queue as the implementation plan. Give each outcome a design, write scope, brief and acceptance checks. At dispatch, choose an eligible worker using the [context isolation rules](references/assignments.md#worker-context-isolation). Prefer a new session for independent assignments. Use the CLI for live queue and worker changes so the server picks them up without a restart. When the user changes a blueprint, [register the revision](references/assignments.md#design-questions-and-revisions) immediately.

On resume reconcile active handoffs, workers and write ownership from `job status --full`, saved messages and the plan before reassigning.

## Dispatch and verify

As orchestrator, run `job queue start` before the first dispatch or an authorized resume. A stopped queue rejects dispatch and assignment retries. If the user stops the queue from the dashboard, respect the pause and wait for permission to resume. Run `job queue stop` when intentionally stopping work. Leave the run active while waiting for reports.

1. Use incoming reports and server hints first. Check [`job status --next`](references/queue.md) for pending decisions and eligible work. Use the full queue for planning or investigation. Before implementation dispatch, confirm the selected worker can fit the brief, readings and necessary code in context with room to edit and test. Then [prepare and dispatch](references/assignments.md#prepare-and-dispatch) eligible work. Finish local stages you own.
2. [Resolve handoffs](references/assignments.md#resolve-handoffs). Route each coding worker’s `DESIGN QUESTION` to the designated designer. Investigate every worker `BLOCKED` report. If a worker stopped with authorized steps remaining, resolve as `retry` with the next concrete action and redispatch. On a [worker recovery alert](references/team-server.md#behavior-and-recovery), reconcile the assignment and resume unfinished work. Use newly unlocked stages from the resolution. When the next action is unclear, refresh `job status --next`. Dispatch ready independent work up to the concurrency limit and advance local stages before yielding.
3. [Review and integrate](references/assignments.md#review-and-integrate) exact revisions. Worker reports are claims. Require independent reviewer checks and verify the integrated behavior against the user's requirements before acceptance. [Close workers and remove managed worktrees](references/assignments.md#close-a-worker) after verified integration and [complete the job](references/team-server.md#stop-on-completion-or-a-human-blocker). Publishing and merging require user authorization.

## Before declaring a blocker

Trace the missing capability against the user objective, approved architecture and actual code. A worker's brief limits that assignment. The orchestrator owns the whole objective. Resolve routine details within those boundaries. Refer unresolved design decisions to the designated designer. Escalate changes to product requirements, major architecture, external commitments or authorization.

If the team can deliver a missing prerequisite within the approved objective, [schedule it and update dependencies](references/queue.md#discover-and-schedule-prerequisites). Keep dependent work waiting and continue independent branches. Reserve a stage block for a specific external resource, permission or human decision. Use the [job-wide blocking gate](references/team-server.md#stop-on-completion-or-a-human-blocker) only after checking every branch, missing prerequisite and authorized alternative.

## Wait for messages

Register all in-scope implementation jobs in the queue. Run `job queue check` before reporting a finished queue. An empty dispatch list can conceal waiting, deferred, blocked or unreviewed work. Keep the server running for inspection. Use `job server stop` to pause roster polling as well. Only when every remaining authorized step depends on a worker, yield and resume on a report or [Team Server event](references/team-server.md#behavior-and-recovery). Skip `hc wait`, sleep and polling for worker results.
