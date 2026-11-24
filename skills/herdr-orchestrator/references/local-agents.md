# Local agents in herdr-core

Read `hc --skill`. Use `$HC_TERMINAL_ID` as your caller address and `hc server status --json` to verify the core's `core.id`. Record that ID and the job's assigned terminal IDs in the plan. Use canonical local terminal IDs such as `t13` for routing. Machine-qualified addresses are outside the job's scope.

Use `hc ls --json` to find candidates, then `hc get --json <terminal-id>` to verify live identity and `foreground.cwd`. Inspect the caller and candidate before proposing a route. A terminal's top-level `cwd` is its launch directory. Human-readable output can fall back to that value when the current directory is unknown, so use the JSON foreground field for the locality check.

## Verify locality before delivery

1. Confirm the live `core.id` matches the job plan. Confirm the caller and addressed recipient in `hc get --json` output using their expected canonical addresses and `state: live`.
2. Compare their current `foreground.cwd` values as absolute paths resolved on this machine. Require both to resolve to the same directory by default. If the job explicitly specifies an absolute directory prefix, require both to resolve to that directory or a descendant by path component. For example, `/work/project/subdir` is within `/work/project`, while `/work/project-other` is outside it. Record the configured prefix in the job plan and assignment so both directions and the watchdog use it.
3. Send with `hc send <recipient-id> '<message>'` and inspect the delivery result. If a directory is missing, unknown, outside the agreed scope, or has yet to reflect a known change, keep delivery pending and report the blocker in the current session. Recheck immediately before every send or retry. If a prior send failed or its result is uncertain, inspect delivery as documented by `hc` before retrying the same message.

Launch new agents with `hc run --bg --cwd <directory>` and an interactive agent command without an initial task prompt. Keep parent lifecycle notifications enabled. As part of the first dispatch, use `hc get --json` to verify that the agent is ready and has a live current directory in scope. Then send the [assignment with required reading and the outcome delivery command](job-schema.md#assignment). The worker sends its completion or blocker report through that command. If the check shows a startup problem, keep the assignment pending and handle it as a setup blocker. `--cwd` sets the starting directory. UI windows, agent names, labels, and name prefixes are independent of directory locality.

## Distinguish caller from recipient

Match `$HC_TERMINAL_ID` and the live caller record to your assigned Agent ID and address. The message's From field names the sender of that message. When your verified address is also the orchestrator's and the role map gives you both duties, transition locally. If identity is unclear, keep delivery pending and report BLOCKED in the current session.
