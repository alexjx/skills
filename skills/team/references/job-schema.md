# Job manifest and ledger

## Job CLI

Use this skill's script with an absolute manifest path. Examples abbreviate this command to `job`.

```sh
uv run --no-project /abs/skills/team/scripts/team_job.py --job-file /project/.agents/tasks/job-42/job.json
```

CLI output is compact JSON. For indented output, put `--pretty` before the subcommand.

Create the Markdown plan in the project. Keep job files outside worker write scopes. Initialize from the designated orchestrator terminal.

```sh
job init --id job-42 --project /project --plan /project/.agents/plans/job-42.md --orchestrator lead --terminal t58
```

Complete [planning](design.md) first. Declare the approved coder templates, shared contracts, designs and outcome briefs in the manifest. Run `job start`, `job scaffold` to append missing stage checklist links and `job lint` to validate. Use `job start --retained` in the same lead session to skip unchanged guides. Use plain `job start` after context loss or a session change. Use [queue commands](queue.md) for subsequent tasks backed by verified blueprints. Preserve user acceptance checks as separate plan rows.

## Task directory and worktrees

`job init` creates `.agents/tasks/<job-id>/` under the project. Keep the manifest there as `job.json`, durable evidence and blueprints in `artifacts/`, and temporary logs, fixtures and test output in `tmp/`. Use slot subdirectories for concurrent scratch work. Leave permanent tests and fixtures in the implementation. The CLI does not delete artifacts or scratch files.

For new workers, `job worker add` prepares a managed worktree by default. For a slot already declared in the manifest, use the job CLI for each new temporary Git worktree. Set the slot workspace to the absolute task directory plus `worktrees/<slot>` before creation. From the orchestrator terminal, create it before binding or launching the worker. For example, to keep commits on a new branch starting at the agreed base, run

```sh
job worktree create coder-1 --base 4bd7121 --branch job-42-cache
```

The default base is HEAD. Omitting `--branch` creates a detached checkout. Keep the slot and path unchanged until removal. Existing user worktrees can still be assigned as external workspaces and stay outside managed cleanup.

After verified integration and worker release, run `job worktree remove coder-1`. Preserve HEAD on a local branch or tag first. If removal reports changes, untracked or ignored files, inspect them and retain needed work before retrying. Never force removal. Blocked work and rework keep their checkouts. Removal preserves branches and tags. If the checkout was already removed through Git, retry the same command to reconcile the ledger. `job complete` requires every managed checkout to be reconciled.

## Manifest

Merge these fields into the generated version 6 manifest. Preserve job identity, paths and the orchestrator slot. The technical lead automatically owns both design and review. Only coding workers need Herdr slots.

```json
{
  "max_parallel": 2,
  "templates": {"coder": ["local-coder", "hosted-coder"]},
  "contracts": {
    "architecture": {
      "artifact": "/project/.agents/tasks/job-42/artifacts/cache-contract.md",
      "baseline": "4bd7121"
    }
  },
  "items": {
    "design": {
      "role": "designer", "writes": true, "depends_on": ["architecture"],
      "context": "Inspect the approved contract and the Cache requirements in the plan.",
      "action": "Prepare the invalidation blueprint against integrated code.",
      "done_when": "Trace update and delete through commit and eviction. Supply the five required blueprint sections across Shared and Storage with a worked main-path check."
    }
  },
  "outcomes": {
    "cache": {
      "design": "design", "tickets": ["CACHE-17", "CACHE-18"],
      "write_scope": ["src/cache", "tests/cache"], "sections": ["Storage"],
      "context": "Follow the Cache requirements.",
      "action": "Wire invalidation into update and delete paths and test both.",
      "done_when": "Reads after update return new values and reads after deletion miss. Report revision and checks."
    }
  }
}
```

