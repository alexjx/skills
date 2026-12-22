# Review an existing design or plan with the user

The usual request is “implement this design.” Read the supplied specification, tickets, comments and decisions. Follow tracker references using the project's configured access method. Inspect the affected code and tests. Keep an existing design in its original format.

## Decide where to enter

Check whether you can explain the goal and exclusions, acceptance criteria, module responsibilities and interfaces, shared architecture, test boundaries, dependencies and outstanding decisions. Trace one example from the user's action to its observable result. Check the proposed work against the current baseline. Detailed worker blueprints come later.

- **Complete design and tickets.** An implementation request authorizes proceeding with that design. Skip repeated planning and user approval. No planning skills are required. Independent technical review still applies.
- **Minor technical gaps.** Investigate callers, existing patterns and tests. Resolve routine details and disclose assumptions. Escalate choices affecting product behavior, compatibility, major architecture or external commitments with a recommendation and practical consequences.
- **Specification without tickets.** Start at `to-tickets`. Preserve existing usable tickets and dependencies.
- **Idea or unresolved requirements.** Start with the missing decisions below. For a planning-only request, stop after the requested planning artifacts.

## Use the project's planning workflow

Use the installed [Matt Pocock skills](https://github.com/mattpocock/skills) for the planning steps needed. Load each relevant skill in the user-facing lead session. Keep the discussion through ticket creation together. If a required skill is missing, identify it and the affected step. Use `setup-matt-pocock-skills` for missing tracker configuration. Honor the project's local or external tracker, documentation conventions and publication permissions. Do not silently substitute a Team tracker or planning method.

1. Use `grill-with-docs` for open product decisions, including domain terminology and durable decisions. Use `codebase-design` when settling module interfaces, responsibilities and test boundaries. Ask about user choices after researching facts. Confirm shared understanding of newly settled behavior.
2. Use `to-spec` to capture the agreed behavior, design and testing decisions. Confirm the proposed test boundaries. Keep revision-specific implementation details for blueprints.
3. Use `to-tickets` to propose independently verifiable slices and blocking relationships. Confirm the breakdown before publication. Respect the tracker’s workflow for local files or linked issues. Team takes over execution here. Do not launch a second scheduler via `implement-spec`.

## Consolidate for execution

Keep the specification and tickets in their configured tracker. In the job plan link the sources and revisions, preserve user clarifications and list acceptance checks. Map each ticket to an outcome. Combine related tickets when they share ownership, code or tests and fit one coder's context and the lead's review capacity. Carry all external dependencies forward. Keep prerequisites separate when they must integrate first. Include implementation, wiring, tests and corrections together.

Show the user the scope, why the chosen approach fits and one worked example. Do not ask for repeat sign-off on unchanged decisions. For example, an agreed read-after-write guarantee means the next read of A must return 2 after updating 1 to 2. The lead locates the commit and read paths and resolves how stale reads are prevented before handing off the work.

On a user change, register the affected revision immediately. Update the planning context through the configured workflow. Revisit only affected decisions and acceptance checks.
