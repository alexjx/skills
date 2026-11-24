# Local agents in herdr-core

Read `hc --skill`. The orchestrator records the job ID, confirmed role-to-terminal map, and `core.id` from `hc server status --json`. Record the canonical absolute project directory prefix in the same plan. It is usually the checkout root and must cover the confirmed workspaces. A prefix defines project scope. The job ID and confirmed terminal addresses distinguish concurrent jobs in that scope.

Use `hc ls --json` to find candidates and confirm their terminal IDs and roles. See [worker sessions](workers.md#approve-worker-slots) for choosing or launching a panel.

## Verify locality before delivery

1. Confirm the live `core.id` matches the recorded core. The orchestrator looks up addresses in the confirmed role map. A worker uses the addresses in its [assignment](job-schema.md#assignment). Verify both explicit addresses and `state: live` with `hc get --json`.
2. Resolve both live `foreground.cwd` values and the project prefix to canonical absolute paths. Require each directory to be the prefix or a descendant by path component. For `/work/project`, both `/work/project/src` and `/work/project/review` qualify. `/work/project-other` is outside the scope. Give workers the same prefix used by the watchdog. For an existing job configured without a prefix, follow its exact-directory scope until the job configuration changes.
3. Set `HC_TERMINAL_ID` to the verified sender for the `hc send` invocation only. For example, a verified worker at `t13` reports to the orchestrator at `t58` with `env HC_TERMINAL_ID=t13 hc send --json t58 '<actual report>'`. This setting tells Herdr how to attribute the message. The checks above establish the route. Inspect the result and recheck locality before every send or retry. When locality is unknown or outside scope, keep delivery pending and report the blocker in the current session. Inspect failed or uncertain delivery before retrying the same message.

## Distinguish caller from recipient

The worker uses its `Assigned agent` address as the reporting sender, `From` to identify who assigned the work, and `Return to` for the reply. An inherited `HC_TERMINAL_ID` can belong to another panel. When the confirmed map gives both duties to the same agent at the same verified address, transition locally. Keep delivery pending and report `BLOCKED` locally when the route cannot be verified.

Use the task's assigned workspace for its commands. Run `pwd -P` when you need to check where the command tool is operating.
