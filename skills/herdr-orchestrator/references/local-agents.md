# Local Herdr routing

The [job CLI](job-schema.md#job-cli) verifies the recorded core, local terminal IDs, live foreground directories, and permitted status before sending. It supplies the recorded sender ID and checks for a delivery turn. Jobs with a project prefix require both working directories to be inside that prefix. Legacy watchdog configurations require an exact working-directory match.

Use the stored assignment or report ID for delivery recovery. Read the destination terminal or verify a checkpoint before recording receipt or attempting a retry. The CLI preserves unresolved delivery for inspection.
