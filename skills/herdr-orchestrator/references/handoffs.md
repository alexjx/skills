# Handoffs

## Prepare the assignment

1. Preserve the original user instructions and clarifications in the plan or an accessible linked source. In the plan, map every current requirement to its owning item and acceptance check. Record which instructions a later decision supersedes.
2. Give the recipient a short brief using the manifest fields below. Put the full design, examples, and evidence in accessible artifacts and point to exact sections or revisions. Check that a fresh worker could recover the complete assignment from the message and its references. Resolve missing inputs and conflicting requirements before dispatch.

| Field | Include |
| --- | --- |
| `context` | The relevant requirements and design sections, exact starting revision, and source revision for a port. Include decisions needed for this assignment and identify changes since any prior attempt. |
| `inputs` | Absolute paths to the required source material and approved design. Name the relevant sections in `context`. |
| `action` | One outcome with the implementation boundaries, required wiring, and verification work. The slot supplies the write scope. |
| `done_when` | Observable expected results for the applicable requirements, the checks to run, and the exact artifact or revision to return. |
| `depends_on` and `skills` | Direct prerequisites and task-specific readings. The CLI supplies verified prerequisite artifacts and evidence and the recipient's role instructions. |

## Pass results and rework

- Read the saved outcome with `job message <assignment-id>.report`. Use its revision or artifact to inspect the result. Open linked details when they affect verification, a design decision, or recovery. Keep the resolution evidence to the decision, verification result, and pointers to any detail a dependent item needs.
- For rework, keep the requirements and approved design references. Send the prior candidate revision, actionable findings, and what to recheck. Continue with the original worker from that checkpoint.
- On recovery, use the plan, exact artifacts, and ledger message IDs. Inspect a terminal when those sources leave delivery or progress unclear.
