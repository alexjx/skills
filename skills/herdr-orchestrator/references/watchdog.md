# hc watchdog

## Orchestrator setup

Use `job watchdog start` to start or reuse the watchdog. Before dispatch, confirm that `job watchdog status` returns `ready: true`. `bind` and `launch` label workers for monitoring. Leave exited workers on the roster until reconciled.

Reuse the watchdog configuration and state while the recorded core and orchestrator terminal still match. If either changes, preserve the old ledger and reconcile outstanding work from its records and artifacts. Initialize a fresh run at a new manifest path with the same job ID. Carry forward verified artifacts as inputs and replace obsolete checklist links with evidence in the plan.

## Stop on completion or a human blocker

- Verify the final result against every current user requirement recorded in the plan. Sync linked checklist rows and check off verified unlinked rows. Run `job complete --evidence 'verified revision and checks'`. The job tool checks the ledger and the watchdog verifies the completed checklist against its recorded hash. On successful exit it releases the orchestrator run label for the next job. A human blocker preserves ownership for resumption.
- Run `job block --evidence 'specific human input needed'` when only human input can advance the job. After the watchdog exits and the blocker is resolved, run `job watchdog clear-block`, then `job watchdog start`.
- Run `job watchdog stop` to cancel monitoring. Check the terminal and recorded decision with `job watchdog status` and `job status`.

## Behavior and recovery

- **`WATCHDOG_RECONCILE`** arrives after the orchestrator and all monitored workers stay inactive for the idle interval. Use `job status --full` to account for each worker, including exited workers. Check reports, checkpoints, and artifacts and use a targeted `hc read` for missing delivery evidence. Reconcile before dispatching or recording a job decision.
- **`WATCHDOG_ORCHESTRATOR_WORKING`** follows continuous working status. Skip `hc wait` and polling for worker results. Hand off implementation to assigned workers with verified checkpoints and dispatch eligible work. Reconcile first if all workers are inactive. Yield when the next action depends on a report and resume on the next notification.
- **`WATCHDOG_WORKER_ERROR`** runs independently of the timers. Use the supplied `hc read` command to diagnose the error. Reconcile the assignment and apply the [worker recovery and closure rules](assignments.md#close-a-worker).

Use `hc read <watchdog>` for status changes and reminder delivery. A recent `<hc` message can defer the working reminder. A finished orchestrator or an expired watchdog leaves the job incomplete. For timing defaults and standalone options, see `Config` and `hc_watchdog.py --help`. Change timings in the generated configuration before launch.

## Verification

Run the [isolated Herdr integration test](../tests/integration_hc.py) with `uv run --no-project` after changing the watchdog or job commands.
