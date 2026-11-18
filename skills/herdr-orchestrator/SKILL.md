---
name: herdr-orchestrator
description: Set up or resume multi-agent jobs in Herdr by confirming agent responsibilities, workflow, and handoff conditions with the user; coordinate execution, review, and completion.
---

# Herdr orchestrator

Keep one orchestrator responsible for user interaction and for coordinating the other agents. Roles are responsibilities, not required separate sessions. Confirm owners and workflow before dispatching work.

A **job** is the overall user goal, spanning all worker tasks, reviews, corrections, and integration. A **task** is one assignment within that job. Keep one job ID, checklist, and watchdog across its tasks; finishing a task does not finish the job.

Before discovering agents or issuing control commands, select the runtime via [backend selection](references/backend-selection.md). `herdr-core` (`hc`) and legacy `herdr` (TUI) are incompatible runtimes, not command aliases. Load only the selected official skill and use it for addressing, readiness, messaging, and recovery. If its skill, CLI, session context, or messaging is unavailable, report the setup blocker before starting; never fall back to the other runtime.

**Never send messages across Herdr project windows.** Bind the job to the orchestrator's project window and its exact project prefix. Before every send or retry, verify that the recipient is in that window and has the matching prefix. Check the same binding before configuring or recovering any automated sender. If you cannot verify both, keep delivery pending and report the blocker in the current session.

## Agree on the team and workflow

On a job's first run, inspect available agents and existing user instructions. Propose responsibilities from names and stated context; names are hints, not authorization. Present one concise proposal for the user to confirm or correct before starting agents or dispatching work:

- **Orchestrator:** user interaction, dispatch, result routing, dependencies, blockers, and final delivery. Owns dispatch.
- **Planner:** read the request, repository instructions, and relevant project context; produce concrete tasks, dependencies, sequence, scope boundaries, and acceptance criteria in the job plan. Dispatch only if also assigned orchestrator. If absent, the orchestrator performs this work itself.
- **Designer:** personally read repository instructions, relevant documents, and existing code; produce a technical design grounded in current architecture and repository rules. Apply appropriate software engineering practices for clear data flow, module boundaries, interfaces, failure handling, and maintainability. Record implementation decisions and resolve blocking questions in repository design documents. Never delegate design or its document edits. If absent, confirm an existing agent as design owner before implementation.
- **Reviewer:** evaluate outputs against agreed criteria and approve or request corrections. If absent, the orchestrator reviews; review is never skipped.
- **Coder:** implement code and tests from the design. Own code corrections; design-document changes belong to the designer.
- **Workers:** agents executing explicitly assigned scopes. Ask the user to confirm each worker's responsibility; names may suggest scopes. Never silently assign specialties, divide work, or create workers.

Worker means a dispatched agent, not a specialty: planners, designers, coders, reviewers, and integrators are all workers. Roles may share an agent, but planning and dispatch stay distinct. Route corrections by artifact ownership: design documents to the designer, code and tests to the coder, plan changes to the planner.

Combined roles carry all their duties. An orchestrator/planner must perform the research and planning; an orchestrator/designer must read the repository context and personally produce and correct the design before dispatching dependent coding. Dispatch instructions alone do not satisfy either role. Track these local deliverables in the checklist and complete them to the same criteria as separately assigned work, without self-messaging. Do not ask coders to supply missing detailed design on the combined designer's behalf.

Include each agent's name/address, roles, scope, and expected output. Confirm the workflow too: stages, dependencies, handoffs, transition evidence and conditions, correction routes, escalation conditions, and final acceptance checks. State that this confirmation establishes responsibilities and handoff rules. Treat explicit choices as confirmed; ask only about unresolved ones. Discovery and proposal prep may continue while awaiting confirmation; dependent execution waits.

For coding jobs, propose implementation → review → integration as the **default**, not a requirement. It gives each exact candidate a quality gate and one owner for combining concurrent changes and checking the result. Planning precedes implementation; review findings reach the artifact owner through the agreed workflow; blockers and results go to the orchestrator. Integration defaults to the orchestrator unless the user confirms another owner; it is not a required extra agent. Adapt stages and evidence to other tasks or the user's preference.

Record the confirmed agreement and checklist in the job's in-tree plan file, referenced by absolute path in every assignment. Keep tracking inside a repository checkout; create no external tracking directory. On resume, reuse the file and reconcile messages, checkpoints, and artifacts before replaying work. If a participant cannot access the path, supply the content inline. Confirm material changes to responsibilities or handoff rules instead of repeating the whole setup.

## Completion checklist

Before dispatch, start the checklist in the job plan from the confirmed scope and every task and acceptance step you can identify, as `- [ ] ...`. It is provisional until the planner returns; reconcile it with the planner's tasks and dependencies before dispatching implementation. Include review, integration, and final verification where required. Add new work and corrections as unchecked items. Mark `- [x]` only when evidence satisfies the item's criteria; dispatched, running, or blocked work stays unchecked. Reopen items invalidated by later findings. Record user-authorized scope removals separately.

After every result or blocker, reconcile the checklist and choose the next eligible unchecked item. If work is running, wait for its result; if all remaining work is blocked, report the blockers and keep the job incomplete. On resume, reconcile the checklist with artifacts before dispatch. Declare done only when every required item is checked and no requested work is missing. If the file was lost, rebuild it from the conversation's confirmed agreement and the evidence.

## Run the agreed job

