# hc watchdog

Each setup has one orchestrator. In `hc`, only that orchestrator MUST configure, launch, supervise, and complete one watchdog for the job. Workers never launch watchdogs. It runs as a plain program, not an agent.

Job means the overall user goal, not an individual worker assignment. Reuse the same watchdog, run ID, label, and checklist across all tasks and phases. Signal completion only when the entire goal is verified complete. A new task does not require a new watchdog or run ID.

Requires local POSIX execution, `hc`, `uv`, standard-library Python, and shared files. Legacy `herdr` and remote cores are unsupported. Missing prerequisites block dispatch.

## Orchestrator setup

Before dispatching any work, including planning:

- Read `hc --skill`. Verify your own terminal address and obtain `core.id` from `hc server status --json`.
- Create the job checklist and `.agents/tasks/<job-id>/`. Choose a unique run ID and absolute config/state/completion paths.
- Label yourself and known workers: `hc label <address> watchdog-job=<run-id>`. Label new workers before assigning work. They join monitoring automatically.
- Write the config below and launch one watchdog. Record its terminal address and config path in the job plan. Never put the watchdog in `agents`.
- Check `hc get <watchdog>` and `hc read <watchdog>`. Require a live process, `started` then `agents` log events, known statuses for required agents, and no errors before dispatch. The watchdog itself has no agent status.

On resume or returned reports, inspect the existing watchdog. Recover failures before further dispatch. On a reminder, reconcile the checklist and missing worker reports, then continue or report blockers. Do not acknowledge reminders.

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

`agents` lists required terminals, including orchestrator. Initially it may contain only orchestrator. Other labelled workers are discovered automatically. Keep workers alive until completion; missing/exited agents prevent all-idle detection. Replacing required agents or changing config/runtime binding requires stopping the old watchdog and using a fresh state path.

Use a fresh run ID for each new run. Config, plan, state, and completion must be distinct files. The completion file is initially absent. Defaults mean 10-second observations, 60-second idle threshold, 300-second cooldown, three reminder attempts, 75-second CLI timeout, and 24-hour lifetime. Idle threshold must be at least twice the polling interval.

## Launch and complete

From the orchestrator's selected core, substitute actual absolute paths:

```sh
hc run --bg --no-notify --name job-42-watchdog --label watchdog-job=job-42-run-1 uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py run --config /project/.agents/tasks/job-42/watchdog.json
```

The watchdog excludes its own terminal. It normally dies with its orchestrator parent. Resume by checking the recorded terminal, not launching a duplicate. After failure/expiry, rerun explicitly with the same config/state; idle timing resets and reminder history persists. Do not use `--keep`: it restores a shell, not the script.

After verifying the work and checking every required plan item, orchestrator MUST write the success signal:

```sh
uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py complete --config /project/.agents/tasks/job-42/watchdog.json --evidence 'Final commit <SHA>; required checks passed'
```

The helper atomically records run ID, evidence, and the fully checked plan's hash. Empty/unchecked plans, fenced examples, stale/malformed signals, or a changed plan cannot establish success. The signal attests orchestrator verification, not independent proof. Do not edit the plan afterward.

Finish the orchestrator turn normally. The watchdog exits 0 when all agents become `idle` or `done` and the signal is valid. Do not synchronously wait for exit while orchestrator remains `working`. For cancellation, kill only the recorded watchdog and record cancellation without signalling success.

## Behavior and recovery

- Monitor only job-labelled terminals plus required IDs, excluding self. Verify core identity.
- Treat `idle` and `done` as inactive. Working, error, missing/exited, or unknown resets timing. Membership/turn changes and long sampling gaps also reset it. Polling cannot prove every transition between observations.
- Only an orchestrator reporting `blocked` stops the watchdog with exit 2 and state outcome `blocked`. Answer it, then restart with the same config/state. A blocked worker keeps monitoring active but resets inactivity timing and prevents reminders or completion detection.
- Without valid completion, sustained inactivity triggers `WATCHDOG_RECONCILE`. Recheck orchestrator before sending: use `hc send --if idle` for idle; for done, use ordinary `hc send` because hc has no `--if done`. Never force delivery. The done check/send and observations across agents are not atomic.
- Save reminder intent before sending. Uncertain/failed delivery remains pending across restarts. Never resend blindly. Observed orchestrator `working` rearms after cooldown, up to the attempt limit. If activity was missed, inspect delivery before clearing `pending` with the watchdog stopped.
- Duplicate instances sharing state are refused. Corrupt state or changed config/runtime binding fails startup. Query errors reset timing, never count as idle.
- At the reminder limit, continue monitoring without more sends. Runtime expiry exits 2 incomplete. SIGINT/SIGTERM/SIGHUP stops without success. In-flight calls remain bounded by `command_timeout`.

Inspect JSON logs with `hc read <watchdog>` and the state file. Use `hc wait` for supervision. Never stop/restart the user's core or delete state to bypass uncertain delivery.

## Integration verification

Development check only; watchdog setup and operation do not depend on it:

```sh
uv run --no-project skills/herdr-orchestrator/tests/integration_hc.py
```

Uses synthetic OSC-7501 agents in a private HC_SESSION/XDG tree under `.agents/tasks/watchdog-poc/`, then cleans only its terminals/server. Checks background launch, status parsing, reminder delivery, busy-agent suppression, stale/unchecked completion rejection, duplicate-instance exclusion, and successful exit.
