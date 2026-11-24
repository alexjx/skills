# Worker sessions

## Approve worker slots

In the job plan, record the role, client, workspace, and write scope for each worker slot. Confirm its existing panel or approved interactive launch command, the maximum concurrent panels, and reset permission. Prefer eligible existing panels within that scope.

Use `hc run --bg` with the recorded orchestrator terminal as `--parent`, the assigned workspace as `--cwd`, and the approved command. For example:

```sh
hc run --bg --parent t58 --cwd /work/project/review --name reviewer-1 codex
```

Record the returned terminal ID and verify the [route and project scope](local-agents.md#verify-locality-before-delivery) and the client's ready prompt. [Label the worker](watchdog.md#orchestrator-setup) and send the assignment separately with `hc send`. Preserve the launch mode of user-launched panels.

## Track work per worker

The orchestrator keeps `.agents/tasks/workers/<agent-id>.md` in the primary checkout. Use a stable, filename-safe Agent ID. The worker record indexes the panel, context, and job history. The job plan is the source for assignment status and evidence.

```markdown
# Worker <agent-id>

- Panel: <core ID> / <terminal ID>
- Profile: <client, role, workspace, launch and reset permissions>
- Context: <current goal and scope or fresh; reset evidence when applicable>
- Active assignment: <job/item and message ID or none>
- Checkpoint: <absolute job plan path and verified artifact version or report ID>

## Job history

- <job/item> | <assignment ID> | <outcome and checkpoint> | <job plan path>
```

Give each panel one active assignment. Reconcile the worker record against the plan before reuse. When an assignment ends, record the outcome or checkpoint and clear its active entry. Keep history across resets. Resolve any pending handoff and write ownership before a worker leaves the job, then [release its watchdog membership](watchdog.md#configuration).

## Reuse or reset context

Reuse a worker's context for a continuation with relevant prior decisions or checkpoints. Use a fresh conversation for unrelated work, even within the same project. Treat missing records or unverified session changes as unknown context. Choose a verified fresh panel or reset an approved worker panel before sending the next task.

1. Verify the route and scope. Reconcile past work and save the checkpoint. Reset only an idle or done worker whose assignment and write ownership are resolved. Use `hc read --lines 0 <worker>` to confirm an empty prompt with no draft or dialog.
2. Mark the reset pending in the worker record, then type `/new` using `hc keys`. Select the assigned workspace if Codex asks. Claude Code also supports `/clear` with `hc keys <worker> / c l e a r enter`. See the [Codex CLI commands](https://learn.chatgpt.com/docs/developer-commands#start-a-new-chat-with-new) and [Claude Code commands](https://code.claude.com/docs/en/commands).

   ```sh
   hc keys t13 / n e w enter
   ```

3. Inspect the current screen and record the fresh-session display or changed session ID before dispatch. Inspect a pending reset on resume before retrying. If the session is still changing, wait for a lifecycle or watchdog notification. Use another verified slot or report a blocker if the reset cannot be verified.
