# Workflow and messages

Use the confirmed role map and routes. Roles may share agents but keep their acceptance checks. For non-code work, substitute versioned artifacts for Git SHAs. See [local agent routing](local-agents.md) for `hc` setup, caller identity, and directory checks.

Keep the same job ID across roles and phases. The item identifies the assignment within the job.

## Required information only

Send essential context inline with `hc send`. For complex design or a substantial artifact, use an accessible in-tree file and give its absolute path, relevant section, and revision when needed. Include the reason it matters, next action, and acceptance checks in the message.

## Shared message header

Use this header for assignments and worker reports, then a blank line and a free-form body. [Watchdog notifications](watchdog.md#behavior-and-recovery) use the watchdog run ID in `Job/item`.

```text
Type: <intent chosen by sender>
Subject: <short action or outcome>
Job/item: <job-id/item-id>
Message ID: <unique ID, reused for delivery retries>
From: <Agent ID> | <hc terminal ID> | <active role>
To: <Agent ID> | <hc terminal ID> | <receiving role>
```

Worker outcomes add `In response to: <assignment message ID>`. A follow-up assignment gets a new message ID and cites the outcome or decision that triggered it. The orchestrator resolves addresses from the confirmed role map. Workers use `From`, `Assigned agent`, and `Return to` from their assignment.

Use short subjects, paragraphs for context, and bullets for lists. Send plain text or Markdown with `hc`.

## Type and body

Choose an intent label such as `IMPLEMENTATION_TASK`, `REVIEW_REQUEST`, or `BLOCKED`. Reuse labels for the same intent within a job. Use message evidence and the confirmed role map to decide the next action.

### Assignment

Give a fresh worker the minimum needed to act. Include the prior decision or checkpoint when it affects the next action. For code, give the worktree and exact base or starting head. Recover any missing dependency before dispatch.

Copy this body beneath the shared header in the text passed to `hc send`. Fill in the task details and accessible absolute paths. Keep the complete `Read first` and `Send report` instructions in every assignment, including follow-ups and resumed work. The worker replaces the report-text placeholder with its actual outcome when sending the reply.

```text
Assigned agent: <Agent ID> | <address> | <role>
Return to: <orchestrator Agent ID> | <address> | orchestrator
Herdr core: <core.id>
Project prefix: <canonical absolute project directory>
Workspace: <task working directory, when needed>
Job plan: <absolute path to the job plan and checklist>

Read first: Read <absolute path to herdr-orchestrator/SKILL.md>, its worker instructions, and <required task skill paths>. Run hc --skill and read the output. Send BLOCKED if required reading is unavailable.
Context: <essential decisions, input version or checkpoint, and any exact file or section needed>
Action: <what to do next and the permitted write scope>
Done when: <expected result and checks or evidence>

Send report:
Verify the route within Herdr core and Project prefix. When complete or blocked, run env HC_TERMINAL_ID=<assigned worker terminal ID> hc send --json <return terminal ID> '<actual report>'.
Use a new Message ID, this Job/item, and In response to: <assignment message ID>. Report the result, version, checks, and Skills read, or the blocker and missing input. Verify delivery before yielding.
```

Check the exact outgoing text before sending. It must include the action, inputs, success criteria, required reading, and return command even when the full plan or artifact is linked. For a job using exact-directory scope, state that scope in the send instructions. If the return route is unavailable, report `BLOCKED` locally and keep the handoff pending.

Use safe shell quoting for the actual report text. The worker may link an artifact or report file in the message.

### Worker outcome

Address the orchestrator with accomplishment, artifacts or exact base/head, checks, findings, and limitations. Include a `Skills read` line naming the required skills actually read and `hc --skill`. Reviews include the decision and evidence. Omit next action, completion route, onward recipients, dispatch requests, and suggested jobs. Findings may describe defects and violated criteria but never assign corrections.

Example body:

Implementation of parser-fix is complete.

Candidate: <full base SHA>..<full head SHA>

Skills read: herdr-orchestrator, hc --skill.

Checks:

- Parser regression tests passed.
- Export round-trip tests passed.

### Blocker or context request

Use the assignment's `Send report` route. State the affected work, obstacle, evidence, and exact information or decision needed. Separate accomplished work from pending work.

Example: “As reviewer for parser-fix, I need the acceptance criteria for candidate <head SHA>. Review is pending. Please provide the criteria or their file location.”

## Handoff rules

Only the orchestrator assigns work. Workers report outcomes, findings, and blockers to the orchestrator. Skip readiness, acknowledgement, and routine progress messages. Worker-to-worker messages and worker-dispatched subagents are forbidden.

1. **Record and send.** In the job plan, record the pending assignment ID, owner, inputs, and expected result. Set the [worker record](workers.md#track-work-per-worker) to that assignment. Retain the message for delivery retries. [Verify locality](local-agents.md#verify-locality-before-delivery), send, and check delivery.
2. **Verify and close.** Match the report's sender, job/item, and `In response to` to the assignment. Verify the result version, checks, and `Skills read` line. Record the report once and clear the worker's active assignment when the handoff and write ownership are resolved. A verified blocker leaves the task unchecked. Uncertain delivery or missing evidence leaves the handoff pending.
3. **Continue.** Use the recorded outcome or checkpoint to prepare the next assignment with a new ID. Include its own inputs, action, and checks. Request specific missing evidence before dependent work.

If delivery fails or is uncertain, inspect it before retrying the same message ID and content. A worker checks its report delivery before yielding. When reporting is unavailable, surface the blocker in the current session and keep the handoff pending.

When a verified caller holds both duties in the role map, transition locally. If endpoints remain ambiguous, keep the handoff pending and follow [caller verification](local-agents.md#distinguish-caller-from-recipient).

## Role execution

Record local deliverables in the job plan with the same acceptance criteria as delegated work. Use the [local review handoff](../SKILL.md#run-the-agreed-job) when the orchestrator owns review.

| Role | Responsibility and outcome |
| --- | --- |
| Orchestrator | Own dispatch, dependencies, blockers, the checklist, and delivery. Give reviewers the goal, criteria, plan and design, exact candidate, and evidence. |
| Planner | Read the request, repository instructions, and relevant context. Produce the scoped task plan, dependencies, sequence, and criteria. Return unresolved choices to orchestrator, or resolve them locally when combined. Dispatch only with orchestrator duties. |
| Designer | Personally read relevant repository documents, instructions, and code. Design data flow, boundaries, interfaces, and failure handling using appropriate engineering practices and repository conventions. Author and correct repository design documents with concrete implementation decisions. Never delegate design or its edits. Resolve blocking design questions before coding, including when combined with orchestrator. |
| Coder | Follow the [implementation ownership rule](../SKILL.md#herdr-orchestrator). Verify the base, implement assigned code and tests in the assigned workspace, follow the design, report design gaps, run checks, commit as authorized, and report the candidate and evidence. |
| Reviewer | Review the exact base/head against criteria. When combined with the orchestrator, record the decision and evidence in the job plan. A separate reviewer returns the decision and evidence to the orchestrator or reports missing context with `BLOCKED`. Design fixes go to the designer, code and test fixes to the coder, and plan fixes to the planner. |
| Integrator | Integrate only approved heads; record source/resulting heads. Report newly unblocked work to the orchestrator. Verify the final commit and return results. Preserve state; escalate unclear conflicts or failures. Publishing/merging require authorization. |

When alone, use the existing workspace; use separate writable worktrees only for concurrent agents. On corrections, keep the original review base and start from the prior candidate head; review the full diff again. Only the integration owner writes the integration branch; serialize integrations and review behavioral conflict resolutions.

## Tracking and recovery

On resume, match messages to the recorded job, sender, route, round, and artifact version. Reconcile the worker records, checklist, checkpoints, and artifacts with Git history where relevant. Use handled message IDs to skip duplicate work. Resolve uncertain delivery and prior write ownership before replacing a worker or replaying an assignment. Keep shared artifacts in the job's in-tree task directory and reference them by absolute path.

## Progress and repetition

Continue while evidence shows progress, with no default round limit; honor user budgets. Preserve finding IDs and compare approaches, causes, checks, and resolved/remaining failures, not wording or SHAs.

A round progresses only if a checklist item becomes checkable with evidence, the failing-check set strictly shrinks without new failures, or new diagnostics identify a cause or viable approach. Duplicate delivery is not a round.

Two consecutive no-progress rounds signal a loop: inspect history and root cause, then try a different justified approach. If none remains, send BLOCKED with findings, rounds/heads, attempts, stall evidence, and the decision needed. Never mark unresolved work complete.

## Example flow

After accepting the coder's `IMPLEMENTATION_COMPLETE`, use the full assignment template for the reviewer. The task-specific fields can be this short:

```text
Context: Review aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa..bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb. The delimiter rules are in /work/parser/docs/parser.md#delimiters.
Action: Inspect the full diff and run uv run pytest tests/test_parser.py. Review only.
Done when: Report approval or findings for the exact head. Check that escaped delimiters stay literal and invalid delimiters are rejected.
```

An orchestrator who owns review inspects the candidate locally and records its decision. It then routes corrections or advances the approved candidate to integration.