Use one shared contract for a cohesive design. Its artifact is a project-local snapshot of the agreed architecture, interfaces, invariants and checks with links to the planning sources. Pin the baseline revision. Each key generates a local [independent review stage](roles/reviewer.md#review-shared-design). For separate contracts, declare upstream contract IDs in the consuming contract’s `depends_on`. This propagates revisions through dependent approvals. Each blueprint item must depend directly on its applicable contract stages. Keep implementation dependencies on outcomes separate from shared design dependencies.

Provide a nonempty `tickets` list of tracker IDs, URLs or local references for each outcome. Keep every ticket’s checks in the brief or selected blueprint. Use `job worker add coder-1 --template local-coder` to provision a coding worker when needed. Outcomes take their write scope from the brief. Existing jobs with a pinned worker retain that constraint. Use separate Git worktrees for concurrent writers, including integration. Ordinary subdirectories share the checkout even when ignored. Set `max_parallel` for delegated assignments.

Each design can serve several outcomes. Use absolute `inputs` paths for artifacts and `skills` paths for required task readings. Role guides follow assigned duties automatically. A coder gets the worker guide. A lead who owns design and review gets both guides. Optional `sections` selects exact Markdown heading names and subheadings from the verified blueprint snapshot. Preamble and `Shared` are included. Omit for the full snapshot.

For example, `job design preview cache --artifact /project/.agents/tasks/job-42/artifacts/cache.md` validates all slices linked to the design and returns the cache brief and its selected draft text. Preview leaves the ledger untouched. It reads the current file each time. Use `job item cache` to inspect the saved snapshot after verification.

For versions 4 and later, `job item <design>` and delegated design assignments include the linked outcome briefs. Both `record-blueprint` and verified designer `resolve` check each outcome’s selected text before saving. Use nonempty Markdown headings named `Architecture`, `Components`, `Interfaces`, `Implementation` and `Verification` as described in the [designer guide](roles/designer.md#prepare-the-blueprint). Previously verified snapshots remain available. Reopen designs that fail substantive review.

Use `depends_on` on outcomes for other outcomes that must be integrated first. Give independent outcomes the same `integration_group` ID for one integration after all reviews. Otherwise the reviewer integrates one outcome at a time. Keep generated stage IDs unique and within 64 characters.

## Model selection

Replace example template names with approved entries from `job templates`. Herdr owns the executable, provider and model configuration. See [worker selection and replacement](workers.md). Keep credentials out of the job and plan. Use an interactive coding client that can run the supplied job commands and access the project.

## Stages

| Stage ID | Owner | Verified artifact |
| --- | --- | --- |
| `architecture` | Lead | Contract revision, independent assessment and lead evidence |
| `design` | Lead | Absolute blueprint path inside the project |
| `cache` | Coding worker | Candidate revision |
| `cache.review` | Lead | Exact same revision ID recorded for `cache` |
| `cache.integrate` or `<group>.integrate` | Lead | Integrated revision with sources and checks in evidence |

`job status` counts integrated outcomes and shows each unfinished outcome's first outstanding stage. `ready` lists dispatch options, `local` lists orchestrator duties. Verified stage commands return `unlocked` for stages whose dependencies just cleared. Check worker availability before dispatch. When `check_context` appears, inspect the terminal and verify the context for that stage. Use `job item <stage>` for dependencies and brief details, `job status --full` for worker context, eligibility reasons and evidence. Use `job sync-checklist` to project verified stages onto linked rows. The orchestrator checks unlinked requirements separately.

## Assignment timing

The ledger records `dispatched_at`, `started_at`, `reported_at` and `resolved_at` in Unix milliseconds on each delegated assignment as events occur. New assignments start at worker acknowledgement. Delivery alone leaves the assignment awaiting acknowledgement. Historical timestamps retain their original meaning. Recovering a brief preserves its original timestamps. Rework dispatched as a new assignment gets its own timestamps. Locally recorded stages have only a resolution time. The [dashboard](team-server.md) uses these optional fields without backfilling older records.

## Work item sizing

The orchestrator owns assignment sizing as part of planning. Minimize the number of handoffs required to deliver independently verified work within the team's implementation and review capacity. Choose the largest cohesive assignment that one worker can independently implement, test and correct, and that the reviewer can reliably assess.

- **Requirement** — A behavior the completed feature must satisfy.
- **Assignment** — A cohesive implementation responsibility delegated to one worker.
- **Acceptance check** — An independently verifiable result of an assignment.

One implementation outcome in the queue can cover multiple requirements and acceptance checks. Keep each check visible in the plan.

### Consolidate related work

Keep work together when it shares any of the following and consolidation fits both worker and reviewer capacity.

- Business responsibility or data ownership.
- Implementation context, callers or persistence structures.
- Transaction boundaries or lifecycle invariants.
- Test fixtures or verification environments.
- Edits that would otherwise require coordination between workers.

Include implementation, wiring, focused tests, related documentation and corrections in the same assignment. For example, one worker can own cache invalidation on update and delete with both read-back checks. Use existing contracts where sufficient. Never add an API or unrelated work to enlarge an assignment.

### Split only when justified

Split when one or more of these conditions justify the extra handoffs.

- Independent responsibilities can progress concurrently with stable interfaces and disjoint write ownership.
- A prerequisite must be integrated before another outcome can proceed.
- The combined work exceeds the selected worker's effective context, implementation or verification capacity.
- Independent failure or rollback boundaries materially reduce risk.
- The combined candidate would be difficult to review reliably.

An independently testable behavior alone does not justify a separate assignment.

### Review the decomposition

Before dispatch, compare adjacent assignments.

1. Could one worker complete both with substantially less repeated investigation or verification?
2. Would separate workers need to negotiate interfaces, synchronize edits or exchange intermediate results?
3. Can each worker finish using its approved blueprint and integrated dependencies without routine communication?
4. Can the reviewer reliably assess the combined candidate?
5. Does the added parallelism justify another dispatch, review, integration and possible rework cycle?

Merge assignments when doing so reduces total delivery effort within worker and reviewer capacity. Treat concurrency as an upper bound. Never split cohesive work merely to occupy available workers.

## Existing jobs

Versions 4 and 5 retain their saved designer and reviewer slots, including delegated review and integration. Use `job resolve` for delegated stages. Version 4 retains the saved `<outcome>.approve` brief stage before implementation. Reopen that stage before changing an approved brief. Complete it through the designated reviewer. Resume existing jobs with their original versions. New jobs require shared contract approval before blueprint verification.

Existing `hc_job.py` commands still work. If a saved opening or reply command points to the previous skill directory, use this skill’s `scripts/team_job.py` with the same manifest path, IDs and arguments.

Resume versions 1–3 under their saved item definitions, checklist links and reply formats. Keep manual review and integration rows for combined roles. For pre-ledger jobs reconcile outstanding messages first, retain the original plan and records, and use `init --server-config` to adopt the existing monitoring configuration. Carry verified artifacts forward as inputs.
