# Implementation queue

Use `job status --next` for a short view after changes. Reconcile reports first. It shows the next local stage and one eligible item per available worker. Several workers may qualify for the same item. Dispatch it once, then refresh as needed to fill free slots. The command keeps unresolved reports visible across reads. If work stalls, inspect `job status --full` for missing inputs, staffing or dependency issues.

Run `job queue list` to see every current task in dashboard order. The output includes the total, verified candidate count and withdrawal reasons. Use `job item <id>` for the brief and dependency evidence. The queue tracks one row per implementation. Keep design, implementation, review and integration evidence in the [job ledger](job-schema.md#stages).

The `running` field in `job queue list` and `job status` records the orchestrator’s execution intent. Run `job queue start` when starting work and `job queue stop` when intentionally pausing it. While stopped, new assignments and assignment retries are rejected. Workers can still open previously sent assignments and report results. The backlog remains visible in both cases. See [steering state](team-server.md#steering-state) for reminder behavior.

Run `job queue check` before reporting that the queue is finished. It fails on an empty queue or any remaining entry, including blocked, deferred, suspended and waiting jobs or candidates awaiting review or integration. `job status` and `job queue list` show the same queue state, remaining count and first unfinished ID. `verified` counts candidate verifications, while `finished` counts fully integrated outcomes (verified items for legacy jobs). A dashboard search only filters the displayed rows. A finished queue still requires final job acceptance and cleanup.

| State | Orchestrator action |
| --- | --- |
| Ready | Prerequisites are satisfied. Dispatch as soon as an eligible worker is available. |
| Waiting | Identify the required stage, scheduled dependency or missing input and advance it. |
| Blocked | Record the specific external resource, authorization or human decision needed for this stage. Continue independent work. |
| Deferred | Only on user direction, run `job queue defer <id> --reason '<user instruction>'`. Keep the task visible and unfinished. Use `job queue resume <id>` when authorized. |

If only deferred work and its dependents remain, run `job queue stop`. A user postponement requires no job block.

## Add a task

Start with a verified blueprint under an approved contract. Keep the ticket references on every addition or update in version 6. Omit `tickets` on older jobs. Save one JSON brief per task in the job's artifacts directory. The `design` field names the verified design stage. The script checks the selected sections against its saved snapshot, including the shared section. Omit `sections` to use the entire blueprint.

```json
{
  "id": "cache-eviction",
  "design": "cache-design",
  "tickets": ["CACHE-17", "CACHE-18"],
  "sections": ["Storage"],
  "write_scope": ["src/cache", "tests/cache"],
  "context": "Cached reads survive successful writes.",
  "action": "Evict the entry after a committed update or delete.",
  "done_when": "Tests cover successful writes and failed commits.",
  "depends_on": ["storage-interface"]
}
```

```sh
job queue add --file /project/.agents/tasks/job-42/artifacts/cache-eviction.json
job queue list
```

The command adds the task and syncs the linked checklist. A dependency on `storage-interface` waits for its **integration**. Task readiness also requires a verified design and available input files. Waiting rows explain the missing prerequisite.

## Discover and schedule prerequisites

Before declaring a blocker, trace the acceptance check through its callers, interfaces and implementation. Check whether the missing capability already exists or is scheduled. Reuse existing work. Keep missing implementation within the assigned outcome when its owner already has authority to build it. For a prerequisite that another owner must deliver, the orchestrator must do the following.

1. Preserve the worker's checkpoint and [reconcile the assignment](assignments.md#resolve-handoffs). If the verified blueprint lacks the required contract, [revise it](assignments.md#design-revisions) and verify the replacement before using it.
2. Add each independently testable prerequisite with `job queue add --file <brief.json>`. Include its write scope, wiring, checks and any dependencies of its own. Keep prerequisites in separate integration groups from their consumers.
3. For an assigned outcome use `job reopen <id> --evidence '<new dependency>'`. Add the prerequisite outcome IDs to the dependent brief's `depends_on`, preserving existing dependencies. Apply the full brief with `job queue update <id> --file <brief.json>` and verify that the blueprint covers the revised main path.
4. Check `job status --next`. Fill eligible slots across independent branches. Check again after each integration so newly eligible dependents can start immediately.

For example, Serving #139 can depend on `saved-model-checkout`. Interactive Jobs #138 can depend on `network-endpoint` and `job-lifecycle`. Schedule the three backend outcomes and keep the two UI outcomes waiting for their own prerequisites. If lifecycle integration needs the endpoint first, record that edge and run checkout and endpoint work concurrently.

## Dispatch

Read reported work first. Reconcile outstanding reports before starting another assignment on the same worker. Within each state the list preserves queue priority. Choose the first ready task with a suitable worker in `eligible`, using `job status --full` to diagnose unavailable slots or prepare context. A ready task with no eligible workers stays in the queue. Only dispatch binds a worker.

```sh
job queue start
job dispatch cache-eviction --to coder-2
```

A verified candidate can still need review or integration. Check its `reason` and complete [review and integration](assignments.md#review-and-integrate). An empty ready list alone does not establish completion.

## Change priorities or scope

```sh
job queue move cache-eviction --before cache-metrics
job queue update cache-eviction --file /project/.agents/tasks/job-42/artifacts/revised.json
job queue remove cache-eviction --reason "User withdrew cache eviction"
```

- **Move** changes priority. Dependencies continue to govern dispatch.
- **Update** replaces the entire brief. Keep the ID and integration group unchanged. The file may omit `id`. Reopen the outcome with evidence before changing a previously assigned brief. Preserve acceptance checks unless the user changes scope.
- **Remove** withdraws the task and retains its original definition, evidence and history. Revise or withdraw dependents first. Reopen verified implementation work before withdrawing it. Withdrawn stage identifiers stay reserved.
- Before updating or withdrawing, reconcile active assignments, reopen blocked stages and resolve pending design revisions. Keep user acceptance rows in the plan aligned with the new scope.
