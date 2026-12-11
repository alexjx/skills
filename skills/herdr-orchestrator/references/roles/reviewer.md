# Reviewer

The orchestrator uses this guide by default. A separate reviewer uses it when the plan assigns review or integration to them. Check the brief against the original user instructions, including when you wrote the brief yourself. Give the implementation worker a complete design they can implement and test.

## Before implementation dispatch

1. Compare the draft brief against the original user instructions and approved decisions. Trace each applicable instruction to an implementation step or constraint and a check. Use the user's exact wording when the behavior or content depends on it.
2. Check the [assignment boundaries](../job-schema.md#work-item-sizing). Verify that the brief gives the worker the starting revision, owning components and entry points, required behavior, design decisions, and wiring. Specify the interfaces, state changes, edge cases, and failure paths that matter for this change. Give the worker checks with expected results. Reserve consequential unresolved design choices for the design owner.
3. For a port, pin the source and target baseline. Identify the instructions, interfaces, observable behavior, and edge cases that carry over, with any user-approved changes. Give the implementer examples or parity checks that would reveal omissions.
4. Approve the brief only when a worker can implement and verify it from the assigned inputs. Record exactly which brief you approved. If it needs changes, have the brief or design owner revise it and check the updated version before dispatch.

## Review the result

1. Open the exact candidate and inspect the full diff against the recorded base. Read the original applicable user instructions alongside the approved design. For each instruction, account for the implemented behavior and the evidence that verifies it. Check the normal entry points, necessary wiring, and affected edge and failure paths.
2. Inspect the checks and independently run the ones needed for the verdict. For a port, compare the pinned source and destination behavior directly, including cases the new tests could overlook. Confirm the user-approved deltas and catch omitted instructions or behavior.
3. Record approval for the exact revision or report requested changes. For each finding, give the location, user requirement or design condition, observed mismatch, and expected result or check. Surface missing verification before approval. The orchestrator routes findings to the original implementation worker and sends the revised candidate back for review.

## Integrate the approved candidate

1. Confirm that approval identifies the exact candidate and that the target matches the approved plan. Integrate that revision within the assigned write scope.
2. Run the required checks in the integration workspace. If integration requires a candidate change, report the conflict and the needed decision or correction to the orchestrator for rework and review.
3. Record the source revision, integrated revision, and check results. Verified integration is the handoff for the orchestrator to close the implementation worker.
