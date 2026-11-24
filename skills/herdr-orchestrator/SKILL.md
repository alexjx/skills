---
name: herdr-orchestrator
description: Set up or resume local multi-agent jobs with herdr-core (hc) by confirming responsibilities, workflow, and handoffs and coordinating execution, review, and completion.
---

# Herdr orchestrator

Keep one orchestrator responsible for user interaction and for coordinating the other agents. **Assign implementation slices to workers other than the orchestrator.** Keep implementation, debugging, and code or test fixes with the assigned worker so the orchestrator can retain the context of the whole job. Confirm owners and workflow before dispatching work.

A **job** is the overall user goal, spanning all worker tasks, reviews, corrections, and integration. A **task** is one assignment within that job. Keep one job ID, checklist, and watchdog across its tasks; finishing a task does not finish the job.

Use herdr-core (`hc`) for discovery, launch, messaging, and recovery. Read `hc --skill` and follow [local agent routing](references/local-agents.md) before acting. If `hc` or its live caller context is unavailable, report the setup blocker.

**Every agent, including the orchestrator, communicates intentions through `hc` messages.** Assignments, questions, decisions, results, and blockers arrive as messages. Agents never poll each other for them. The background watchdog alone polls status. It alerts the orchestrator to worker errors and sends reminders for team inactivity or prolonged orchestrator activity.

**Send only to local agents on the same `hc` core.** Before each send or retry, verify the caller's and recipient's live `foreground.cwd` with `hc get --json`. Their current directories must match, or both must be inside the same explicitly configured directory prefix. Apply this check to watchdog reminders too. If locality is unknown, keep delivery pending and report the blocker in the current session.

## Agree on the team and workflow

On a job's first run, inspect available agents and existing user instructions. Propose responsibilities from names and stated context; names are hints, not authorization. Present one concise proposal for the user to confirm or correct before starting agents or dispatching work:

- **Orchestrator:** user interaction, dispatch, result routing, dependencies, blockers, and final delivery. Owns dispatch.
- **Planner:** read the request, repository instructions, and relevant project context; produce concrete tasks, dependencies, sequence, scope boundaries, and acceptance criteria in the job plan. Dispatch only if also assigned orchestrator. If absent, the orchestrator performs this work itself.
- **Designer:** personally read repository instructions, relevant documents, and existing code; produce a technical design grounded in current architecture and repository rules. Apply appropriate software engineering practices for clear data flow, module boundaries, interfaces, failure handling, and maintainability. Record implementation decisions and resolve blocking questions in repository design documents. Never delegate design or its document edits. If absent, confirm an existing agent as design owner before implementation.
- **Reviewer:** evaluate outputs against agreed criteria and approve or request corrections. If absent, the orchestrator reviews; review is never skipped.
- **Coder:** implement code and tests from the design. Own code corrections; design-document changes belong to the designer.
- **Workers:** agents executing explicitly assigned scopes. Ask the user to confirm each worker's responsibility; names may suggest scopes. Never silently assign specialties, divide work, or create workers.

Worker means a dispatched agent, not a specialty: planners, designers, coders, reviewers, and integrators are all workers. Roles may share an agent, but planning and dispatch stay distinct. Route corrections by artifact ownership: design documents to the designer, code and tests to the coder, plan changes to the planner.

Combined roles carry all their duties. An orchestrator/planner must perform the research and planning. An orchestrator/designer must read the repository context and personally produce and correct the design before dispatching dependent coding. An orchestrator/reviewer owns the review and follows the local review handoff below. Track these local deliverables in the checklist and complete them to the same criteria as separately assigned work, without self-messaging. Do not ask coders to supply missing detailed design on the combined designer's behalf.

Include each agent's name/address, roles, scope, and expected output. Confirm the workflow too: stages, dependencies, handoffs, transition evidence and conditions, correction routes, escalation conditions, and final acceptance checks. State that this confirmation establishes responsibilities and handoff rules. Treat explicit choices as confirmed; ask only about unresolved ones. Discovery and proposal prep may continue while awaiting confirmation; dependent execution waits.

For coding jobs, propose implementation → review → integration as the **default**, not a requirement. It gives each exact candidate a quality gate and one owner for combining concurrent changes and checking the result. Planning precedes implementation; review findings reach the artifact owner through the agreed workflow; blockers and results go to the orchestrator. Integration defaults to the orchestrator unless the user confirms another owner; it is not a required extra agent. Adapt stages and evidence to other tasks or the user's preference.

