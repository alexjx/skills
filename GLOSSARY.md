# Team

Team connects interactive planning with work carried out by multiple agents.

## Language

**Specification**
The agreed behavior, scope, design decisions and acceptance expectations for a feature. The project's configured **Tracker** holds the specification.

**Ticket**
A verifiable part of a **Specification** with acceptance criteria and any dependencies on other **Tickets**. It is the starting point for sizing implementation work.

**Tracker**
The project’s chosen home for **Specifications** and **Tickets**, including the context behind the planned work.

**Queue**
Team’s record of the work scheduled for execution, its dependencies and its progress through review and integration.

**Assignment**
A responsibility given to one team member for a particular stage of work. An implementation assignment can cover several related **Tickets**.

**Blueprint**
The implementation guidance for an **Assignment** against a particular codebase revision. It applies the shared design to the current code and specifies the wiring, consequential logic and checks the worker needs.

**Batch**
A set of implementation **Assignments** whose **Blueprints** are prepared together. Each assignment may start as soon as its prerequisites are satisfied and its blueprint remains valid.

**Technical lead**
The team member accountable for design, coordination, implementation review, integration and final acceptance.

**Independent design review**
An assessment of shared architecture and consequential contracts by a fresh reviewer who did not participate in their design. The **Technical lead** resolves findings and owns the approval decision.
