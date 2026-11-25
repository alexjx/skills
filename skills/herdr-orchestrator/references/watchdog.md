# hc watchdog

Use one watchdog across all phases. Its messages use the watchdog `run_id` in `Job/item`. Requires local POSIX execution, `hc`, `uv`, Python's standard library, and shared files.

## Orchestrator setup

Before dispatching any work, including planning:

- Verify the orchestrator is live on the recorded core and within the [project prefix](local-agents.md#verify-locality-before-delivery).
- Create `.agents/tasks/<job-id>/` and the config below. Choose a unique run ID and record it with the config path in the job plan.
- Apply `hc label <address> watchdog-job=<run-id>` to the orchestrator and workers. Label new workers before dispatch so the watchdog discovers them.
- Launch the watchdog and record its terminal ID. With `hc get --json` and `hc read`, confirm the watchdog is live in scope, logs `started` then `agents`, and has known statuses for required agents with no errors.

On resume, verify the existing watchdog and recover failures before dispatch. Follow the [notification handling rules](../SKILL.md#wait-for-messages).

## Configuration

Save as `.agents/tasks/<job-id>/watchdog.json`, replacing example identities and paths:

```json
{
  "run_id": "job-42-run-1",
  "core_id": "<core.id from hc server status>",
  "orchestrator": "t58",
  "agents": ["t58"],
  "label": "watchdog-job=job-42-run-1",
  "cwd_prefix": "/project",
  "plan": "/project/.agents/plans/job-42.md",
  "completion": "/project/.agents/tasks/job-42/complete.json",
  "state": "/project/.agents/tasks/job-42/watchdog-state.json"
}
```

Keep the orchestrator in `agents` and the watchdog out. Use the label for replaceable workers, including exited workers awaiting reconciliation. After reconciling a worker, verify its label and remove it with `hc label <worker> watchdog-job=`. Update the config first if the worker is listed in `agents`.

For config or core changes, stop the old watchdog, use a new run ID, label, state, and decision, and relabel remaining participants. Keep the job ID and plan.

Use the plan's canonical `cwd_prefix`. Legacy configs without it require matching live directories.

Use distinct absolute paths for config, plan, state, and decision (`completion`). Start with no decision file. Defaults are 10-second samples, 60 seconds idle, 30 minutes orchestrator working, a 300-second idle retry cooldown, and three attempts per idle episode. CLI calls time out after 75 seconds and the watchdog expires after 24 hours. The idle threshold must allow at least two polling intervals.

## Launch and resume

Launch the watchdog within the project prefix. Substitute the recorded orchestrator terminal ID for `--parent` and use actual absolute paths.

```sh
hc run --bg --parent t58 --cwd /project --name job-42-watchdog --label watchdog-job=job-42-run-1 uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py run --config /project/.agents/tasks/job-42/watchdog.json
```

After failure or expiry, restart with the same config and state. Timers restart from fresh observations and reminder history persists. For a resolved human blocker, run `clear-block --config <path>` first, then relaunch.

## Stop on completion or a human blocker

For job success, verify the final result, check every required plan item, and resolve all active assignments before running:

```sh
uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py complete --config /project/.agents/tasks/job-42/watchdog.json --evidence 'Final commit <SHA>; required checks passed'
```

Keep the completed plan intact. The decision records its hash.

When human input is the only way to advance the job, record the pending work and input needed, then run:

```sh
uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py block --config /project/.agents/tasks/job-42/watchdog.json --evidence 'User must approve access to the deployment account'
```

On exit notification, confirm the state outcome. Verified completion exits 0. A human blocker exits 2 with outcome `blocked`. For cancellation or failed shutdown, stop only the recorded watchdog with `hc kill <recorded-watchdog-id>` and record the reason.

## Behavior and recovery

- `WATCHDOG_RECONCILE` fires after all monitored agents, including the orchestrator, stay `idle` or `done` for `idle_seconds`. Other states, membership changes, and detected turn changes reset the timer. Any `working` agent resets the idle attempt budget. A definite pre-delivery rejection can retry after cooldown. Accepted or uncertain sends wait for orchestrator activity before rearming.
- `WATCHDOG_ORCHESTRATOR_WORKING` fires once per continuous `working` interval after `orchestrator_working_seconds`, regardless of worker status. The attempt persists across restarts. A known transition out of `working` rearms it.
- `WATCHDOG_WORKER_ERROR` alerts an `idle`, `done`, or `working` orchestrator with the affected worker and a targeted `hc read` command. It runs independently of both timers. A definite pre-delivery rejection remains eligible. After an attempt, suppression persists until the worker leaves `error`.

Use lifecycle notifications for supervision. On failure, inspect `hc read <watchdog>` and the state file. `idle_reminder_suppressed` reports cooldown, attempt limit, or pending delivery. Inspect delivery before clearing `pending` with the watchdog stopped. Preserve state and the user's core while diagnosing. Runtime expiry leaves the job incomplete.

## Integration verification

The [integration test](../tests/integration_hc.py) uses synthetic agents and an isolated Herdr core. Run it with `uv run --no-project` when changing the watchdog.