In `hc`, one [watchdog](references/watchdog.md#orchestrator-setup) per overall job is mandatory, never opt-in. The single orchestrator MUST launch and verify it before dispatching any task, including planning. Workers never launch watchdogs. Reuse it on resume, recover failures before further dispatch, and signal verified completion. Setup failure blocks dispatch. This requirement excludes legacy `herdr`.

Every agent reads this skill, its references, and the selected runtime skill before acting. Provide accessible paths at setup; never copy or paraphrase skill rules into messages. If a required skill cannot be read, report BLOCKED with the missing source.

Every dispatch states the assigned action, orchestrator return identity/address, selected return CLI (`hc` or `herdr`), and documented send invocation inline. These concrete delivery instructions are required task data, not copied skill rules. Workers must execute that send operation with their actual completion or blocker report and inspect the delivery result before ending the assignment. Workers send all outcomes, findings, and blockers to the orchestrator before ending an assignment. Worker messages contain evidence and conclusions only: no next action, onward route, or dispatch instruction. The orchestrator decides and dispatches the next step. A local answer or saved artifact never replaces the handoff. If sending fails, use runtime recovery or report BLOCKED; the handoff remains pending. When one agent holds both roles, transition locally, then notify the next distinct recipient.

A worker's own identity is the Agent ID/address the orchestrator assigned; never adopt a sender's identity. Verify the live caller when the runtime supports it; otherwise trust the assigned identity. Suppress a self-message only when your assigned or verified endpoint matches the orchestrator address and the role map gives you both duties. Ambiguous identity leaves the handoff pending. See [caller verification](references/backend-selection.md#distinguish-caller-from-recipient).

Every message identifies sender and recipient separately: Agent ID, runtime address, active role. State the recipient's task-specific responsibility, e.g. “You are the coder for parser-fix; implement the assigned code and tests.” Only orchestrator messages assign actions; worker messages report outcomes or blockers. Recipients verify the assignment against their own identity and never inherit the sender's role. If an agent holds multiple roles, name the role in use. Concrete role assignments are required context, not copied rules.

Messages carry only task-specific information the recipient needs. Omit recipient-selection rationale, internal deliberation, unrelated workflow details, and repeated context. Supply goals, constraints, inputs, evidence, and completion instructions directly or by precise reference to accessible files. Apply the [message content rule](references/job-schema.md#required-information-only) before every send.

Prefer self-contained inline messages, even long ones, when they help the recipient act; length alone does not require a file. Use files only for substantial artifacts, unwieldy detail, or durable shared/recovery context, and reuse existing documents by section.

Use the [shared message schema](references/job-schema.md#shared-message-header) with a sender-chosen Type describing intent. Types are open labels, not fixed statuses. A coder may send IMPLEMENTATION_COMPLETE, then the orchestrator sends REVIEW_REQUEST. Only orchestrator messages assign actions; worker messages report outcomes or blockers.

Format for readability: clear subject, plain labels, paragraphs, short headings. Bullets only for real lists, in execution order; never bullet every field or join list items with semicolons. Apply this to every message.

1. Read the [workflow and message guide](references/job-schema.md), including role instructions. The orchestrator supplies each assignment's scope, criteria, context, workspace, and assigned/return IDs and addresses. Derive identities from context or assign stable IDs and record address mappings. Use the existing workspace alone; separate writable worktrees only for concurrent agents.
2. Inspect runtime readiness. In `hc`, verify the job's watchdog is running before sending the assignment; otherwise restore it or report a setup blocker. Workers begin silently. Planning and technical design precede coding. Reviewers receive the goal, criteria, plan/design, artifacts, evidence, and orchestrator return address.
3. Each worker sends one completion report per assigned task/phase directly to the orchestrator, including planner, designer, coder, reviewer, and integrator outcomes. Report accomplishment, artifacts, checks, findings, and limitations with no subsequent action. The orchestrator processes every report and dispatches the next phase. Missing context, unknown routes, or inability to proceed produce BLOCKED; defer judgment until resolved.
4. Follow only assigned routes. All exchanges go through the orchestrator. Worker-to-worker messages, worker-dispatched subagents, and self-messages are forbidden. Compare identities and addresses before sending; transition shared roles locally. Only the orchestrator assigns work; workers request extra work through it.
5. The orchestrator handles each result, reconciles the checklist, and dispatches review, corrections, or integration. Reviewers report decisions and findings only to the orchestrator. Only the orchestrator sends actionable corrections to artifact owners. Never send receipt, readiness, progress, acknowledgement, or acceptance-only messages.
6. When the result chain returns, the orchestrator checks pending user-requested work and dispatches eligible tasks or reports blockers. Reconcile the checklist directly; do not put skill-duty reminders in result messages. The integration/completion owner verifies the final artifact and reports to the orchestrator for delivery. Publishing and merging require user authorization.

See [the example flow](references/job-schema.md#example-flow). Keep messages readable and inline by default; files only when necessary. Resolve prior write ownership and confirm changed responsibilities before replacing a worker.

Continue execution and review while the acceptance criteria advance; impose no default round limit. Use [progress and repetition rules](references/job-schema.md#progress-and-repetition) to detect stalls or cycles, change approach, and escalate when a decision is needed.

The mandatory `hc` watchdog triggers orchestrator reconciliation and never replaces worker reports or verification. Follow [watchdog completion and recovery](references/watchdog.md#launch-and-complete) when finishing, resuming, or cancelling a job.
