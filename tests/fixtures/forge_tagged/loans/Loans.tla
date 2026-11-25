------------------------------- MODULE Loans -------------------------------
\* A constructed loan-workflow spec of requirements.md. Two requests: t1 (cheap, filed by
\* worker w) and t2 (costly, filed by supervisor s1).
EXTENDS Naturals, FiniteSets

CONSTANTS Supervisors, Head

VARIABLES status, approvals, resubmitted, approvalCount, rejectedWhileApproved

\* @ghost approvalCount
\* @ghost rejectedWhileApproved

Ids == {"t1", "t2"}
Submitter == [e \in Ids |-> IF e = "t1" THEN "w" ELSE "s1"]
Large == {"t2"}
Needed(e) == IF e \in Large THEN 2 ELSE 1

vars == <<status, approvals, resubmitted, approvalCount, rejectedWhileApproved>>

TypeOK == /\ status \in [Ids -> {"draft", "submitted", "approved", "rejected", "issued"}]
          /\ approvals \in [Ids -> SUBSET (Supervisors \cup {Head})]
          /\ resubmitted \in [Ids -> BOOLEAN]
          /\ approvalCount \in [Ids -> 0..3]
          /\ rejectedWhileApproved \in [Ids -> BOOLEAN]

Init == /\ status = [e \in Ids |-> "draft"]
        /\ approvals = [e \in Ids |-> {}]
        /\ resubmitted = [e \in Ids |-> FALSE]
        /\ approvalCount = [e \in Ids |-> 0]
        /\ rejectedWhileApproved = [e \in Ids |-> FALSE]

\* @req R1
Submit(e) == /\ status[e] = "draft"
             /\ status' = [status EXCEPT ![e] = "submitted"]
             /\ UNCHANGED <<approvals, resubmitted, approvalCount, rejectedWhileApproved>>

\* @req R2 R3 R4 R5 R9
\* @input role: looking up the approver's role
Approve(e, p) == /\ status[e] = "submitted"
                 /\ \/ p \in Supervisors
                    \/ (p = Head /\ e \in Large)
                 /\ p # Submitter[e]
                 /\ p \notin approvals[e]
                 /\ approvals' = [approvals EXCEPT ![e] = @ \cup {p}]
                 /\ approvalCount' = [approvalCount EXCEPT ![e] = @ + 1]
                 /\ status' = [status EXCEPT ![e] = IF Cardinality(approvals'[e]) >= Needed(e)
                                                     THEN "approved" ELSE "submitted"]
                 /\ UNCHANGED <<resubmitted, rejectedWhileApproved>>

\* @req R6
\* @input role: looking up the approver's role
Reject(e, m) == /\ status[e] = "submitted"
                /\ m \in Supervisors \cup {Head}
                /\ m \notin approvals[e]
                /\ status' = [status EXCEPT ![e] = "rejected"]
                /\ approvals' = [approvals EXCEPT ![e] = {}]
                /\ approvalCount' = [approvalCount EXCEPT ![e] = 0]
                /\ rejectedWhileApproved' = [rejectedWhileApproved EXCEPT ![e] = @ \/ (m \in approvals[e])]
                /\ UNCHANGED resubmitted

\* @req R7
\* @input issuance: the equipment store
Issue(e) == /\ status[e] = "approved"
          /\ status' = [status EXCEPT ![e] = "issued"]
          /\ UNCHANGED <<approvals, resubmitted, approvalCount, rejectedWhileApproved>>

\* @req R8
Resubmit(e) == /\ status[e] = "rejected"
               /\ ~resubmitted[e]
               /\ status' = [status EXCEPT ![e] = "submitted"]
               /\ resubmitted' = [resubmitted EXCEPT ![e] = TRUE]
               /\ UNCHANGED <<approvals, approvalCount, rejectedWhileApproved>>

\* @saturation
Done == /\ \A e \in Ids : status[e] = "issued" \/ (status[e] = "rejected" /\ resubmitted[e])
        /\ UNCHANGED vars

Next == \/ \E e \in Ids : Submit(e) \/ Issue(e) \/ Resubmit(e)
        \/ \E e \in Ids, p \in Supervisors \cup {Head} : Approve(e, p) \/ Reject(e, p)
        \/ Done

Spec == Init /\ [][Next]_vars

\* @req R3 R4
ApprovedHasEnough == \A e \in Ids : status[e] \in {"approved", "issued"} => Cardinality(approvals[e]) >= Needed(e)

\* @req R2
NoSelfApproval == \A e \in Ids : Submitter[e] \notin approvals[e]

\* @req R5
\* approvalCount counts approval steps (a ghost the code need not have): each one added a new approver.
EachApprovalByANewApprover == \A e \in Ids : approvalCount[e] = Cardinality(approvals[e])

\* @req R6
RejectClears == \A e \in Ids : status[e] = "rejected" => approvals[e] = {}

\* @req R6
\* rejectedWhileApproved is a ghost: it would go TRUE only if a reject were let through
\* while its actor was already an approver, which the guard on Reject forbids.
NoRejectByPriorApprover == \A e \in Ids : ~rejectedWhileApproved[e]

\* @req R1
SubmitOnlyFromDraft == [][\A e \in Ids : status[e] = "draft" => status'[e] \in {"draft", "submitted"}]_vars

\* @req R7
IssuedStaysIssued == [][\A e \in Ids : status[e] = "issued" => status'[e] = "issued"]_vars

\* @req R8
ResubmitOnce == [][\A e \in Ids : (status[e] = "rejected" /\ status'[e] = "submitted") => ~resubmitted[e]]_vars

\* @req R9
HeadOnLargeOnly == \A e \in Ids : Head \in approvals[e] => e \in Large

=============================================================================
