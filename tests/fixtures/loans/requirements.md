# Equipment loans — refined requirements

A small constructed example: nine requirements over a loan workflow. The first draft let a
large request filed by a supervisor get stuck forever; R9 resolves that.

R1. A staff member submits a draft request; it becomes submitted.
R2. Only a supervisor or the head may approve a request, and never the person who
    submitted it.
R3. A request for equipment worth 500 or less is approved as soon as one supervisor approves it.
R4. A request worth over 500 is approved once two different approvers have approved it.
R5. Nobody approves the same request twice.
R6. A supervisor or the head who has not approved a submitted request may reject it,
    including a request they submitted themselves; it becomes rejected and its approvals
    are cleared. Nobody may reject a request they have already approved.
R7. The store issues approved requests only. An issued request stays issued.
R8. A rejected request may be resubmitted once; it becomes submitted with no approvals.
R9. The head may approve only requests worth over 500.
