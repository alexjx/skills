# Workflow and messages

Keep one job ID across phases. Use the item ID to identify work and the message ID to identify a dispatch or report.

## Shared message header

Use this header, a blank line, and the message body.

```text
Type: <intent, such as IMPLEMENTATION_TASK or REVIEW_REQUEST>
Subject: <short action or outcome>
Job/item: <job-id/item-id>
Message ID: <unique ID, reused for delivery retries>
From: <Agent ID> | <hc terminal ID> | <active role>
To: <Agent ID> | <hc terminal ID> | <receiving role>
```

## Assignment

Send essential context inline. For complex design or large artifacts, give an accessible in-tree path, section, and revision. For code, give the worktree and exact starting revision. Resolve missing dependencies before dispatch.

Copy this body beneath the header. Fill in the task details, paths, and reply fields. Leave only `<outcome>` for the worker. Include the reading and reply instructions in every assignment, including follow-ups.

```text
Herdr core: <core.id>
Project prefix: <canonical absolute project directory>
Workspace: <task working directory, when needed>
Job plan: <absolute path to the job plan and checklist>

Read first: Read <absolute path to herdr-orchestrator/SKILL.md> and <required task skill paths>. Read the output of hc --skill. Reply BLOCKED if required reading is unavailable.
Context: <essential decisions, input version or checkpoint, and any exact file or section needed>
Action: <what to do next and the permitted write scope>
Done when: <expected result and checks or evidence>

Required final action: Verify the route within Herdr core and Project prefix. Fill in <outcome> with the result, revision or artifact, checks, and Skills read. Start a blocker with BLOCKED and name the obstacle and missing input. Run this command even if no changes were needed. Confirm the JSON returns a delivery turn before ending your turn.

env HC_TERMINAL_ID=<worker terminal ID> hc send --json <return terminal ID> "$(cat <<'HERDR_REPORT'
Type: WORKER_OUTCOME
Subject: <item> outcome
Job/item: <job-id/item-id>
Message ID: <assignment message ID>.report
In response to: <assignment message ID>
From: <worker Agent ID> | <worker terminal ID> | <role>
To: <orchestrator Agent ID> | <return terminal ID> | orchestrator

<outcome>
HERDR_REPORT
)"
```

For legacy exact-directory scope, state that requirement in the reply instructions.

## Worker outcome

Use the reply command after [verifying the route](local-agents.md#verify-locality-before-delivery). Summarize the result, exact base/head or artifact version, checks, and limitations. For reviews, include the decision and findings. For `BLOCKED`, distinguish completed work from pending work and name the input or decision needed. List the skills actually read, including `hc --skill`, under `Skills read`.

## Handoff rules

Only the orchestrator assigns work. Workers send one outcome or blocker to the orchestrator and leave dispatch and corrections to that role. Skip acknowledgements, routine progress reports, worker-to-worker messages, and worker-dispatched subagents.

1. **Record and send.** Record the assignment ID, owner, inputs, and expected result in the plan and set the [worker's active assignment](workers.md#track-work-per-worker). Retain the message, [verify locality](local-agents.md#verify-locality-before-delivery), send, and check delivery.
2. **Verify and close.** Match sender, job/item, and `In response to`. Verify the result version, checks, and `Skills read`. Record the report once. Resolve handoff and write ownership before clearing the active assignment. Leave blocked work unchecked and missing or uncertain reports pending.
3. **Continue.** [Dispatch ready work](../SKILL.md#dispatch-ready-work) after the handoff. Request missing evidence before dependent work. Give any follow-up a new message ID and cite the outcome or decision it follows.

Inspect failed or uncertain delivery before retrying the same message ID and content. If the route is unavailable, surface the blocker in the current session and keep the handoff pending.

## Role execution

When roles share an agent, record local deliverables against the same criteria as delegated work.

| Role | Responsibility and outcome |
| --- | --- |
| Orchestrator | Manage dependencies, blockers, and the checklist. Give reviewers the goal, criteria, plan, design, exact candidate, and evidence. |
| Planner | Read the request and repository context. Define tasks, order, dependencies, and acceptance checks. Surface unresolved choices. |
| Designer | Personally read relevant docs and code and make all design edits. Cover data flow, boundaries, interfaces, and failures. Resolve design blockers before coding. |
| Coder | Verify the starting revision. Implement assigned code and tests in scope, surface design gaps, run checks, and commit as authorized. Report the candidate and evidence. |
| Reviewer | Check the exact candidate against the criteria. Return or record the decision and evidence. Route findings through the orchestrator to the designer, coder, or planner. |
| Integrator | Integrate approved heads, record source and result revisions, and verify the result. Report unblocked work and escalate unclear conflicts. |

Use the existing workspace for a solo writer and separate writable worktrees for concurrent writers. On corrections, start from the prior candidate head and review the full diff from the original base. The integration owner writes the integration branch, serializes integrations, and reviews conflict resolutions that change behavior.

## Tracking and recovery

On resume, match messages to the recorded job, sender, route, round, and artifact version. Reconcile worker records, checklist, and checkpoints against artifacts and history. Skip handled message IDs. Resolve delivery and write ownership before replacing a worker or replaying work. Keep shared artifacts in the in-tree task directory and link absolute paths.

## Progress and repetition

Honor user budgets. Count progress when evidence closes an item, failing checks decrease without new failures, or diagnostics identify a cause or viable approach. Track finding IDs and exclude duplicate messages from round counts.

After two rounds without progress, inspect prior attempts and the root cause. Try a different justified approach or report `BLOCKED` with findings, rounds or revisions, attempts, and the decision needed.
