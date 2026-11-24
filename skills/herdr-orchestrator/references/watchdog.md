# hc watchdog

The orchestrator MUST configure, launch, supervise, and stop one watchdog for the job. The watchdog polls agent status and notifies the orchestrator when a worker reports an error, the team is inactive, or the orchestrator has been working for too long.

Use one watchdog across the job's tasks and phases. Its reminders put `run_id` in `Job/item`. Record that ID in the plan to match reminders to the job. Signal completion when the entire goal is verified.

Requires local POSIX execution, `hc`, `uv`, standard-library Python, and shared files. Missing prerequisites block dispatch.

## Orchestrator setup

Before dispatching any work, including planning:

- Read `hc --skill` and follow [local agent routing](local-agents.md). Record the project's directory prefix and `core.id`. Verify the recorded orchestrator terminal is live on that core and its `foreground.cwd` is within the prefix.
- Create the job checklist and `.agents/tasks/<job-id>/`. For a new watchdog configuration, choose a unique run ID and distinct absolute config, state, and decision paths.
- Label yourself and known workers: `hc label <address> watchdog-job=<run-id>`. Label new workers before assigning work. They join monitoring automatically.
- Write the config below and launch one watchdog. Record its terminal address and config path in the job plan. Never put the watchdog in `agents`.
- Check `hc get --json <watchdog>` and `hc read <watchdog>`. Require a live process within the same [directory scope](local-agents.md#verify-locality-before-delivery), `started` then `agents` log events, known statuses for required agents, and no errors before dispatch. The watchdog itself has no agent status.

On resume, inspect the existing watchdog and verify its directory scope. Recover watchdog failures before further dispatch. Follow the [notification handling rules](../SKILL.md#wait-for-messages).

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

Keep the orchestrator in `agents` and use the job label for replaceable workers. The watchdog discovers labelled workers, including exited ones. To release a reconciled worker, verify its label matches this run and remove it with `hc label <worker> watchdog-job=`. For a terminal listed in `agents`, update the watchdog configuration before removing it from the job.

To change the configuration or core binding, stop the old watchdog and use a new run ID, label, and separate state and decision paths. Keep the job ID and plan, and apply the new label to the remaining participants.

Set `cwd_prefix` to the canonical project prefix in the job plan. Jobs with existing configs that omit this field use exact current-directory matching.

Keep the config, plan, state, and decision (`completion`) in distinct files. The decision file is initially absent. The watchdog samples every 10 seconds, uses a 75-second CLI timeout, and expires after 24 hours by default. The idle threshold defaults to 60 seconds and must be at least twice the polling interval. Idle attempts default to a 300-second cooldown and a limit of three per idle episode. The 30-minute orchestrator working threshold has its own timer.

## Launch and resume

Launch the watchdog within the project prefix. Substitute the recorded orchestrator terminal ID for `--parent` and use actual absolute paths.

```sh
hc run --bg --parent t58 --cwd /project --name job-42-watchdog --label watchdog-job=job-42-run-1 uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py run --config /project/.agents/tasks/job-42/watchdog.json
```

The watchdog excludes its own terminal. It normally dies with its orchestrator parent. Resume by checking the recorded terminal. After failure or expiry, rerun with the same config and state. Both timers restart from fresh observations and reminder history persists. After the required human input arrives for a blocked job, use `clear-block --config <path>` with the same script, then restart the watchdog with `run`. Use the normal launch command for the script.

## Stop on completion or a human blocker

The orchestrator stops the watchdog before ending a verified job or escalating a blocker that requires human intervention. For success, verify the work, check every required plan item, then run:

```sh
uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py complete --config /project/.agents/tasks/job-42/watchdog.json --evidence 'Final commit <SHA>; required checks passed'
```

The helper records the run ID, verification evidence, and the checked plan's hash. Keep the plan intact after recording success.

For a human blocker, record the pending work and the input needed in the plan, then run:

```sh
uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py block --config /project/.agents/tasks/job-42/watchdog.json --evidence 'User must approve access to the deployment account'
```

Confirm the outcome in the state file when the watchdog's exit notification arrives. The watchdog exits 0 for verified completion and 2 with state outcome `blocked` for a human blocker, including while the orchestrator is still working. If a shutdown request fails, stop only the recorded watchdog with `hc kill <recorded-watchdog-id>`. For cancellation, stop the watchdog and record cancellation.

## Behavior and recovery

- Monitor only job-labelled terminals plus required IDs, excluding self. Verify core identity.
- `WATCHDOG_RECONCILE` fires after all monitored agents, including the orchestrator, remain `idle` or `done` for `idle_seconds`. It lists the workers from that observation and directs the orchestrator to [reconcile every worker before continuing](../SKILL.md#reconcile-an-idle-job). Other states and membership or detected turn changes reset its timer. Use `hc send --if idle` for idle and `hc send` after a live `done` check for done.
- Observing any agent `working` resets the idle attempt budget. A definite rejection before delivery leaves room for another attempt after cooldown, up to the episode limit. After an accepted or uncertain send, the watchdog waits for the orchestrator to report `working` before rearming. If activity was missed, inspect delivery before clearing `pending` with the watchdog stopped. The `idle_reminder_suppressed` event identifies whether cooldown, the attempt limit, or a pending send is holding a reminder after the idle threshold.
- `WATCHDOG_ORCHESTRATOR_WORKING` fires after the orchestrator is continuously observed as `working` for `orchestrator_working_seconds`, regardless of worker status. Use `hc send --if working`. Attempt once per working interval, with the attempt recorded across restarts. A known transition out of `working` rearms it. Unknown or missing status resets timing without rearming an attempted reminder.
- `WATCHDOG_WORKER_ERROR` alerts an `idle`, `done`, or `working` orchestrator on the first observed worker error it can deliver. It lists the affected terminals and targeted `hc read` commands. It is independent of both reminder timers and budgets. Unresolved errors remain eligible when delivery could not start. Once a send is attempted, the watchdog suppresses duplicate alerts across restarts until it observes the worker leave `error`.
- Before any send, recheck the core, both endpoints' live current directories, and the orchestrator's status. Send without `--force`. Save reminder intent before sending and inspect delivery before retrying uncertain sends. Query errors and long sampling gaps reset both timers. Polling can miss transitions between observations.
- Job shutdown follows an explicit `complete` or `block` decision. Runtime expiry exits 2 incomplete. SIGINT/SIGTERM/SIGHUP stops without success. In-flight calls remain bounded by `command_timeout`.
- Duplicate instances sharing state are refused. Corrupt state or changed config/core binding fails startup.

Use lifecycle notifications for supervision. When a notification reports a failure, inspect the JSON logs with `hc read <watchdog>` and check the state file. Never stop/restart the user's core or delete state to bypass uncertain delivery.

## Integration verification

Development check only; watchdog setup and operation do not depend on it:

```sh
uv run --no-project skills/herdr-orchestrator/tests/integration_hc.py
```

Uses synthetic OSC-7501 agents in a private HC_SESSION/XDG tree under `.agents/tasks/watchdog-poc/`, then cleans only its terminals and server. Checks idle and prolonged-work reminders, directory scope, duplicate instances, and completion and blocker decisions.
