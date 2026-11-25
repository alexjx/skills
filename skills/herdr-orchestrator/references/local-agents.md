# Local agents in herdr-core

Find candidates with `hc ls --json`. In the plan, record the job ID, confirmed role-to-terminal map, `core.id` from `hc server status --json`, and a canonical project prefix covering the assigned workspaces. The job ID and addresses distinguish jobs sharing a prefix.

## Verify locality before delivery

1. Match the live `core.id` to the recorded core. Use `hc get --json` to verify each explicit address and `state: live`.
2. Canonicalize both live `foreground.cwd` values and the watchdog's project prefix. Each directory must be the prefix or a descendant by path component. For legacy jobs without a prefix, require both directories to match exactly.
3. For each send or retry, supply the verified sender as `HC_TERMINAL_ID` on the `hc send` invocation and check delivery. If the route cannot be verified, keep delivery pending and report the blocker locally.

## Distinguish caller from recipient

The orchestrator uses the confirmed role map. The worker reports from `To` back to `From` using the supplied command. An inherited `HC_TERMINAL_ID` can belong to another panel. Use the assigned workspace for task commands.
