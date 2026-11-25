# Worker sessions

## Approve worker slots

Record each slot's role, client, workspace, and write scope. Confirm its panel or launch command, concurrency limit, and reset permission. Prefer eligible existing panels and preserve their launch mode.

Launch approved slots with the orchestrator as parent and the assigned workspace:

```sh
hc run --bg --parent t58 --cwd /work/project/review --name reviewer-1 codex
```

Record the terminal ID, [verify the route](local-agents.md#verify-locality-before-delivery) and ready prompt, then [label the worker](watchdog.md#orchestrator-setup) before dispatch.

## Track work per worker

Keep `.agents/tasks/workers/<agent-id>.md` in the primary checkout. Use a stable, filename-safe Agent ID. The job plan owns assignment status and evidence.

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

Give each panel one active assignment. Reconcile against the plan before reuse and keep history across resets. Record the outcome or checkpoint when clearing an assignment. Resolve handoffs and write ownership before [releasing the worker](watchdog.md#configuration).

## Reuse or reset context

Reuse context for related work. For unrelated or unknown context, use a verified fresh panel or reset an approved one.

1. Verify the route and save the checkpoint. Reset only an idle or done worker with resolved assignment and write ownership. Use `hc read --lines 0 <worker>` to confirm a prompt with no draft or dialog.
2. Mark the reset pending, then type `/new` using `hc keys`. Select the assigned workspace if Codex asks. Claude Code also accepts `/clear` via `hc keys <worker> / c l e a r enter`.

   ```sh
   hc keys t13 / n e w enter
   ```

3. Record the fresh-session display or changed session ID before dispatch. On resume, inspect a pending reset before retrying. If it is still changing, yield for a notification. Use another verified slot or report a blocker if you cannot verify the reset.
