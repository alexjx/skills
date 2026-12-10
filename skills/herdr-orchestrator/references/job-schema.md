# Job manifest and ledger

## Job CLI

Use the script in this skill's `scripts/` directory. In the examples below, `job` stands for this command with the absolute path to the job manifest.

```sh
uv run --no-project /abs/skills/herdr-orchestrator/scripts/hc_job.py --job-file /project/.agents/tasks/job-42/job.json
```

Create the Markdown plan in the project, then run:

```sh
job init --id job-42 --project /project --plan /project/.agents/plans/job-42.md --orchestrator lead --terminal t58
job lint
job watchdog start
job watchdog status
```

`init` captures the live Herdr core and orchestrator workspace and creates the watchdog configuration and job ledger beside the manifest. Keep the manifest and ledger outside worker write scopes. Use `status` to see workers, ready items and their eligible slots, blockers, active assignments, and watchdog readiness. Use `hc ls --json` to discover terminal IDs. The [routing checks](local-agents.md) run on delivery.

For an existing Markdown job, resolve outstanding legacy handoffs using their original messages and artifacts before switching to the ledger. Pass the existing config to `init --watchdog-config` to reuse its watchdog and retain its run ID and decision history. Enter remaining items in the manifest and carry forward previously verified artifacts as inputs. Keep the prior records with the plan.

## Manifest

Add only agreed slots and worker items to the JSON created by `init`. The slot and item keys are stable identifiers. This example shows the `slots`, `items`, and optional `max_parallel` fields for a job whose plan assigns review to a worker.

```json
{
  "max_parallel": 2,
  "slots": {
    "lead": {"role": "orchestrator", "workspace": "/project"},
    "coder-1": {
      "role": "coder",
      "workspace": "/project/worktrees/coder-1",
      "launch": ["codex", "--no-daemon"],
      "reset": "/new",
      "write_scope": "src/cache and its tests"
    },
    "reviewer-1": {"role": "reviewer", "workspace": "/project/worktrees/review"}
  },
  "items": {
    "cache-implementation": {
      "role": "coder",
      "context": "Apply the approved cache design from the recorded starting revision.",
      "inputs": ["/project/.agents/tasks/job-42/design.md"],
      "action": "Implement the cache change in the assigned worktree.",
      "done_when": "Report the candidate commit and test results."
    },
    "cache-review": {
      "role": "reviewer",
      "depends_on": ["cache-implementation"],
      "context": "Check the design and acceptance criteria in the job plan.",
      "action": "Review the exact recorded candidate.",
      "done_when": "Report the reviewed revision, decision, and findings."
    }
  }
}
```

Use `depends_on` for required predecessors. The script checks dependencies, path availability, bound roles, worker context, active write workspaces, and concurrency at dispatch. It copies verified dependency artifacts and evidence into assignments. Use `inputs` for required paths and `skills` for absolute paths to required readings. `writes` defaults to true for coder and integrator items. Set it explicitly for other items that need a write scope. Keep concurrent writers in separate worktrees under the project prefix. Integration runs one item at a time.

To let the ledger update a Markdown checklist row, append `<!-- hc:item cache-implementation -->` to the row. Run `job sync-checklist` when the plan is available for editing. It updates linked checkboxes from verified items. Record evidence for unlinked acceptance steps in the plan.

For lead-owned review, use an unlinked checklist row in the plan and make the integration item depend on the implementation item. Record approval for the exact candidate in the plan before dispatching integration, even if `status` lists it as ready. For worker-owned review, make the integration item depend on the reviewer item.

## Handoffs and recovery

- Use `job dispatch cache-implementation --to coder-1` to record and send the assignment. The message includes the plan, required readings, context, acceptance criteria, and an exact reply command. The script persists the message before delivery.
- Workers run the supplied `report` command with their outcome file. Use `job message ASSIGNMENT_ID.report` to inspect the saved outcome. Check its artifacts, exact revision, checks, and skills read before resolving it.
- Run `job resolve ASSIGNMENT_ID verified --artifact 'exact revision or artifact path' --evidence 'verification performed'`. Use `retry` or `blocked` for unresolved work. Use `--progress` when evidence shows progress during an unresolved round. Use `--recovered` after verifying a checkpoint and resolving the handoff when the original report is unavailable.
- When delivery is ambiguous, inspect the receiving terminal and saved message. Use `job delivery MESSAGE_ID observed --evidence 'receipt evidence'` after confirming receipt, or `job delivery MESSAGE_ID retry --evidence 'inspection showing no delivery'` after confirming it did not arrive. The tool reuses the saved message and ID. Resolve any active assignment before replacing its worker.
- Use `job reopen ITEM --evidence 'reason'` to clear a blocker or invalidate prior verification and dependent items. Use `status` after each report or recovery to refill eligible slots. The `stalled` field identifies items with at least two unresolved attempts without recorded progress.

If a reviewer item conflicts with the plan's review owner, reconcile affected active assignments, reopen the item if already verified, and update the queue to match the plan. Retain any worker reports as supporting evidence for the named owner's review. Follow the agreed reassignment process if ownership needs to change.

## Role execution

| Role | Responsibility and outcome |
| --- | --- |
| Orchestrator | Own dispatch, dependencies, blockers, and delivery. Give reviewers the criteria, plan, design, candidate, and verification evidence. |
| Planner | Personally read the request and repository context. Prepare and revise the plan, applying [work item sizing](#work-item-sizing) and recording the sequence, dependencies, and acceptance checks. |
| Designer | Personally inspect the relevant documents and code. Decide, author, and revise the design, including interfaces, data flow, and failure behavior. |
| Coder | Verify the starting revision and plan and design inputs. Implement within scope, run checks, and report the candidate. Route design gaps back through the orchestrator. |
| Reviewer | Check the exact candidate against the criteria and report the decision and findings. |
| Integrator | Integrate approved heads, verify the result, and report source and result revisions. Escalate conflicts that require a design or product decision. |

Workers send one outcome or blocker per assignment. The orchestrator routes all corrections and dependencies. For code corrections, start from the prior candidate head and review the full diff from the original base.

### Work item sizing

Group related steps into one assignment per verifiable outcome within each role. Give each item a clear scope, deliverable, and acceptance check. Keep tightly coupled implementation, tests, and documentation together and list their steps under that item in the plan.

Split an assignment when separate ownership, a dependency that requires a handoff, or meaningful parallel progress justifies the coordination cost. Check that parallel items can proceed independently within their write scopes. Treat available worker slots as a concurrency limit.

Before submitting the plan, consolidate items that serve the same outcome and can be delivered and verified by one worker. For example, a cache invalidation fix and its regression tests form one implementation item. An independently testable change to another subsystem can run in parallel if it has a separate write scope.
