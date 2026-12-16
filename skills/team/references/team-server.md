# Team Server

## Orchestrator setup

Run `job server start` to start or reuse this job's Herdr terminal. Every new server, including one reopened for inspection, needs the job's live orchestrator as its Herdr parent. An existing dashboard can outlive its parent. If status reports `parentless`, run `job server shutdown` and then `job server start` while the orchestrator is live.

Confirm `ready: true` before dispatch. Tell the user the returned terminal ID and how to inspect it with `hc attach <terminal>`. The orchestrator continues to receive instructions and make decisions. The dashboard displays this job and lets the operator stop its queue.

`job server status` distinguishes a live terminal from active monitoring. If the server exits unexpectedly, run `job server start` when resuming work. Orchestrator dispatch also starts a missing server. A deliberately paused server needs an explicit start. There is no independent restart process while every agent is idle.

## Inspect the job

From another console in the same Herdr session, run `job server attach` or `hc attach <terminal>`. The worker roster stays above the scrolling queue. Use Tab to change sections, Up/Down to select, Page Up/Down for a page and Home/End for the first or last row. Each section keeps its own selection through refreshes. Enter opens the selected worker or task. Esc returns to the overview. Detach with `Ctrl+\`.

Each delegated stage moves from awaiting acknowledgement to active work through `job ack`. A saved `job report` immediately changes the queue to reported, even if delivery needs reconciliation. The roster shows terminal activity independently. The queue shows reports first, then work in progress and ready tasks. [Waiting, blocked and deferred tasks](queue.md) stay visible alongside suspensions and verified candidates. Within each state, tasks keep queue order. Inspect a task for its scope, dependencies, readiness reason and assignment evidence. A ready task may still need an available worker. Use `job status --full` to check eligibility.

- If the orchestrator forgets to stop, press `x` in the overview and `y` to confirm. Any other key cancels. This has the same effect as `job queue stop`. If another job command holds the ledger lock, wait for it to finish and retry. Only the orchestrator can restart execution.
- Press `/` to filter tasks as you type. Search matches the task ID, context, action and acceptance criteria. Enter applies the search and Esc clears it.
- Press `f` to show or hide integrated outcomes and verified legacy items. Verified candidates awaiting review or integration stay visible. Progress always counts the full queue, even during search. Reopened or suspended work reappears automatically.
- The roster hides unused and released slots unless an assignment or worker change is pending. Inspect a worker for its current assignment. Inspect a queue item for prior assignments, reports and decisions. Each row shows the worker template or role, current state and active assignment. `SINCE` shows the local time Herdr reported the state. `ELAPSED` ticks every second. A dash indicates unavailable data. Narrow terminals prioritize elapsed time. Monitoring refreshes agent states at each poll. Paused dashboards retain the ledger without polling agents.
- Queue `ELAPSED` sums wall time from worker start to report across implementation attempts, including retries and corrections. It ticks during an open attempt and includes any pauses before the report. Time waiting for dispatch, review or integration is excluded. A dash means no attempt has started or the history is incomplete, such as an older assignment or recovery without a report.
- Open a task to see each delegated attempt's dispatch delay, worker time, resolution delay and total time from dispatch to resolution. Each interval appears once both events are recorded. Compare short worker times with the surrounding delays when evaluating assignment size. Delays can include waiting for an available orchestrator.
- In the reader, `]` and `[` jump between assignments, newest first. Press `r` for raw messages with protocol headers, setup instructions and reply commands. Use `job message <id>` for saved messages.

## Efficiency

Press `e` in the overview for job efficiency, `r` for raw data and Esc to return. Run `job efficiency` for the same JSON. The report reads the ledger without contacting workers.

- Count integrated outcomes, including each outcome in a shared integration. Handoffs include all saved delegated reports across roles and retries. Per-outcome figures divide job totals by integrated outcomes and include unfinished work.
- Review returns count retries classified as `review` and local `--review-finding` reopens. One return can contain several defects. Reopens count directly reopened outcomes. Inspect each retry reason and diagnosis in task history.
- Redispatch wait sums the intervals from a retry report to the next dispatch of that stage. Intervals can overlap or include useful work. Wall time runs from initialization to completion or now, including pauses.
- Worker reading volume counts guide and scoped blueprint characters sent inline or returned by explicit recovery. Repeats match path and content within retained sessions. Fresh contexts reset the comparison. Older assignments can lack readings, timings or classifications.

At closure, record measured cumulative job tokens per participating slot, including the lead. For example, `job usage coder-1 --tokens 82000 --source 'Pi job sessions, including cache reads'`. Include earlier sessions on that slot. Repeating a total replaces the observation. Use the same accounting for each provider and solo baseline. Omit unavailable counts. The CLI does not infer tokens from characters or terminal activity. Missing counts and observations predating later assignment activity suppress affected totals. A dash or JSON `null` means unavailable.

## Steering state

The dashboard starts in `standby` and refreshes the roster and backlog without sending reminders or consuming monitoring runtime. Adding jobs, loading guides and changing workers leave steering off. Only the orchestrator can run `job queue start` to begin supervision of unfinished work. Repeating the command during a run preserves the timers. A temporary idle turn while waiting for a report keeps the run active.

Run `job queue stop` when intentionally stopping execution. This blocks new dispatches and assignment retries, leaves the dashboard live, preserves assignments and suppresses all reminders. It does not interrupt workers. The display reflects changes at the next poll. Blocking the job, completing it, stopping the server or shutting it down also ends the run. After a pause or human blocker, restore server readiness and run `job queue start` when resuming execution. Standalone watchdogs monitor terminal errors without an assignment ledger.

Use `job server status` to distinguish the live dashboard from reminder delivery. `steering` shows whether the monitor can send reminders. When every unfinished branch depends on an explicitly blocked stage and no assignments or design revisions remain to reconcile, the server keeps observing the roster and suppresses all reminders. It displays `steering blocked` and automatically rechecks after a stage reopens or independent work appears. This leaves the job open. One blocked task leaves other branches running.

## Stop on completion or a human blocker

- After verified integration, [release workers](assignments.md#close-a-worker) and [remove managed worktrees](job-schema.md#task-directory-and-worktrees). Verify every requirement, sync linked rows and check off verified unlinked rows. Run `job complete --evidence 'verified revision and checks'`. The server checks the decision against the plan hash, stops monitoring and releases the orchestrator label.
- `job server stop` pauses monitoring without recording a decision. Completion, blocking and pausing all leave the dashboard available. Keep the dashboard open during normal pauses, blockers and completion. Reserve `job server shutdown` for an explicit exit or recovery. Starting a completed or blocked job's server again opens it for inspection without dispatching reminders.

Before blocking the whole job, check `job status --full` and `job queue list`. Reconcile active assignments and confirm that no independent implementation, local stage, review or integration can advance. [Trace prerequisites](queue.md#discover-and-schedule-prerequisites) for every stalled branch and schedule anything the team can deliver. Try authorized alternatives. Record the external input for each affected stage with [the assignment or stage command](assignments.md#resolve-handoffs). The script rejects a job block while any nondeferred stage with satisfied dependencies lacks a recorded blocker, even if no worker is currently free. Document the investigation and ask for the indispensable input.

```sh
job block --evidence '<specific resource, permission or decision needed>' \
  --prerequisites '<what was checked and why the team cannot supply it>' \
  --alternatives '<authorized approaches examined and why each fails>'
```

Preserve ownership and worktrees. After the input arrives and `job server status` shows `blocked`, run `job server clear-block` and `job server start`. Reopen affected stages with evidence, refresh eligibility and run `job queue start` to resume authorized work.

## Behavior and recovery

- **`TEAM_SERVER_RECONCILE`** follows team inactivity. An idle orchestrator can also get a reminder while other workers are busy when delivery needs inspection, a report needs reconciliation, a local stage can advance or a delegated stage has eligible capacity. Follow the suggested action in context. Reconcile recorded reports. Leave worker recovery to the server. Check delivery evidence when ownership or receipt is unclear.
- **`TEAM_SERVER_ORCHESTRATOR_WORKING`** follows continuous working status. Reconcile recorded reports, dispatch eligible work and finish local work. Use incoming messages without polling. Yield only when all further progress depends on reports. Recent Herdr messages can defer this reminder.
- **`TEAM_SERVER_WORKER_ERROR`** informs the lead when Herdr reports `error` for a worker with an open assignment. It identifies the assignment and terminal and provides a command to inspect the failure. One alert covers a continuous error, including across server restarts. A fresh error after recovery can alert again. Worker reminders continue independently. Idle turns, unanswered reminders and failed reminder delivery never trigger error alerts.
- **`TEAM_SERVER_WORKER_RECONCILE`** goes only to the assigned worker, including delegated designers and reviewers. After `idle_seconds` in idle, done or error state, the server reminds the worker to recall its target and to-do list from memory and continue. After all feasible work, the worker may use `job report` to ask the lead for a missing outside prerequisite or a ruling on an evidence-backed scope conflict. The reminder count never justifies a block. It repeats without an attempt limit or escalation. Continuous inactivity requires a fresh idle interval and at least `cooldown_seconds` between attempts, including after failed or uncertain delivery. Working again resets the cooldown.
- A report, resolution, suspension, drain, queue pause or changed assignment stops reminders. Missing, exited or blocked terminals cannot receive reminders. The server waits for a valid live route and keeps the status visible. Waiting on an assignment alone never triggers a lead notification. Independent lead actions such as reconciling reports still apply.
- `max_reminders` limits idle reminders to the lead only. The monitoring timeout pauses while the queue has open, delivered worker assignments.

A finished orchestrator or expired monitoring interval leaves the job incomplete. Set timings in the generated server config before launch. Keep the configuration and state while the core and orchestrator terminal match. If either changes, preserve the old ledger and reconcile outstanding work before initializing a fresh run at a new manifest path. Carry verified artifacts forward as inputs.

Older manifests with `watchdog_config` and saved `job watchdog` commands remain readable. Existing standalone monitors retain their original exit behavior and general job reminders. Start the Team Server after the legacy monitor exits to use the dashboard.

## Verification

Run `uv run --no-project tests/integration_herdr.py` from the skill directory after changing server or job commands. It uses an isolated Herdr session.
