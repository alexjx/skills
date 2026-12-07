# hc watchdog

## Orchestrator setup

Use the [job CLI](job-schema.md#job-cli) to start or reuse the watchdog. Before any dispatch, confirm that `watchdog status` returns `ready: true`. It verifies the watchdog's initial monitoring output and required terminals. `bind` and `launch` label workers for monitoring. Leave exited workers on the roster until reconciled.

On restart, use the same config and state. Timers start with fresh observations and reminder history persists. If the original orchestrator exited or the core changed, recover the plan and create a fresh watchdog configuration with a new run ID for the live orchestrator.

## Stop on completion or a human blocker

- Run `job sync-checklist` and finish verification on the Markdown checklist, then run `job complete --evidence 'verified revision and checks'`. The job tool checks the ledger and watchdog verifies that the complete Markdown checklist still has the recorded hash.
- Run `job block --evidence 'specific human input needed'` when only human input can advance the job. After the watchdog exits and the blocker is resolved, run `job watchdog clear-block`, then `job watchdog start`.
- Run `job watchdog stop` to cancel monitoring. Check the terminal and recorded decision with `job watchdog status` and `job status`.

## Behavior and recovery

- `WATCHDOG_RECONCILE` fires when the orchestrator is idle or done and all monitored workers are idle, done, or finished for the configured idle interval. It names the workers, including those that exited. Verify their assignments and evidence before closing them.
- `WATCHDOG_ORCHESTRATOR_WORKING` becomes eligible after continuous working status. A message starting with `<hc` in the last three recognizable prompts defers the steer. A working full-screen agent may expose only its visible screen. The attempt persists across restarts and rearms after a known transition out of working.
- `WATCHDOG_WORKER_ERROR` identifies a worker that reported an error and includes a targeted `hc read` command. It runs independently of both timers.

Use `hc read <watchdog>` for role counts, status changes, and reminder delivery. A finished orchestrator or watchdog expiry leaves the job incomplete. The standalone `hc_watchdog.py --help` entry point remains available for existing setups. To adjust timings for a new run, edit the generated config before launch. Defaults come from `Config` in the script.

## Verification

Run the [isolated Herdr integration test](../tests/integration_hc.py) with `uv run --no-project` after changing the watchdog or job commands.
