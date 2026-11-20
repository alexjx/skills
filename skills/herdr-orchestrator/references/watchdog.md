# hc watchdog

The orchestrator MUST configure, launch, supervise, and stop one watchdog for the job. This background script owns inactivity polling and wakes an inactive orchestrator by message while the job remains open.

Job means the overall user goal, not an individual worker assignment. Reuse the same watchdog, run ID, label, and checklist across all tasks and phases. Signal completion only when the entire goal is verified complete. A new task does not require a new watchdog or run ID.

Requires local POSIX execution, `hc`, `uv`, standard-library Python, and shared files. Missing prerequisites block dispatch.

## Orchestrator setup

Before dispatching any work, including planning:

- Read `hc --skill` and follow [local agent routing](local-agents.md). Verify your own terminal address and `foreground.cwd` with `hc get --json`, and obtain `core.id` from `hc server status --json`.
- Create the job checklist and `.agents/tasks/<job-id>/`. Choose a unique run ID and absolute config/state/completion paths.
- Label yourself and known workers: `hc label <address> watchdog-job=<run-id>`. Label new workers before assigning work. They join monitoring automatically.
- Write the config below and launch one watchdog. Record its terminal address and config path in the job plan. Never put the watchdog in `agents`.
- Check `hc get --json <watchdog>` and `hc read <watchdog>`. Require a live process within the same [directory scope](local-agents.md#verify-locality-before-delivery), `started` then `agents` log events, known statuses for required agents, and no errors before dispatch. The watchdog itself has no agent status.

On resume, inspect the existing watchdog and verify its directory scope. Recover watchdog failures before further dispatch. On a reminder, reconcile the checklist with reports already received and choose the next eligible action. Leave missing reports pending and [wait for messages](../SKILL.md#wait-for-messages).

## Configuration

Save as `.agents/tasks/<job-id>/watchdog.json`, replacing example identities and paths:

```json
{
  "run_id": "job-42-run-1",
  "core_id": "<core.id from hc server status>",
  "orchestrator": "t58",
  "agents": ["t58", "t13"],
  "label": "watchdog-job=job-42-run-1",
  "plan": "/project/.agents/plans/job-42.md",
  "completion": "/project/.agents/tasks/job-42/complete.json",
  "state": "/project/.agents/tasks/job-42/watchdog-state.json",
  "poll_seconds": 10,
  "idle_seconds": 60,
  "cooldown_seconds": 300,
  "command_timeout": 75,
  "max_reminders": 3,
  "max_runtime_seconds": 86400
}
```

`agents` lists required terminals, including orchestrator. Initially it may contain only orchestrator. Other labelled workers are discovered automatically. Missing/exited agents prevent all-idle detection. Replacing required agents or changing config/core binding requires stopping the old watchdog and using a fresh state path.

Omit `cwd_prefix` for exact current-directory matching. If the job explicitly uses a directory prefix, set `"cwd_prefix": "/absolute/project/directory"` to the same path recorded in the job plan.

Use a fresh run ID for each new run. Config, plan, state, and decision (`completion`) must be distinct files. The decision file is initially absent. Defaults mean 10-second observations, 60-second idle threshold, 300-second cooldown, three reminder attempts, 75-second CLI timeout, and 24-hour lifetime. Idle threshold must be at least twice the polling interval.

## Launch and resume

Use the orchestrator's live current directory for `--cwd` and substitute actual absolute paths:

```sh
hc run --bg --no-notify --cwd /project --name job-42-watchdog --label watchdog-job=job-42-run-1 uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py run --config /project/.agents/tasks/job-42/watchdog.json
```

The watchdog excludes its own terminal. It normally dies with its orchestrator parent. Resume by checking the recorded terminal. After failure or expiry, rerun with the same config and state. Idle timing resets and reminder history persists. After the required human input arrives for a blocked job, use `clear-block --config <path>` with the same script, then restart the watchdog with `run`. Use the normal launch command for the script.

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

Use `hc wait <recorded-watchdog-id>` to confirm the exit. The watchdog exits 0 for verified completion and 2 with state outcome `blocked` for a human blocker, including while the orchestrator is still working. If a shutdown request fails, stop only the recorded watchdog with `hc kill <recorded-watchdog-id>`. For cancellation, stop the watchdog and record cancellation.

## Behavior and recovery

- Monitor only job-labelled terminals plus required IDs, excluding self. Verify core identity.
- Treat `idle` and `done` as inactive. Working, error, missing/exited, or unknown resets timing. Membership/turn changes and long sampling gaps also reset it. Polling cannot prove every transition between observations.
- An agent's `blocked` state resets inactivity timing. Job shutdown follows the orchestrator's explicit `complete` or `block` decision.
- Without valid completion, sustained inactivity triggers `WATCHDOG_RECONCILE`. Before sending, recheck the core, both endpoints' live current directories, and the orchestrator's status. Use `hc send --if idle` for idle and `hc send` for done. Never force delivery. Directory and status checks are separate from delivery.
- Save reminder intent before sending. Uncertain/failed delivery remains pending across restarts. Never resend blindly. Observed orchestrator `working` rearms after cooldown, up to the attempt limit. If activity was missed, inspect delivery before clearing `pending` with the watchdog stopped.
- Duplicate instances sharing state are refused. Corrupt state or changed config/core binding fails startup. Query errors reset timing, never count as idle.
- At the reminder limit, continue monitoring without more sends. Runtime expiry exits 2 incomplete. SIGINT/SIGTERM/SIGHUP stops without success. In-flight calls remain bounded by `command_timeout`.

Inspect JSON logs with `hc read <watchdog>` and the state file. Use `hc wait` for supervision. Never stop/restart the user's core or delete state to bypass uncertain delivery.

## Integration verification

Development check only; watchdog setup and operation do not depend on it:

```sh
uv run --no-project skills/herdr-orchestrator/tests/integration_hc.py
```

Uses synthetic OSC-7501 agents in a private HC_SESSION/XDG tree under `.agents/tasks/watchdog-poc/`, then cleans only its terminals/server. Checks background launch, status parsing, reminder delivery and current-directory restrictions, busy-agent suppression, stale/unchecked completion rejection, duplicate-instance exclusion, and successful exit.
