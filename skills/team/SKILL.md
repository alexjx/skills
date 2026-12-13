---
name: team
description: Coordinate a software engineering team through design, implementation, review, integration, and verification using Herdr.
disable-model-invocation: true
---

# Team

For a saved assignment use its opening and reply commands and the [assigned role](#roles). Legacy planners follow [Plan the job](#plan-the-job).

## Set up or resume a job

Start a Herdr job only when the user invokes `/team` or explicitly requests Herdr. Invoking `/team` authorizes Herdr use for that job. Delegate at least one substantial implementation outcome. Handle small standalone tasks in the current session.

Before initialization confirm the user's [role and model choices](references/assignments.md#staff-the-roles). Propose large, capable models for orchestration, design and review, and the smallest inexpensive tool-capable models that can handle the coding assignments, including local models. The orchestrator may also design, review, or both. Wait for open roles to be filled. On resume keep recorded designations and ask about ownership changes.

Follow the [job CLI](references/job-schema.md#job-cli) to initialize one manifest, ledger, Markdown plan and Team Server per goal. Record designations, then run `job start` in the orchestrator terminal before planning or resuming. It returns additional role guides. Consult `hc --skill` only for unfamiliar direct Herdr operations.

## Roles

| Role | Owns |
| --- | --- |
| Orchestrator | Requirements, planning, coordination, acceptance and closure |
| [Designer](references/roles/designer.md) | Implementation-ready blueprint covering architecture, components, interfaces, implementation and verification. Owns design revisions |
| [Coding worker](references/roles/worker.md) | Implementation, wiring, focused tests and fixes |
| [Reviewer](references/roles/reviewer.md) | Brief approval, candidate review, integration and essential checks |

## Plan the job

Preserve user instructions and clarifications, scope, outcomes and acceptance checks in the plan. Agree on concurrency and escalation. [Staff the roles](references/assignments.md#staff-the-roles), [declare outcomes](references/job-schema.md#manifest) and run `job scaffold` and `job lint`. [Verify Team Server readiness](references/team-server.md#orchestrator-setup) before dispatch.

On resume reconcile active handoffs, workers and write ownership from `job status --full`, saved messages and the plan before reassigning.

## Dispatch and verify

1. Use `job status` at startup and when newly `unlocked` stages or worker availability need clarification. Check [work item sizing](references/job-schema.md#work-item-sizing) and [prepare and dispatch](references/assignments.md#prepare-and-dispatch) eligible work. Finish local stages you own.
2. [Resolve handoffs](references/assignments.md#resolve-handoffs). Inspect attempts for stalled work and change approach or report the blocker. Coordinate [design revisions](references/assignments.md#design-questions-and-revisions) explicitly.
3. [Review and integrate](references/assignments.md#review-and-integrate) exact revisions. Worker reports are claims. Require independent reviewer checks and verify the integrated behavior against the user's requirements before acceptance. [Close workers and remove managed worktrees](references/assignments.md#close-a-worker) after verified integration and [complete the job](references/team-server.md#stop-on-completion-or-a-human-blocker). Publishing and merging require user authorization.

## Wait for messages

Dispatch eligible work before yielding. When progress depends on a worker, yield and resume on a report or [Team Server event](references/team-server.md#behavior-and-recovery). Skip `hc wait`, sleep and polling for worker results.
