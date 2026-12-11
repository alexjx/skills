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

Add only agreed slots and worker items to the JSON created by `init`. The slot and item keys are stable identifiers. This example uses the usual setup with the orchestrator reviewing and integrating one worker's change.

```json
{
  "max_parallel": 1,
  "slots": {
    "lead": {"role": "orchestrator", "workspace": "/project"},
    "coder-1": {
      "role": "coder",
      "workspace": "/project/worktrees/coder-1",
      "launch": ["codex", "--no-daemon"],
      "reset": "/new",
      "write_scope": "src/cache and its tests"
    }
  },
  "items": {
    "cache-implementation": {
      "role": "coder",
      "context": "Start at 4bd7121. Use the Cache requirements section in the plan and the Cache invalidation section in design.md.",
      "inputs": ["/project/.agents/tasks/job-42/design.md"],
      "action": "Wire cache invalidation into the update and delete paths and run the checks in design.md.",
      "done_when": "Reads after an update return the new value, and reads after a deletion miss the cache. Report the candidate commit and check results."
    }
  }
}
```

Use `depends_on` for required predecessors. The script checks dependencies, path availability, bound roles, worker context, active write workspaces, and concurrency at dispatch. It copies verified dependency artifacts and evidence into assignments. Use `inputs` for required paths and `skills` for absolute paths to required readings. `writes` defaults to true for coder and integrator items. Set it explicitly for other items that need a write scope. Keep concurrent writers in separate worktrees under the project prefix. Schedule one integration at a time.

### Plan checklist

Append `<!-- hc:item cache-implementation -->` to link the worker's row to the manifest item. Track the orchestrator's review and integration in the same plan. Run `job sync-checklist` to update linked rows from verified items and record evidence for unlinked rows yourself.

```markdown
- [ ] Approve the cache implementation brief before dispatch
- [ ] Implement and test cache invalidation <!-- hc:item cache-implementation -->
- [ ] Review and approve the exact candidate revision
- [ ] Integrate the approved revision and verify the result
```

## Review and integration

Before dispatch, the review owner [checks the implementation brief](roles/reviewer.md#before-implementation-dispatch). Record approval before the worker starts. If rework changes the approved design, reopen the brief approval item or mark the unlinked approval row pending and verify the updated brief before redispatch.

The implementation report starts review. After checking the candidate and its test evidence, resolve the implementation assignment as `verified` with the exact candidate revision so review can use it. Keep the implementation worker's session and worktree available until integration is verified.

1. **Review the candidate.** The review owner follows the [candidate review guide](roles/reviewer.md#review-the-result) and records the verdict for the exact candidate revision.
2. **Return requested changes.** Resolve any active review or integration assignment as `retry` with the findings. Run `job reopen` on the verified implementation item to invalidate dependent verification, and mark affected unlinked checklist rows pending. Add the prior candidate revision and actionable findings to the reopened item's `context` in the manifest. Redispatch to the same worker in the same session and worktree. The worker starts from that revision, fixes the findings, reruns the affected checks, and reports a candidate for fresh review.
3. **Integrate the approved candidate.** The integration owner follows the [integration steps](roles/reviewer.md#integrate-the-approved-candidate). Route any candidate changes through the same rework and review loop. Verified integration allows [worker closure](workers.md#close-a-worker).

Record the review and integration ownership in the plan.

- **Orchestrator by default.** Track brief approval, candidate review, and integration as unlinked checklist rows. Personally do each and record its evidence.
- **Separate reviewer named in the plan.** Give the brief review item the draft assignment, design, and requirements references. Make implementation depend on the reviewer's brief approval. Make candidate review depend on implementation and the integration item depend on candidate review. Use `role: reviewer` for all three reviewer items and `writes: true` for integration. Give that reviewer an approved integration workspace and write scope. Resolve each review as verified only after confirming what it approved. Send all three items to the same reviewer. When switching items, use `job context <slot> --item <item> --evidence <evidence>` to record verified context before dispatch.

If the queued review conflicts with the plan, reconcile active assignments and reopen verified items as needed before changing the queue. Keep prior reports as evidence and follow the agreed reassignment process for ownership changes.

## Handoffs and recovery

The CLI verifies the recorded core, local terminal IDs, live foreground directories, and allowed statuses before sending. Both directories must be inside the project prefix, or match exactly for legacy jobs without a prefix.

- Use `job dispatch cache-implementation --to coder-1` to persist and send an assignment. Use `job message ASSIGNMENT_ID.report` to inspect the saved outcome, including its `Skills read` section.
- Run `job resolve ASSIGNMENT_ID verified --artifact 'exact revision or artifact path' --evidence 'verification performed'`. Use `retry` or `blocked` for unresolved work. Use `--progress` when evidence shows progress during an unresolved round. Use `--recovered` after verifying a checkpoint and resolving the handoff when the original report is unavailable.
- When delivery is ambiguous, inspect the receiving terminal and saved message. Use `job delivery MESSAGE_ID observed --evidence 'receipt evidence'` after confirming receipt, or `job delivery MESSAGE_ID retry --evidence 'inspection showing no delivery'` after confirming it did not arrive. The tool reuses the saved message and ID. Resolve any active assignment before replacing its worker.
- Use `job reopen ITEM --evidence 'reason'` to clear a blocker or invalidate prior verification and dependent items. The `stalled` field flags items after two unresolved attempts without recorded progress.

## Role guides

| Role | Owns |
| --- | --- |
| [Orchestrator](../SKILL.md) (`orchestrator`) | Planning, design, dispatch, and job completion. Owns review and integration by default. |
| [Worker](roles/worker.md) (`coder`) | Implementation, wiring, focused tests, and requested corrections. |
| [Reviewer](roles/reviewer.md) (`reviewer`) | Brief approval, candidate review, and verified integration. |

Assignments point to the receiving role's guide and any task-specific `skills`. When an approved plan explicitly splits these responsibilities, `planner` and `designer` use the [planning and design guide](planning-and-design.md), and `integrator` uses the [reviewer's integration steps](roles/reviewer.md#integrate-the-approved-candidate). Saved jobs keep their recorded role labels and assignments.

### Work item sizing

Give each implementation worker one coherent change they can complete and verify end to end. Define the owning component, scope, inputs, dependencies, deliverable, and completion criteria. A standalone assignment justifies a separate worker when the complete outcome warrants the setup, handoff, and review.

Keep implementation, required wiring, focused unit tests, and tightly coupled documentation in the same assignment. Track related steps on its checklist. The worker writes and runs tests for the main behavior and reports the candidate revision and results together.

Split at an ownership or dependency boundary when each piece has a defined handoff and an independently verifiable result. Use parallel slots for changes that can proceed independently within their write scopes. For example, keep a cache invalidation fix, its call-site wiring, and regression tests together. An independently testable change to another subsystem can run alongside it within its own write scope.
