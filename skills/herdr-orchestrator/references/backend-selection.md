# Select and bind the Herdr runtime

Resolve before discovery, launch, messaging, or recovery. `herdr-core`/`hc` and legacy `herdr`/TUI are incompatible runtimes; installation order is not a selection signal.

## Selection

Inspect only relevant markers and the existing job agreement; do not dump the environment or launch servers/agents to probe.

| Context | Candidate without an explicit choice |
| --- | --- |
| Nonempty HC_TERMINAL_ID; no HERDR_ENV=1 | Core, CLI `hc` |
| HERDR_ENV=1; empty/unset HC_TERMINAL_ID | TUI, CLI `herdr` |
| Both markers | Resolve nested/stale context before control commands. |
| Neither | Ask which runtime unless already specified. |

An explicit choice or a resumed job's binding selects the target; it grants no access and proves no reachability. Resolve context conflicts; never silently migrate. For older jobs without a binding, establish one from verified agents and context before replaying work.

## Verify and bind

1. Read the selected official SKILL.md, or its CLI's `--skill` output if uninstalled; verify the runtime identity. If skill, CLI, session context, or messaging is unavailable, report BLOCKED; never substitute the other backend.
2. Follow current official prerequisites and help: `hc --skill` or `herdr --skill`. Bare `herdr` launches or attaches the TUI; do not use it for discovery.
3. TUI requires HERDR_ENV=1 and forbids controlling a focused session from outside Herdr. Core uses HC_TERMINAL_ID and requires a runtime choice outside core. An explicit choice satisfies selection only; never invent markers or addresses.
4. Use documented inspection to verify machine/session, caller context, the orchestrator's Herdr project window and exact project prefix, and live agents in that window. Resolve conflicting markers from evidence and intended target, not arbitrary precedence. Limit discovery and recipient selection to that project window, even if the runtime lists agents from other windows.

Record runtime, official skill source, machine/session, project window and prefix, and assigned addresses in the agreement and every assignment. Use the documented address verified for that recipient in the bound window. A matching role or unqualified name is insufficient to establish window membership. If an address resolves to another window or its membership is unclear, surface the blocker locally. Addresses are opaque and backend-scoped: never translate pane/terminal IDs, reuse names across servers, or mix runtimes.

Bind the return transport as well as the address. Each dispatch includes the selected CLI and its documented send invocation with the actual orchestrator destination. For core, this is `hc send <orchestrator-address> '<report>'`; resolve legacy syntax from its own current skill/help. Workers execute that operation to report, then inspect its result. A local final answer is not runtime delivery.

Workers load the pinned skill and verify context before acting; report mismatches without executing. On resume or reconnect, revalidate identities, window, and prefix before resending. A failed send does not prove non-delivery; use the selected recovery rules within the bound window. Runtime changes require an explicit migration decision and fresh discovery.

## Review cases

Check: core-only or TUI-only markers select their runtime despite both CLIs being installed; both or neither remain unresolved absent a choice; explicit TUI outside the TUI stops at prerequisites; resumed jobs never auto-migrate; missing dependencies, worker mismatch, and send failure never trigger cross-runtime fallback.

## Distinguish caller from recipient

A worker's own identity is the Agent ID/address the orchestrator assigned, reused across messages. Incoming From and orchestrator fields name other endpoints; never adopt the sender's identity. When the runtime exposes documented caller/terminal inspection, confirm the assigned identity against the live binding; otherwise trust the assigned identity.

Suppress a self-message only when the role map assigns both duties to the same agent and your assigned or verified address matches the orchestrator's. Labels alone prove nothing. Ambiguous or conflicting identity leaves the handoff pending: report BLOCKED through a verifiable orchestrator route. If no route is verifiable, surface the blocker in the current session; do not declare completion. Never skip the handoff because you assume you are the orchestrator.
