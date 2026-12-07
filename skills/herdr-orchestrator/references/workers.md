# Worker sessions

Agree on each slot's client, role, workspace, write scope, launch command, and reset permission before recording it in the [manifest](job-schema.md#manifest). Use `hc ls --json` to identify existing panels and give each slot one role.

Use the [job CLI](job-schema.md#job-cli) for worker lifecycle operations:

```sh
job bind coder-1 t13
job launch reviewer-1
job context coder-1 --fresh --evidence 'New session and ready prompt observed'
job context coder-1 --item cache-implementation --evidence 'Same task and verified checkpoint'
job reset coder-1 --evidence 'Ready prompt has no draft or dialog'
job release coder-1
```

`bind` verifies and labels an approved existing panel. `launch` uses the approved command and workspace and records the new terminal. Inspect the actual ready prompt with `hc read --lines 0 <terminal>` before recording context. Use `--fresh` for a confirmed fresh session and `--item` for verified related context.

A reset requires an approved command, a free worker, and evidence that the prompt has no draft or dialog. Before dispatch, confirm the new session or fresh display and run `context`. Inspect a pending reset after interruption before taking another action.

Use `job worker coder-1` to see its assignments, context evidence, and outcomes across reuse and release. Reconcile an exited worker's assignments before release so it remains visible to the watchdog until accounted for.
