# hc watchdog

Use one watchdog across all phases. Its messages use the watchdog `run_id` in `Job/item`. Requires local POSIX execution, `hc`, `uv`, Python's standard library, and shared files.

## Orchestrator setup

Before dispatching any work, including planning:

- Verify the orchestrator is live on the recorded core and within the [project prefix](local-agents.md#verify-locality-before-delivery).
- Create `.agents/tasks/<job-id>/` and the config below. Choose a unique run ID and record it with the config path in the job plan.
- Apply `hc label <address> watchdog-job=<run-id>` to the orchestrator and workers before dispatch. To show a distinct role, set both labels with `hc label t12 watchdog-job=job-42-run-1 watchdog-role=reviewer`. Use role names such as `reviewer`, `planner`, or `integration-reviewer`. Update the role label when a terminal changes roles. Agents without a role label appear under `workers`.
- Launch the watchdog and record its terminal ID. With `hc get --json` and `hc read`, confirm the watchdog is live in scope, logs `Started` then `Agents`, and shows known statuses for required agents without errors.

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

Keep the orchestrator in `agents` and the watchdog out. Use the job label for replaceable workers. Keep exited workers' records and labels until reconciliation so the watchdog can show them as `finished` under their assigned role. After reconciling a worker, verify its labels and remove them with `hc label <worker> watchdog-job= watchdog-role=`. Update the config first if the worker is listed in `agents`.

For config or core changes, stop the old watchdog, use a new run ID, label, state, and decision, and relabel remaining participants. Keep the job ID and plan.

Use the plan's canonical `cwd_prefix`. Legacy configs without it require matching live directories.

Use distinct absolute paths for config, plan, state, and decision (`completion`). Start with no decision file. Defaults are 10-second samples, 60 seconds idle, 10 minutes orchestrator working, a 300-second idle retry cooldown, and three attempts per idle episode. CLI calls time out after 75 seconds and the watchdog expires after 24 hours. The idle threshold must allow at least two polling intervals.

## Launch and resume

Launch the watchdog within the project prefix. Substitute the recorded orchestrator terminal ID for `--parent` and use actual absolute paths.

```sh
hc run --bg --parent t58 --outlive-parent --cwd /project --name job-42-watchdog uv run --no-project /skills/herdr-orchestrator/scripts/hc_watchdog.py run --config /project/.agents/tasks/job-42/watchdog.json
```

After failure or expiry, restart with the same config and state if the orchestrator is live. Timers restart from fresh observations and reminder history persists. For a resolved human blocker, run `clear-block --config <path>` first, then relaunch. If the orchestrator exited, resume the plan from a live terminal with a new watchdog config and run ID.

Reserve the job label for the orchestrator and workers. Before relaunching, remove that label from any previously labeled watchdog after verifying its recorded terminal ID.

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

- `WATCHDOG_RECONCILE` fires after the live orchestrator stays `idle` or `done` and every monitored worker stays `idle`, `done`, or `finished` for `idle_seconds`. Membership changes and detected activity reset the timer. The message identifies exited workers so the orchestrator can verify their assignments. Any `working` agent resets the idle attempt budget. Returned sends and definite pre-delivery rejections leave the next reminder eligible after cooldown, within the attempt limit. Uncertain delivery waits for observed orchestrator activity before rearming.
- `WATCHDOG_ORCHESTRATOR_WORKING` becomes eligible after `orchestrator_working_seconds`, regardless of worker status. Before sending, the watchdog checks the last three recognizable messages in the orchestrator's rendered terminal output. A message starting with `<hc` defers the steer until the tag leaves that window. A working full-screen agent may expose only its visible screen. The steer uses `hc send --if working` and asks the orchestrator to hand off work and dispatch ready assignments before yielding. A definite pre-delivery rejection can retry. After a returned or uncertain send, a known transition out of `working` rearms the steer. The attempt persists across restarts.
- `WATCHDOG_WORKER_ERROR` alerts an `idle`, `done`, or `working` orchestrator with the affected worker and a targeted `hc read` command. It runs independently of both timers. A definite pre-delivery rejection remains eligible. After an attempt, suppression persists until the worker leaves `error`.

The watchdog continues monitoring after every reminder, including when the orchestrator yields after a working steer. If the orchestrator's terminal itself becomes `finished` before a job decision, the watchdog records `orchestrator_finished` and exits 2. `--outlive-parent` lets it record that outcome after its parent exits.

Use lifecycle notifications for supervision. `hc read <watchdog>` shows the orchestrator's status and each role's inactive count over its monitored total. For example, `reviewer 2 / 2` means both reviewers are `idle`, `done`, or `finished`. `Agents` lists the initial IDs by role and status. `Changes` shows current counts and lists only IDs that changed role or status, joined, or left. `Waiting` explains cooldown, attempt limits, and uncertain delivery. On failure, also inspect the state file. Inspect delivery before clearing `pending` with the watchdog stopped. Preserve state and the user's core while diagnosing. Runtime expiry leaves the job incomplete.

## Integration verification

The [integration test](../tests/integration_hc.py) uses synthetic agents and an isolated Herdr core. Run it with `uv run --no-project` when changing the watchdog.
