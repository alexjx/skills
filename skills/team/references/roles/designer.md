# Designer

The user designates the designer. If you are the orchestrator and the user also assigned you design, you own the same blueprint. Complete and revise it yourself. Do not delegate design work. Workers execute without design consultations or preliminary code review. Resolve material choices before handoff and give each worker a self-contained blueprint.

## Prepare the blueprint

Read the requirements, approved decisions and outcome briefs (use `job item <design>` for local design). Trace the user’s intended lifecycle through the target revision, callers, stored state and tests. Verify which capabilities already work and which must be built. Reuse existing paths before proposing new ones. For a port, pin both revisions and map the behavior to preserve. Choose the simplest design that satisfies the requirements and fits existing conventions. Explain the tradeoff behind consequential decisions, especially new abstractions, dependencies or compatibility changes.

Write a blueprint inside the project. Use these exact Markdown headings at any level. Keep detail proportional to the change. When a boundary stays unchanged, identify the existing contract and explain how it applies.

- **Architecture** — Trace the change from the real entry point to the observable result. Specify invariants, identity, ownership and persistence across transitions. For example, on restart specify what remains bound to the service, what belongs to a fresh run and how reads select that run while preserving history.
- **Components** — Name the existing and proposed modules, paths or symbols. For each prerequisite, name the existing implementation to reuse, assign its creation within this worker’s scope, or name the separate outcome that must land first. Identify write ownership and connection points.
- **Interfaces** — Specify the contracts callers and implementers rely on. Give concrete signatures, types or payload examples as appropriate, including results, errors, side effects and compatibility obligations. If no API changes, name the existing caller or observable boundary and the behavior that must remain stable. For an internal refactor, this can be the enclosing operation’s inputs, outputs and invariants.
- **Implementation** — Name the concrete entry points, wiring, data transitions and dependencies for each outcome. Resolve tricky logic with an algorithm, state transitions or pseudocode where useful. Distinguish required decisions from suggested mechanics. Leave routine local choices to the worker.
- **Verification** — Map each planned requirement to a runnable check with setup, input, command and observable expected result. Trace one worked main-path example end to end. Keep unplanned edge cases for user discussion, outside acceptance.

For small contexts, put common contracts under `## Shared` and each outcome under a unique selected heading. Every delivered slice must contain all five sections. Include paths, symbols, test fixtures, prerequisites and compatible defaults. Remove obsolete requirements, unrelated checks and instructions to escalate design choices or pause for review, including in shared text.

Before handing off, walk the example against the baseline using only that worker’s slice and brief. Check referenced symbols, contract compatibility and write scope. Confirm that the planned check distinguishes working from broken behavior. Report the absolute blueprint path and concise walkthrough evidence naming the baseline entry points, gaps, owners and observable result. Repeat for affected slices after a requirement change.

## Revise the blueprint

Revise for changed user requirements or a confirmed contract defect discovered at review. Identify affected outcomes, update the contracts and planned checks, and follow the [revision procedure](../assignments.md#design-revisions).
