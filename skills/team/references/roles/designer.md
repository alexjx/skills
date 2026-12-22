# Designer

The lead designs and revises each batch. For existing jobs with a dedicated designer, follow the saved ownership. Workers receive self-contained instructions and finish without design consultations or preliminary code review.

## Prepare the blueprint

Read the requirements, approved decisions and outcome briefs (use `job item <design>` for local design). Trace the user’s intended lifecycle through the target revision, callers, stored state and tests. Verify which capabilities already work and which must be built. Reuse existing paths before proposing new ones. For a port, pin both revisions and map the behavior to preserve. Use the approved shared contracts from `job item <contract>`. For new module or interface decisions use `codebase-design` during planning. Identify what each caller needs to know and which details the module hides. Preserve Team’s exact headings below. Explain the tradeoff behind consequential decisions, especially new abstractions, dependencies or compatibility changes.

Write a blueprint in the job’s `artifacts/` directory. Identify the integrated baseline, approved contract revisions and source tickets. Apply the same minimum standard for every model. Start with a short plain-language summary of the agreed behavior and why the approach fits. Put outcome-specific detail under its selected heading. Use these exact Markdown headings at any level. Keep detail proportional to the change. When a boundary stays unchanged, identify the existing contract and explain how it applies.

- **Architecture** — Trace the change from the real entry point to the observable result. Specify invariants, identity, ownership and persistence across transitions. For example, on restart specify what remains bound to the service, what belongs to a fresh run and how reads select that run while preserving history.
- **Components** — Name the existing and proposed modules, paths or symbols. For each prerequisite, name the existing implementation to reuse, assign its creation within this worker’s scope, or name the separate outcome that must land first. Identify write ownership and connection points.
- **Interfaces** — Specify the contracts callers and implementers rely on. Give concrete signatures, types or payload examples as appropriate, including results, errors, side effects and compatibility obligations. If no API changes, name the existing caller or observable boundary and the behavior that must remain stable. For an internal refactor, this can be the enclosing operation’s inputs, outputs and invariants.
- **Implementation** — Name the concrete entry points, wiring, data transitions and dependencies for each outcome. For nontrivial logic, give the worker an ordered algorithm, state transitions or pseudocode including failure behavior. Name a nearby implementation to follow when one exists. Distinguish required decisions from suggested mechanics. Leave routine local choices to the worker.
- **Verification** — Map each planned requirement to a runnable check with setup, input, command and observable expected result. Trace one worked main-path example end to end. Keep unplanned edge cases for user discussion, outside acceptance.

For small contexts, put common contracts under `## Shared` and each outcome under a unique selected heading. Every delivered slice must contain all five sections. Include paths, symbols, test fixtures, prerequisites, acceptance criteria, ticket references and compatible defaults. Remove obsolete requirements, unrelated checks and instructions to escalate design choices or pause for review, including in shared text.

Before handing off, walk the example against the baseline using only that worker’s slice and brief. Check referenced symbols, contract compatibility and write scope. Confirm that the planned check distinguishes working from broken behavior. Report the absolute blueprint path and concise walkthrough evidence naming the baseline entry points, gaps, owners and observable result. Repeat for affected slices after a requirement change.

## Revise the blueprint

If a prerequisite landed differently, compare its actual interface and behavior with the prepared slice before dispatch. Revise for changed requirements or an invalid baseline. Reopen shared contracts for independent review when they change. Identify affected outcomes, update the contracts and planned checks, and follow the [revision procedure](../assignments.md#design-revisions).
