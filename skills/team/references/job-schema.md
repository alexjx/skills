# Job manifest and ledger

## Job CLI

Use this skill's script with an absolute manifest path. Examples abbreviate this command to `job`.

```sh
uv run --no-project /abs/skills/team/scripts/hc_job.py --job-file /project/.agents/tasks/job-42/job.json
```

Create the Markdown plan in the project. Keep job files outside worker write scopes. Initialize from the designated orchestrator terminal.

```sh
job init --id job-42 --project /project --plan /project/.agents/plans/job-42.md --orchestrator lead --terminal t58
```

Set the owners and slots in the generated manifest, then run `job start`. After planning, add designs and outcomes. Rerun `job start` if you add local design readings. Run `job scaffold` to append missing stage checklist links, then `job lint`. Repeat after adding outcomes. Preserve user acceptance checks as separate plan rows.

## Manifest

Merge these fields into the generated version 4 manifest. Preserve job identity, paths and the orchestrator slot. This example gives the lead design duties and a separate reviewer all three review stages.

```json
{
  "designer": "lead",
  "reviewer": "check",
  "max_parallel": 2,
  "slots": {
    "lead": {"role": "orchestrator", "workspace": "/project"},
    "check": {
      "role": "reviewer", "workspace": "/project/worktrees/integration",
      "write_scope": "Integration branch and tests"
    },
    "coder-1": {
      "role": "coder", "workspace": "/project/worktrees/cache",
      "launch": ["codex", "--no-daemon"], "reset": "/new",
      "write_scope": "src/cache and its tests"
    }
  },
  "items": {
    "design": {
      "role": "designer", "writes": true,
      "context": "Inspect base 4bd7121 and the Cache requirements in the plan.",
      "action": "Design invalidation contracts, data flow, responsibilities and checks.",
      "done_when": "Provide a blueprint with Shared and Storage sections."
    }
  },
  "outcomes": {
    "cache": {
      "design": "design", "worker": "coder-1", "sections": ["Storage"],
      "context": "Start at 4bd7121. Follow the Cache requirements.",
      "action": "Wire invalidation into update and delete paths and test both.",
      "done_when": "Reads after update return new values and reads after deletion miss. Report revision and checks."
    }
  }
}
```

Use `designer` and `reviewer` slot IDs or the orchestrator ID. A separate designer needs a workspace and write scope for the blueprint. Bind existing terminals or supply approved `launch` arrays. Keep concurrent writers in separate worktrees within the project. Set `max_parallel` for delegated assignments.

Each design can serve several outcomes. Use absolute `inputs` paths for artifacts and `skills` paths for required readings. Optional `sections` selects exact Markdown heading names and subheadings from the verified blueprint snapshot. Preamble and `Shared` are included. Omit for the full snapshot.

Use `depends_on` on outcomes for other outcomes that must be integrated first. Give independent outcomes the same `integration_group` ID for one integration after all reviews. Otherwise the reviewer integrates one outcome at a time. Keep generated stage IDs unique and within 64 characters.

## Stages

| Stage ID | Owner | Verified artifact |
| --- | --- | --- |
| `design` | Designer | Absolute blueprint path inside the project |
| `cache.approve` | Reviewer | Approved brief identifier |
| `cache` | Coding worker | Candidate revision |
| `cache.review` | Reviewer | Approved candidate revision |
| `cache.integrate` or `<group>.integrate` | Reviewer | Integrated revision with sources and checks in evidence |

`job status` counts integrated outcomes and shows each unfinished outcome's first outstanding stage. `ready` lists dispatch options, `local` lists orchestrator duties. Verified stage commands return `unlocked` for stages whose dependencies just cleared. Check worker availability before dispatch. When `check_context` appears, inspect the terminal and verify the context for that stage. Use `job item <stage>` for dependencies and brief details, `job status --full` for worker context, eligibility reasons and evidence. Use `job sync-checklist` to project verified stages onto linked rows. The orchestrator checks unlinked requirements separately.

## Work item sizing

Give each worker one independently verifiable change. Include the owning component, inputs, dependencies, implementation direction, wiring, focused tests, tightly coupled documentation and expected evidence. Split at ownership or dependency boundaries where handoffs justify the overhead.

## Existing jobs

If a saved opening or reply command points to the previous skill directory, use this skill’s `scripts/hc_job.py` with the same manifest path, IDs and arguments.

Resume versions 1–3 under their saved item definitions, checklist links and reply formats. Keep manual review and integration rows for combined roles. For pre-ledger jobs reconcile outstanding messages first, retain the original plan and records, and use `init --watchdog-config` to adopt the existing watchdog. Carry verified artifacts forward as inputs.
