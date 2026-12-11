# Planning and design

The orchestrator owns both phases by default. If the plan assigns you a separate planning or design task, complete the assigned phase yourself.

1. Read the original user requirements, approved decisions, and relevant repository context. [Preserve the requirements](handoffs.md#prepare-the-assignment) and map each to an outcome and acceptance check. Surface conflicts and decisions that need clarification.
2. Plan around [substantial work items](job-schema.md#work-item-sizing). Record ownership, dependencies, and sequence. Keep implementation, wiring, and focused tests together.
3. Inspect the relevant code and record the target baseline. For a port, also record the source revision and the user instructions and behaviors to preserve. Design the affected entry points, interfaces, state changes, and failure behavior. Resolve consequential choices within the approved scope.
4. Give the worker concrete implementation steps and checks with expected outcomes. Resolve the design decisions the worker needs before dispatch. Carry the relevant plan and design sections and exact revisions into the [assignment brief](handoffs.md#prepare-the-assignment).

## Clarify implementation details

When a worker raises a question, inspect the code path and the approved requirements. Update the blueprint with the decision, the affected entry points and expected behavior, and any changes to the checks. Give the worker enough detail to resume implementation. If you are the separate design owner, return the updated section to the orchestrator for [redispatch](handoffs.md#resolve-a-design-question).
