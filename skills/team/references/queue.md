# Implementation queue

Run `job queue list` to see every current task in dashboard order. The output includes the total, verified candidate count and withdrawal reasons. Use `job item <id>` for the brief and dependency evidence. The queue tracks one row per implementation. Keep design, approval, review and integration evidence in the [job ledger](job-schema.md#stages).

The `running` field in `job queue list` and `job status` records the orchestrator’s execution intent. Run `job queue start` when starting work and `job queue stop` when intentionally pausing it. While stopped, new assignments and assignment retries are rejected. Workers can still open previously sent assignments and report results. The backlog remains visible in both cases. See [steering state](team-server.md#steering-state) for reminder behavior.

Run `job queue check` before reporting that the queue is finished. It fails on an empty queue or any remaining entry, including blocked, suspended and waiting jobs or candidates awaiting review or integration. `job status` and `job queue list` show the same queue state, remaining count and first unfinished ID. `verified` counts candidate verifications, while `finished` counts fully integrated outcomes (verified items for legacy jobs). A dashboard search only filters the displayed rows. A finished queue still requires final job acceptance and cleanup.

## Add a task

Start with a verified blueprint. Save one JSON brief per task in the job's artifacts directory. The `design` field names the verified design stage. The script checks the selected sections against its saved snapshot, including the shared section. Omit `sections` to use the entire blueprint.

```json
{
  "id": "cache-eviction",
  "design": "cache-design",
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

The command adds the task and syncs the linked checklist. Obtain brief approval for `cache-eviction.approve`. A dependency on `storage-interface` waits for its **integration**. Task readiness also requires a verified design, approved brief and available input files. Waiting rows explain the missing prerequisite.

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
- **Update** replaces the entire brief. Keep the ID and integration group unchanged. The file may omit `id`. Reopen the approval stage with evidence before changing an approved brief, then obtain fresh approval.
- **Remove** withdraws the task and retains its original definition, evidence and history. Revise or withdraw dependents first. Reopen verified implementation work before withdrawing it. Withdrawn stage identifiers stay reserved.
- Before updating or withdrawing, reconcile active assignments, reopen blocked stages and resolve pending design revisions. Keep user acceptance rows in the plan aligned with the new scope.
