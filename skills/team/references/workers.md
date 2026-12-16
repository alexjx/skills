# Change the worker pool

Run `job templates` to discover this machine's Herdr templates. Each entry shows its description and the roles authorized by this job. An empty roles list means the template is unavailable for this job. Use the user's provider and model choices to set the manifest's `templates` at setup. The keys are roles and the values are approved Herdr template names. For example, if the user approves two coding clients and one review client, the manifest could include

```json
{
  "templates": {
    "coder": ["local-coder", "hosted-coder"],
    "reviewer": ["review-agent"]
  }
}
```

These names are examples. Check the actual catalog. A template name identifies its current local definition. After launch, confirm the running model and provider before [recording context](assignments.md#worker-context-isolation). If a template is missing or the model differs, reconcile with the user before dispatch. Never infer permission from the template description.

## Add and inspect

From the orchestrator terminal, run

```sh
job worker add coder-3 --template local-coder
job worker show coder-3
```

Add defaults to the coder role and creates a managed Git worktree at HEAD. To use an existing workspace, pass `--workspace /absolute/project/checkout`. Use `--role designer` or `--role reviewer` for other roles and supply `--write-scope` where a role needs it. Adding a slot preserves existing role designations. For a designated designer or reviewer, replace the existing worker in place when switching providers.

The CLI records the slot before preparing the checkout and starting the terminal. If interrupted, inspect `job worker show <slot>` and `job status --full`. If worktree creation failed, reconcile the checkout before retrying `job worktree create <slot>`. If the slot exists with a ready workspace and no binding, retry `job launch <slot>`. The same launch can recover its matching live terminal. Verify [session context](assignments.md#worker-context-isolation) before dispatch. A recovered terminal may retain prior work.

## Drain, replace and remove

```sh
job worker drain coder-3
job worker resume coder-3
job worker replace coder-3 --template hosted-coder --interrupt
job worker apply coder-3
job worker remove coder-3 --drain
```

- **Drain** prevents new assignments. Resume enables the worker again and cancels an outstanding request.
- **Replace** changes the template for the same slot and workspace. **Remove** takes the worker out of the live roster. Assignment evidence stays with the job. Both act immediately for an unassigned, quiet worker.
- For an active assignment, choose `--drain` to let the current turn finish or `--interrupt` to request a stop. Inspect the returned assignment IDs. A stop request leaves the assignment open. If the result is `unknown` or `still_working`, inspect the terminal and confirm its state before proceeding.
- Reconcile the report or preserve the checkpoint and resolve the interrupted assignment as `retry --reason runtime`, using `--recovered` with inspected evidence if there was no report. Then run `job worker apply <slot>` to finish the pending change. Retry apply if a launch failed after release. Inspect the new terminal and record fresh context. The replacement does not inherit the previous session's context or reset command.
- Retiring or replacing a quiet job-launched worker ends its process. A separately bound terminal is released to its owner. Preserve prior candidate revisions and [remove managed worktrees](job-schema.md#task-directory-and-worktrees) after integration. Release and removal discard unreferenced template slots once managed checkout cleanup is complete. Designated roles, pinned outcomes and pending replacements retain their slot configuration. Use `job worker add` to staff a discarded slot again.
