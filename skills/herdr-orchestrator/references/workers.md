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

## Close a worker

An implementation report ends the worker's turn. Keep its terminal bound, its session context intact, and its worktree available through [review, rework, and verified integration](job-schema.md#review-and-integration). Use that same session and worktree for requested changes.

Once the integration owner records the integrated revision and verification results, the orchestrator reconciles the worker's assignments and confirms the session is idle, done, or already exited. For other roles, release the session when its final handoff is verified and its role in the plan is complete.

1. Use `job worker <slot>` to confirm the terminal ID, launch or bind history, and assignment outcomes. Save any outstanding handoff evidence to the ledger or plan.
2. Run `job release <slot>` to clear the binding and monitoring labels.
3. For a terminal launched by this job, run `hc kill <terminal>` if it is still live, then `hc rm <terminal>` once it has exited. A pre-existing terminal returns to its owner after release.

If a worker exits early, keep it on the watchdog roster while reconciling its assignment and verifying the latest checkpoint. Resume the same worker with its context if possible. If it cannot resume, record why and follow the plan's reassignment process using the verified checkpoint, prior reports, and outstanding findings.