Record the confirmed agreement and checklist in the job's in-tree plan file, referenced by absolute path in every assignment. Keep tracking inside a repository checkout; create no external tracking directory. On resume, reuse the file and reconcile messages, checkpoints, and artifacts before replaying work. If a participant cannot access the path, supply the content inline. Confirm material changes to responsibilities or handoff rules instead of repeating the whole setup.

## Completion checklist

Before dispatch, start the checklist in the job plan from the confirmed scope and every task and acceptance step you can identify, as `- [ ] ...`. It is provisional until the planner returns; reconcile it with the planner's tasks and dependencies before dispatching implementation. Include review, integration, and final verification where required. Add new work and corrections as unchecked items. Mark `- [x]` only when evidence satisfies the item's criteria; dispatched, running, or blocked work stays unchecked. Reopen items invalidated by later findings. Record user-authorized scope removals separately.

After every result or blocker, reconcile the checklist and choose the next eligible unchecked item. If the next step depends on a running assignment or a busy worker, [wait for messages](#wait-for-messages). If no eligible work can proceed without human intervention, report the blocker, leave its items unchecked, and stop the watchdog. On resume, reconcile the checklist with artifacts before dispatch. Declare done only when every required item is checked and no requested work is missing. If the file was lost, rebuild it from the conversation's confirmed agreement and the evidence.

## Run the agreed job

The orchestrator MUST launch and verify one [watchdog](references/watchdog.md#orchestrator-setup) for the overall job before dispatching any task, including planning. Keep it running through handoffs and ordinary waits. The orchestrator MUST [stop it](references/watchdog.md#stop-on-completion-or-a-human-blocker) when the job is verified complete or cannot proceed without human intervention. On resume, reuse an active watchdog or restart a stopped one as documented. Setup failure blocks dispatch.

Every agent reads this skill and its references and runs `hc --skill` before acting. **Compose every assignment for a worker with fresh context.** Copy the `Read first` and `Send report` instructions from the [assignment template](references/job-schema.md#assignment) into the actual message passed to `hc send`. Fill in accessible absolute skill paths and the actual orchestrator terminal ID. Before sending, check that the outgoing text tells the worker both what to read before work and which command to execute with its outcome before yielding.

Every dispatch states the assigned action, orchestrator return identity/address, and `hc send` invocation inline. **The worker's final task action is to send its actual completion or blocker report to the orchestrator.** Verify locality, execute `hc send`, and inspect the delivery result before replying locally or yielding. If sending fails, use `hc` recovery or report `BLOCKED` and keep the handoff pending. When one agent holds both roles, transition locally, then notify the next distinct recipient.

A worker verifies its assigned Agent ID/address against its live `hc` caller address. Transition locally when the verified address matches the orchestrator address and the role map gives the caller both duties. Ambiguous identity leaves the handoff pending. See [caller verification](references/local-agents.md#distinguish-caller-from-recipient).

Every message gives the sender's and recipient's Agent ID, `hc` terminal ID, and active role. State the recipient's task-specific responsibility. Only orchestrator messages assign actions. Worker messages report outcomes or blockers. Recipients verify assignments against their own identity. If an agent holds multiple roles, name the role in use.

Keep required reading and report delivery instructions inline in every assignment, including follow-ups. Give other task details directly or by precise reference to accessible files. Apply the [message content rule](references/job-schema.md#required-information-only) before every send.

Prefer self-contained inline messages, even long ones, when they help the recipient act; length alone does not require a file. Use files only for substantial artifacts, unwieldy detail, or durable shared/recovery context, and reuse existing documents by section.

Use the [shared message schema](references/job-schema.md#shared-message-header) with a sender-chosen Type describing intent. Types are open labels, not fixed statuses. Only orchestrator messages assign actions. Worker messages report outcomes or blockers.

Format for readability: clear subject, plain labels, paragraphs, short headings. Bullets only for real lists, in execution order; never bullet every field or join list items with semicolons. Apply this to every message.

1. Read the [workflow and message guide](references/job-schema.md), including role instructions. The orchestrator supplies each assignment's scope, criteria, context, workspace, and assigned/return IDs and addresses. Derive identities from context or assign stable IDs and record address mappings. Use the existing workspace alone; separate writable worktrees only for concurrent agents.
2. Inspect `hc` readiness and verify the job's watchdog is running before sending the assignment. Restore it or report a setup blocker if it is unavailable. Workers start with the required reading. Planning and technical design precede coding. Reviewers receive the goal, criteria, plan/design, artifacts, evidence, and orchestrator return address.
3. Each worker sends one [outcome report](references/job-schema.md#worker-outcome) per assigned task or phase directly to the orchestrator, including planner, designer, coder, reviewer, and integrator outcomes. The orchestrator checks the reported evidence, including the required reading, before advancing a dependent phase. Missing context, unknown routes, or inability to proceed produce `BLOCKED`.
4. Follow only assigned routes. All exchanges go through the orchestrator. Worker-to-worker messages, worker-dispatched subagents, and self-messages are forbidden. Compare identities and addresses before sending; transition shared roles locally. Only the orchestrator assigns work; workers request extra work through it.
5. When an output is ready for review, resolve the reviewer from the confirmed role map. **If the orchestrator owns review, personally review the exact candidate against the agreed criteria.** Inspect the diff or artifact, run any checks needed for the decision, and record the reviewed version, decision, and evidence in the job plan. Send `REVIEW_REQUEST` only to a different agent explicitly assigned as reviewer. If the reviewer lacks evidence, keep review pending and request the missing inputs. Once the reviewer decides, the orchestrator reconciles the checklist and routes corrections to the artifact owner or advances the approved candidate to integration. Never send receipt, readiness, progress, acknowledgement, or acceptance-only messages.
6. When the result chain returns, the orchestrator checks pending user-requested work and dispatches eligible tasks or reports blockers. Reconcile the checklist directly; do not put skill-duty reminders in result messages. The integration/completion owner verifies the final artifact and reports to the orchestrator for delivery. Publishing and merging require user authorization.

See [the example flow](references/job-schema.md#example-flow). Keep messages readable and inline by default; files only when necessary. Resolve prior write ownership and confirm changed responsibilities before replacing a worker.

Continue execution and review while the acceptance criteria advance; impose no default round limit. Use [progress and repetition rules](references/job-schema.md#progress-and-repetition) to detect stalls or cycles, change approach, and escalate when a decision is needed.

## Wait for messages

When all eligible workers for a slice are busy, keep the slice unchecked in the job plan and the watchdog running. Handle other confirmed responsibilities while waiting for a completion or blocker report, then dispatch the slice when an eligible worker is available. If the confirmed team lacks an owner for the slice, confirm a reassignment or report the blocker.

When the next action depends on an assignment, answer, or handoff, yield the turn and resume on the incoming notification. Leave handoffs pending until the required report arrives. Do not invoke `hc wait` in this workflow. Agents must never repeatedly query another agent's terminal, logs, status, or artifacts to discover progress, and never request routine updates by ping.

Use reports for handoff decisions. A runtime lifecycle or delivery-failure notification can trigger targeted technical diagnosis. Perform the [identity and directory check](references/local-agents.md#verify-locality-before-delivery) for each actual dispatch or retry.

- On `WATCHDOG_RECONCILE`, [reconcile every worker](#reconcile-an-idle-job) before continuing the job.
- On `WATCHDOG_ORCHESTRATOR_WORKING`, stop polling workers and rely on incoming `hc` notification messages for results and blockers. Re-read this skill, keep implementation with the assigned workers, and yield the turn when the next action depends on a report.
- On `WATCHDOG_WORKER_ERROR`, inspect the named worker with the supplied `hc read` command. Match the worker to its current assignment and keep the checklist item pending. For a recoverable failure such as a transient API error, preserve completed work and send the worker a continuation from its last verified checkpoint. If that route is unavailable, follow the agreed reassignment or blocker process.

### Reconcile an idle job

Before dispatching more work or making a final job decision, account for every worker named in the reminder or recorded in the job plan. Match each worker's outstanding assignments against received outcome messages, checkpoints, and artifacts. Update the plan with verified outcomes, pending handoffs, or blockers. Account for workers with no outstanding assignments too.

An `idle` or `done` status alone leaves the assignment unverified. When a report is missing, check the available checkpoint and artifacts. If needed, inspect the specific worker's terminal once with `hc read` to diagnose the missing handoff and request the missing evidence. Resolve prior write ownership and uncertain delivery before replaying or reassigning an assignment.

Finish the full worker reconciliation before starting the next phase or dispatching a new slice. Keep unresolved handoffs and their dependent work pending. Then use the checklist to resume eligible work, yield until a needed report arrives, or record the final job decision.
