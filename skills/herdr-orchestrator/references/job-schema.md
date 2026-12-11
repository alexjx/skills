# Job manifest and ledger

## Job CLI

Use the script in this skill's `scripts/` directory. In the examples below, `job` stands for this command with the absolute path to the job manifest.

```sh
uv run --no-project /abs/skills/herdr-orchestrator/scripts/hc_job.py --job-file /project/.agents/tasks/job-42/job.json
```

After the user designates the roles, create a Markdown plan file inside the project and initialize the job with the designated orchestrator's local terminal ID.

```sh
job init --id job-42 --project /project --plan /project/.agents/plans/job-42.md --orchestrator lead --terminal t58
```

`init` records the live core and orchestrator workspace and creates the ledger and watchdog configuration beside the manifest. Keep the manifest and ledger outside worker write scopes. Record the role designations below, then run `job start` in the orchestrator terminal to load the guides for the roles it holds. Add the checklist and the agreed items before running `job lint`. Use `job status` to inspect work and worker eligibility.

For an existing Markdown job, resolve outstanding legacy handoffs using their original messages and artifacts before switching to the ledger. Pass the existing config to `init --watchdog-config` to reuse its watchdog and retain its run ID and decision history. Enter remaining items in the manifest and carry forward previously verified artifacts as inputs. Keep the prior records with the plan.

## Manifest

Set `designer` and `reviewer` to the slot IDs designated by the user. Either may point to the `orchestrator` slot. Add one `coder` slot per designated coding worker. The CLI checks these choices at `job start`. This example names a separate designer and one coding worker, with the orchestrator serving as reviewer.

```json
{
  "version": 3,
  "designer": "designer-1",
  "reviewer": "lead",
  "max_parallel": 1,
  "slots": {
    "lead": {"role": "orchestrator", "workspace": "/project"},
    "designer-1": {
      "role": "designer",
      "workspace": "/project/worktrees/designer-1",
      "launch": ["codex", "--no-daemon"],
      "write_scope": "/project/.agents/tasks/job-42/cache-blueprint.md"
    },
    "coder-1": {
      "role": "coder",
      "workspace": "/project/worktrees/coder-1",
      "launch": ["codex", "--no-daemon"],
      "reset": "/new",
      "write_scope": "src/cache and its tests"
    }
  },
  "items": {
    "cache-design": {
      "role": "designer",
      "writes": true,
      "context": "Inspect base 4bd7121 and the Cache requirements section in the plan.",
      "action": "Design the cache invalidation architecture, contracts, component responsibilities, data flow, and worker scope.",
      "done_when": "Report the absolute path to cache-blueprint.md with implementation direction and acceptance checks."
    },
    "cache-implementation": {
      "role": "coder",
      "depends_on": ["cache-design"],
      "context": "Start at 4bd7121. Use the Cache requirements section in the plan and the verified Cache invalidation blueprint.",
      "action": "Wire cache invalidation into the update and delete paths and run the blueprint checks.",
      "done_when": "Reads after an update return the new value, and reads after a deletion miss the cache. Report the candidate commit and check results."
    }
  }
}
```

Every `coder` item in a new job must depend directly on a `designer` item. When `designer` names the orchestrator, keep the design item and record its blueprint with `job record-blueprint` in the orchestrator terminal. For a separate designer, use `job resolve` on the design assignment. Both commands take the blueprint's absolute file path inside the project in `--artifact`. The ledger captures the verified contents and supplies them to dependent assignments. Earlier manifest versions can resume under their recorded rules.

Use `depends_on` for required predecessors, `inputs` for required paths, and `skills` for absolute paths to required readings. Coder items write by default. Use `writes: true` and an approved write scope for a designer writing a blueprint or a separate reviewer integrating a candidate. Keep concurrent writers in separate worktrees under the project prefix. Schedule one integration at a time.

### Plan checklist

Link assignment rows to their items with `<!-- hc:item <item> -->`. Track the orchestrator's review and integration in the same plan.

```markdown
- [ ] Produce and verify the cache blueprint <!-- hc:item cache-design -->
- [ ] Approve the cache implementation brief before dispatch
- [ ] Implement and test cache invalidation <!-- hc:item cache-implementation -->
- [ ] Review and approve the exact candidate revision
- [ ] Integrate the approved revision and verify the result
```

### Separate reviewer

For a separate reviewer, create three `reviewer` items assigned to the same slot. Make brief approval depend on the designer item. Make implementation depend on both the designer item and brief approval. Make candidate review depend on implementation, then make integration depend on review. Use `writes: true` for integration and give the reviewer an approved integration workspace and write scope. Use `job context <slot> --item <item> --evidence '<observation>'` when switching the reviewer between items.

See the [assignment workflow](assignments.md) for dispatch, review, recovery, and session closure. Previously dispatched assignments keep their saved reply format.

### Work item sizing

Give each implementation worker one coherent change they can complete and verify end to end. Define the owning component, scope, inputs, dependencies, deliverable, and completion criteria. A standalone assignment justifies a separate worker when the complete outcome warrants the setup, handoff, and review.

Keep implementation, required wiring, focused unit tests, and tightly coupled documentation in the same assignment. Track related steps on its checklist. The worker writes and runs tests for the main behavior and reports the candidate revision and results together.

Split at an ownership or dependency boundary when each piece has a defined handoff and an independently verifiable result. Use parallel slots for changes that can proceed independently within their write scopes. For example, keep a cache invalidation fix, its call-site wiring, and regression tests together. An independently testable change to another subsystem can run alongside it within its own write scope.
