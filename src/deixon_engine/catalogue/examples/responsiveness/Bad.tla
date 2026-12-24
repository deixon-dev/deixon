---- MODULE Bad ----
\* Catalogue example, responsiveness, with a deliberate flaw: a server answers N requests. The backend may answer
\* (opportunistically) or hang; a timeout answers any request still pending after Bound ticks.
\* The age of a request is counted in ticks (the explicit clock the catalogue asks for).
EXTENDS Naturals

\* @bound Bound age
CONSTANTS N, Bound

Requests == 1..N

VARIABLES status, age
vars == <<status, age>>

Init == status = [r \in Requests |-> "new"] /\ age = [r \in Requests |-> 0]

Request(r) == /\ status[r] = "new"
              /\ status' = [status EXCEPT ![r] = "pending"]
              /\ UNCHANGED age

\* The backend answers (it may also never do so: this action is not fair).
Answer(r) == /\ status[r] = "pending"
             /\ status' = [status EXCEPT ![r] = "answered"]
             /\ UNCHANGED age

\* FLAW: an off-by-one in the timeout check (age > Bound instead of age >= Bound): the clock
\* may tick once more past a request that is due, so it waits Bound + 1 ticks.
Tick == /\ \E r \in Requests : status[r] = "pending"
        /\ \A r \in Requests : status[r] = "pending" => age[r] <= Bound
        /\ age' = [r \in Requests |-> IF status[r] = "pending" THEN age[r] + 1 ELSE age[r]]
        /\ UNCHANGED status

\* The timeout answers the caller with an error.
TimeOut(r) == /\ status[r] = "pending"
              /\ age[r] > Bound
              /\ status' = [status EXCEPT ![r] = "answered"]
              /\ UNCHANGED age

\* @saturation
Done == (\A r \in Requests : status[r] = "answered") /\ UNCHANGED vars

Next == Tick \/ (\E r \in Requests : Request(r) \/ Answer(r) \/ TimeOut(r)) \/ Done

\* Fairness as for progress: the clock and the timeout are guaranteed to run; the backend is not.
Spec == Init /\ [][Next]_vars /\ WF_vars(Tick) /\ \A r \in Requests : WF_vars(TimeOut(r))

TypeOK == /\ status \in [Requests -> {"new", "pending", "answered"}]
          /\ age \in [Requests -> 0..(Bound + 1)]

Requested(r) == status[r] = "pending"
Answered(r) == status[r] = "answered"
StepsSince(r) == age[r]

\* Template: Responsive == \A r \in <Requests> : <Requested>(r) ~> <Answered>(r)
\* Every request is eventually answered.
Responsive == \A r \in Requests : Requested(r) ~> Answered(r)
\* Template: Bounded    == \A r \in <Requests> : <Requested>(r) => <StepsSince>(r) <= <Bound>
\* No request waits past its bound.
Bounded == \A r \in Requests : Requested(r) => StepsSince(r) <= Bound
====
