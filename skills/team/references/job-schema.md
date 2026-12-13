# Job manifest and ledger

## Job CLI

Use this skill's script with an absolute manifest path. Examples abbreviate this command to `job`.

```sh
uv run --no-project /abs/skills/team/scripts/team_job.py --job-file /project/.agents/tasks/job-42/job.json
```

Create the Markdown plan in the project. Keep job files outside worker write scopes. Initialize from the designated orchestrator terminal.

```sh
job init --id job-42 --project /project --plan /project/.agents/plans/job-42.md --orchestrator lead --terminal t58
```

Set the owners and slots in the generated manifest, then run `job start`. After planning, add designs and outcomes. Rerun `job start` if you add local design readings. Run `job scaffold` to append missing stage checklist links, then `job lint`. Repeat after adding outcomes. Preserve user acceptance checks as separate plan rows.

## Task directory and worktrees

`job init` creates `.agents/tasks/<job-id>/` under the project. Keep the manifest there as `job.json`, durable evidence and blueprints in `artifacts/`, and temporary logs, fixtures and test output in `tmp/`. Use slot subdirectories for concurrent scratch work. Leave permanent tests and fixtures in the implementation. The CLI does not delete artifacts or scratch files.

Use the job CLI for each new temporary Git worktree. Set the slot workspace to the absolute task directory plus `worktrees/<slot>` before creation. From the orchestrator terminal, create it before binding or launching the worker. For example, to keep commits on a new branch starting at the agreed base, run

```sh
job worktree create coder-1 --base 4bd7121 --branch job-42-cache
```

The default base is HEAD. Omitting `--branch` creates a detached checkout. Keep the slot and path unchanged until removal. Existing user worktrees can still be assigned as external workspaces and stay outside managed cleanup.

After verified integration and worker release, run `job worktree remove coder-1`. Preserve HEAD on a local branch or tag first. If removal reports changes, untracked or ignored files, inspect them and retain needed work before retrying. Never force removal. Blocked work and rework keep their checkouts. Removal preserves branches and tags. If the checkout was already removed through Git, retry the same command to reconcile the ledger. `job complete` requires every managed checkout to be reconciled.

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
      "role": "reviewer", "workspace": "/project/.agents/tasks/job-42/worktrees/check",
      "launch": ["codex", "--no-daemon", "--model", "LARGE_MODEL"],
      "write_scope": "Integration branch and tests"
    },
    "coder-1": {
      "role": "coder", "workspace": "/project/.agents/tasks/job-42/worktrees/coder-1",
      "launch": ["codex", "--no-daemon", "--oss", "--local-provider", "ollama", "--model", "SMALL_LOCAL_MODEL"],
      "reset": "/new",
      "write_scope": "src/cache and its tests"
    }
  },
  "items": {
    "design": {
      "role": "designer", "writes": true,
      "context": "Inspect base 4bd7121 and the Cache requirements in the plan.",
      "action": "Design invalidation contracts, data flow, responsibilities and checks.",
      "done_when": "Trace update and delete through commit and eviction. Supply the five required blueprint sections across Shared and Storage with success and rollback checks."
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

For version 4, `job item <design>` and delegated design assignments include the linked outcome briefs. Both `record-blueprint` and verified designer `resolve` check each outcome’s selected text before saving. Use nonempty Markdown headings named `Architecture`, `Components`, `Interfaces`, `Implementation` and `Verification` as described in the [designer guide](roles/designer.md#prepare-the-blueprint). Previously verified snapshots remain available. Reopen designs that fail substantive review.

Use `depends_on` on outcomes for other outcomes that must be integrated first. Give independent outcomes the same `integration_group` ID for one integration after all reviews. Otherwise the reviewer integrates one outcome at a time. Keep generated stage IDs unique and within 64 characters.

## Model selection

Replace the example model IDs with available models and use a client executable that supports the shown arguments. The example assumes a running Ollama service with a tool-capable model installed. For a cheap hosted coder use `["codex", "--no-daemon", "--model", "SMALL_HOSTED_MODEL"]`. A separate designer can use the reviewer's launch pattern with its own large model.

Herdr passes each launch array as arguments. Binding an existing terminal does not change its model. A local inference endpoint alone cannot act as a worker. Use an interactive coding client that can run the supplied job commands and access the project. Keep credentials out of launch arguments and job files.

## Stages

| Stage ID | Owner | Verified artifact |
| --- | --- | --- |
| `design` | Designer | Absolute blueprint path inside the project |
| `cache.approve` | Reviewer | Approved brief identifier |
| `cache` | Coding worker | Candidate revision |
| `cache.review` | Reviewer | Exact same revision ID recorded for `cache` |
| `cache.integrate` or `<group>.integrate` | Reviewer | Integrated revision with sources and checks in evidence |

`job status` counts integrated outcomes and shows each unfinished outcome's first outstanding stage. `ready` lists dispatch options, `local` lists orchestrator duties. Verified stage commands return `unlocked` for stages whose dependencies just cleared. Check worker availability before dispatch. When `check_context` appears, inspect the terminal and verify the context for that stage. Use `job item <stage>` for dependencies and brief details, `job status --full` for worker context, eligibility reasons and evidence. Use `job sync-checklist` to project verified stages onto linked rows. The orchestrator checks unlinked requirements separately.

## Work item sizing

Give each worker a substantial, independently verifiable outcome. Before splitting, name the behavior or invariant the worker owns, the boundary where it can be observed and the check that proves it. Keep implementation, wiring, focused tests and tightly coupled documentation together. If a fragment has no meaningful result until a sibling task lands, combine them or split at a contract that can be exercised independently.

For example, assign cache invalidation on update and delete with its read-back tests together. Separate tasks for adding a helper, calling it and testing it would force three handoffs for one behavior. An existing contract is sufficient. Never add an API or unrelated work to make an assignment look substantial.

## Existing jobs

Existing `hc_job.py` commands still work. If a saved opening or reply command points to the previous skill directory, use this skill’s `scripts/team_job.py` with the same manifest path, IDs and arguments.

Resume versions 1–3 under their saved item definitions, checklist links and reply formats. Keep manual review and integration rows for combined roles. For pre-ledger jobs reconcile outstanding messages first, retain the original plan and records, and use `init --server-config` to adopt the existing monitoring configuration. Carry verified artifacts forward as inputs.
