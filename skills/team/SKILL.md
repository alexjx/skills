---
name: team
description: Coordinate a software engineering team through design, implementation, review, integration, and verification using Herdr.
disable-model-invocation: true
---

# Team

For Herdr assignments, run the supplied `job ack` before work and `job report` at handoff. Work from the inline brief and retained context. Never send direct progress updates. Only the job CLI updates the ledger. Ignore informal worker messages without a report. Temporary review subagents return findings to the lead and have no Herdr assignments.

## Plan the job

Start a Herdr job only for `/team` or an explicit Herdr request. Invoking `/team` authorizes Herdr use for that job. Handle small standalone tasks in the current session.

For a new job, [review the supplied design](references/design.md) **before staffing or starting Herdr**. Usually the user has already finished planning. Consolidate the existing specification and tickets and resolve routine gaps from the code. Use Matt Pocock’s planning skills only for missing planning work. A planning-only request ends here.

## Set up or resume a job

The technical lead is the orchestrator and owns design, implementation review, integration and acceptance. Use a capable lead and inexpensive tool-capable [coding workers](references/roles/worker.md), including local models. Confirm unresolved [model, template and capacity choices](references/assignments.md#staff-the-roles). Delegate at least one substantial implementation outcome. Temporary fresh-context reviewers need no permanent slot.

Follow the [job CLI](references/job-schema.md#job-cli) to initialize the plan, manifest, ledger and Team Server. Discover clients with `job templates`, record authorized coder templates and [declare contracts and outcomes](references/job-schema.md#manifest). Run `job start` to load the lead’s design and review guides, then `job scaffold` and `job lint`. [Verify server readiness](references/team-server.md#orchestrator-setup) before dispatch. Consult `hc --skill` for unfamiliar direct Herdr operations.

On resume use the recorded job version, staffing, template permissions and approvals. Run `job start` and reconcile active assignments, saved messages, pending revisions and write ownership with `job status --full` before reassigning. Preserve [legacy stages](references/job-schema.md#existing-jobs). Use [worker commands](references/workers.md) for capacity or provider changes within permissions.

## Prepare a batch

1. Obtain [independent design review](references/roles/reviewer.md#review-shared-design) for each shared contract, including supplied designs. The lead records approval. Reuse unchanged approvals. Immediately [suspend affected work](references/assignments.md#design-revisions) when the design changes.
2. [Size cohesive outcomes](references/job-schema.md#work-item-sizing) and prepare [detailed blueprints](references/roles/designer.md) against integrated code. Preview and verify [each worker’s slice](references/assignments.md#prepare-and-dispatch). Keep consequential decisions with the lead and local coding choices with workers.
3. During execution prioritize reports, review and integration. Dispatch prepared work as prerequisites integrate if its blueprint still applies, even while unrelated workers are busy. Hold stale work. Return to preparation for new design when current execution and review work has drained. Avoid interleaving speculative design with incoming reviews.

## Dispatch and verify

As orchestrator, run `job queue start` before the first dispatch or an authorized resume. A stopped queue rejects dispatch and assignment retries. If the user stops the queue from the dashboard, respect the pause and wait for permission to resume. Run `job queue stop` when intentionally stopping work. Leave the run active while waiting for reports.

1. Use incoming reports and server hints first. Check [`job status --next`](references/queue.md) for pending decisions and eligible work. Use the full queue for planning or investigation. Before implementation dispatch, confirm the selected worker can fit the brief, readings and necessary code in context with room to edit and test. Then [prepare and dispatch](references/assignments.md#prepare-and-dispatch) eligible work. Finish local stages you own.
2. [Resolve handoffs](references/assignments.md#resolve-handoffs). Route `READY` with `job review <assignment-id>` to the lead for [candidate review](references/roles/reviewer.md#review-the-result). Investigate genuine missing prerequisites. The server reminds stopped assignees directly until they report. Leave active assignments with their owners. On retry, preserve the complete outcome and authorize work through acceptance. After two consecutive handoffs on a stage without a new decision, dependency or review finding, diagnose and correct the cause before redispatch. Advance newly unlocked and independent work up to the concurrency limit before yielding.
3. [Review and integrate](references/assignments.md#review-and-integrate) exact revisions. Use fresh-context review by default. The lead verifies planned checks and owns acceptance. After verified integration, [update the originating tickets](references/assignments.md#review-and-integrate). Bring unplanned edge cases to the user separately without delaying acceptance or adding work. [Close workers and remove managed worktrees](references/assignments.md#close-a-worker) after verified integration and [complete the job](references/team-server.md#stop-on-completion-or-a-human-blocker). Publishing and merging require user authorization.

## Before declaring a blocker

Trace the missing capability against the user objective, approved architecture and actual code. A worker's brief limits that assignment. The orchestrator owns the whole objective. Resolve routine details within those boundaries. Keep routine implementation choices with the worker. Escalate changes to product requirements, major architecture, external commitments or authorization.

If the team can deliver a missing prerequisite within the approved objective, [schedule it and update dependencies](references/queue.md#discover-and-schedule-prerequisites). Keep dependent work waiting and continue independent branches. Reserve a stage block for a specific external resource, permission or human decision. Use the [job-wide blocking gate](references/team-server.md#stop-on-completion-or-a-human-blocker) only after checking every branch, missing prerequisite and authorized alternative.

## Waiting and closure

Register all in-scope implementation jobs in the queue. Run `job queue check` before reporting a finished queue. An empty dispatch list can conceal waiting, deferred, blocked or unreviewed work. Keep the server running for inspection. Use `job server stop` to pause roster polling as well. Only when every remaining authorized step depends on a worker, yield and resume on a report or [Team Server event](references/team-server.md#behavior-and-recovery). Skip `hc wait`, sleep and polling for worker results.

At closure [record available usage and run `job efficiency`](references/team-server.md#efficiency). Compare similar solo work under equivalent acceptance checks and token accounting. Weigh tokens per accepted outcome and elapsed time alongside findings and reopens. Flag missing data and protocol changes before drawing conclusions.
