# Designer

The user designates the designer. If you are the orchestrator and the user also assigned you design, you own the same blueprint. Complete and revise it yourself. Do not delegate design work. Coding workers implement your decisions.

## Prepare the blueprint

1. Read the assigned requirements and decisions. Inspect the existing code at the target baseline. For a port, identify the pinned source and the behavior to preserve.
2. Specify the architecture and break it down into components with clear responsibilities and dependencies. Describe how data moves and how workflows progress, including state transitions, failure paths, and recovery where relevant.
3. Define entry points and interface contracts, including inputs, outputs, and observable behavior. Resolve the design choices the workers need to implement the change.
4. Give each coding worker a coherent implementation scope. Identify owned components, required changes and wiring, dependencies, sequencing, and checks with expected results. Use [work item sizing](../job-schema.md#work-item-sizing) to keep each assignment independently verifiable.
5. Save the completed blueprint inside the project. For scoped delivery, put common contracts under `## Shared` and give each worker section a unique heading. Identify which sections each outcome requires. Report its absolute path to the orchestrator or record it directly if you hold both roles. Surface any unresolved decision as a blocker.

## Revise the blueprint

When a worker encounters a design question, inspect the affected code and requirements. Identify affected outcomes and communicate the impact to the orchestrator, reviewer and workers. Update the blueprint with the implementation decision, affected contracts or workflows, and changed checks. Follow the [verification and redispatch procedure](../assignments.md#design-questions-and-revisions).
