# Job manifest and ledger

## Job CLI

Use the script in this skill's `scripts/` directory. In the examples below, `job` stands for this command with the absolute path to the job manifest.

```sh
uv run --no-project /abs/skills/herdr-orchestrator/scripts/hc_job.py --job-file /project/.agents/tasks/job-42/job.json
```

Create a Markdown plan with a checklist inside the project, then initialize the job with the orchestrator's local terminal ID.

```sh
job init --id job-42 --project /project --plan /project/.agents/plans/job-42.md --orchestrator lead --terminal t58
```

`init` records the live core and orchestrator workspace and creates the ledger and watchdog configuration beside the manifest. Keep the manifest and ledger outside worker write scopes. Add the agreed slots and items before running `job lint`, which checks that linked checklist rows name existing items. Use `job status` to inspect work and worker eligibility on either a new or resumed job.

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

### Plan checklist

Append `<!-- hc:item cache-implementation -->` to link a checklist row to a manifest item. Run `job sync-checklist` to update linked rows from verified items. Record evidence for unlinked acceptance steps in the plan.

## Review and integration

When review is required, dispatch integration only after the plan's named review owner approves the exact candidate. Set up the dependency that matches the plan's review owner.

- **Orchestrator review.** Use an unlinked review row in the plan and make integration depend on implementation. Personally inspect and check the candidate. Record its revision, verdict, findings, and evidence in the plan before dispatching integration, even if `status` already lists it as ready.
- **Worker review.** Create a reviewer item and make integration depend on it. Give the reviewer the exact candidate, criteria, plan and design inputs, and verification evidence. Resolve the required review as verified for integration only after confirming that its approval covers that candidate.

If the queued review conflicts with the plan, reconcile active assignments and reopen verified items as needed before changing the queue. Keep prior reports as evidence and follow the agreed reassignment process for ownership changes.

## Handoffs and recovery

The CLI verifies the recorded core, local terminal IDs, live foreground directories, and allowed statuses before sending. Both directories must be inside the project prefix, or match exactly for legacy jobs without a prefix.

- Use `job dispatch cache-implementation --to coder-1` to persist and send an assignment. Use `job message ASSIGNMENT_ID.report` to inspect the saved outcome, including its `Skills read` section.
- Run `job resolve ASSIGNMENT_ID verified --artifact 'exact revision or artifact path' --evidence 'verification performed'`. Use `retry` or `blocked` for unresolved work. Use `--progress` when evidence shows progress during an unresolved round. Use `--recovered` after verifying a checkpoint and resolving the handoff when the original report is unavailable.
- When delivery is ambiguous, inspect the receiving terminal and saved message. Use `job delivery MESSAGE_ID observed --evidence 'receipt evidence'` after confirming receipt, or `job delivery MESSAGE_ID retry --evidence 'inspection showing no delivery'` after confirming it did not arrive. The tool reuses the saved message and ID. Resolve any active assignment before replacing its worker.
- Use `job reopen ITEM --evidence 'reason'` to clear a blocker or invalidate prior verification and dependent items. The `stalled` field flags items after two unresolved attempts without recorded progress.

## Role execution

| Role | Responsibility and outcome |
| --- | --- |
| Orchestrator | Own dispatch, dependencies, blockers, and delivery. |
| Planner | Personally read the request and repository context. Prepare and revise the plan, applying [work item sizing](#work-item-sizing) and recording the sequence, dependencies, and acceptance checks. |
| Designer | Personally inspect the relevant documents and code. Decide, author, and revise the design, including interfaces, data flow, and failure behavior. |
| Coder | Verify the starting revision and plan and design inputs. Implement within scope, run checks, and report the candidate. Route design gaps back through the orchestrator. |
| Reviewer | Check the exact candidate against the criteria and report the decision and findings. When reviewing a plan, check assignment boundaries and completion criteria against [work item sizing](#work-item-sizing). |
| Integrator | Integrate approved heads and report the source revisions with the verified result. Escalate conflicts that require a design or product decision. |

For code corrections, start from the prior candidate head and review the full diff from the original base.

### Work item sizing

Give each worker one outcome they can complete and verify in a single assignment. Size implementation by architectural responsibility. Define the scope, owning component, inputs, dependencies, deliverable, and completion criteria.

Keep the implementation, required wiring, essential unit tests, and tightly coupled documentation together. The worker writes and runs those tests for the main behavior and reports the results before handoff.

Split work where separate ownership, a necessary handoff, or meaningful parallel progress justifies the coordination cost. Check that parallel items can proceed independently within their write scopes. A cache invalidation fix and its regression tests belong together. An independently testable change to another subsystem can run in parallel within its own write scope.
