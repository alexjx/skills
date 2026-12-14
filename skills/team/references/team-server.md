# Team Server

## Orchestrator setup

Run `job server start` to start or reuse this job's Herdr terminal. Every new server, including one reopened for inspection, needs the job's live orchestrator as its Herdr parent. An existing dashboard can outlive its parent. If status reports `parentless`, run `job server shutdown` and then `job server start` while the orchestrator is live.

Confirm `ready: true` before dispatch. Tell the user the returned terminal ID and how to inspect it with `hc attach <terminal>`. The orchestrator continues to receive instructions and make decisions. The dashboard only displays this job.

`job server status` distinguishes a live terminal from active monitoring. If the server exits unexpectedly, run `job server start` when resuming work. Orchestrator dispatch also starts a missing server. A deliberately paused server needs an explicit start. There is no independent restart process while every agent is idle.

## Inspect the job

From a separate console in the same Herdr session, run `job server attach` or `hc attach <terminal>`. Use Up/Down to select an agent or outcome, Tab to switch sections, Enter to inspect and Page Up/Down to scroll. Esc returns to the overview. Detach with `Ctrl+\`.

The overview hides integrated outcomes and verified legacy items by default. Press `f` to show or hide finished work. Progress always counts the full job. Reopened work reappears automatically, and all agents stay visible.

Agent rows show the local time Herdr reported the current state under `SINCE` and its duration under `ELAPSED`. Durations tick every second. State changes appear at the next monitoring poll. A dash means no usable timestamp is available. Narrow terminals prioritize elapsed time. Paused dashboards retain the ledger and do not poll agents.

The inspector shows the newest assignment first, with decisions, reports and the saved brief above older session events. Press `]` for the next section and `[` for the previous one. Press `r` to switch between the reader and raw messages, including protocol headers, setup instructions and reply commands. Use `job status --full` for dispatch eligibility and `job message <id>` for saved messages.

## Stop on completion or a human blocker

- After verified integration, [release workers](assignments.md#close-a-worker) and [remove managed worktrees](job-schema.md#task-directory-and-worktrees). Verify every requirement, sync linked rows and check off verified unlinked rows. Run `job complete --evidence 'verified revision and checks'`. The server checks the decision against the plan hash, stops monitoring and releases the orchestrator label.
- Run `job block --evidence 'specific human input needed'` when only human input can advance the job. Preserve ownership and worktrees. Once `job server status` shows `blocked` and the blocker is resolved, run `job server clear-block`, then `job server start`.
- `job server stop` pauses monitoring without recording a decision. Completion, blocking and pausing all leave the dashboard available. Use `job server shutdown` to exit the process. Starting a completed or blocked job's server again opens it for inspection without dispatching reminders.

## Behavior and recovery

- **`TEAM_SERVER_RECONCILE`** follows team inactivity. Use `job status --full` to account for each worker, including exited workers. Check reports, checkpoints and artifacts. Use targeted `hc read` for missing delivery evidence.
- **`TEAM_SERVER_ORCHESTRATOR_WORKING`** follows continuous working status. Reconcile idle workers first, dispatch eligible work and yield when progress depends on a report. Recent Herdr messages can defer this reminder.
- **`TEAM_SERVER_WORKER_ERROR`** runs independently of the timers. Inspect the reported terminal and follow [worker recovery](assignments.md#close-a-worker).

A finished orchestrator or expired monitoring interval leaves the job incomplete. Set timings in the generated server config before launch. Keep the configuration and state while the core and orchestrator terminal match. If either changes, preserve the old ledger and reconcile outstanding work before initializing a fresh run at a new manifest path. Carry verified artifacts forward as inputs.

Older manifests with `watchdog_config` and saved `job watchdog` commands remain readable. Existing standalone monitors retain their original exit behavior and `WATCHDOG_*` reminders. Start the Team Server after the legacy monitor exits to use the dashboard.

## Verification

Run `uv run --no-project tests/integration_herdr.py` from the skill directory after changing server or job commands. It uses an isolated Herdr session.
