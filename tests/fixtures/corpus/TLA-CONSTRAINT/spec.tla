--------------------------- MODULE spec ---------------------------
(*
  Lamport Logical Clock specification.
  Models N processes maintaining logical clocks that respect causal ordering.
*)

EXTENDS FiniteSets, Naturals, Sequences

CONSTANT N  \* Number of processes

Max(S) == CHOOSE m \in S : \A n \in S : m >= n

VARIABLE clock  \* clock[p] = logical clock value of process p

VARIABLE msg    \* Message queue: sequence of (sender, timestamp) pairs
VARIABLE pc     \* Program counter for each process

Init ==
  /\ clock = [p \in 1..N |-> 0]
  /\ msg = <<>>
  /\ pc = [p \in 1..N |-> "ready"]

\* Process p sends a message to another process
SendMsg(p) ==
  /\ pc[p] = "ready"
  /\ clock' = [clock EXCEPT ![p] = clock[p] + 1]
  /\ msg' = Append(msg, <<p, clock'[p]>>)
  /\ pc' = [pc EXCEPT ![p] = "sent"]
  /\ UNCHANGED <<>>

\* Process p receives a message from the queue
ReceiveMsg(p) ==
  /\ pc[p] \in {"ready", "sent"}
  /\ msg /= <<>>
  /\ LET sender == msg[1][1]
         timestamp == msg[1][2]
     IN /\ clock' = [clock EXCEPT ![p] = Max({clock[p], timestamp}) + 1]
        /\ msg' = Tail(msg)
        /\ pc' = [pc EXCEPT ![p] = "ready"]

\* Process p performs a local action
LocalAction(p) ==
  /\ pc[p] \in {"ready", "sent"}
  /\ clock' = [clock EXCEPT ![p] = clock[p] + 1]
  /\ pc' = [pc EXCEPT ![p] = "ready"]
  /\ UNCHANGED <<msg>>

Next == \E p \in 1..N:
  \/ SendMsg(p) \/ ReceiveMsg(p) \/ LocalAction(p)

Spec == Init /\ [][Next]_<<clock, msg, pc>>
\* Type invariant: the domain of every variable
TypeOK ==
  /\ clock \in [1..N -> Nat]
  /\ \A i \in 1..Len(msg) : msg[i] \in (1..N) \X Nat
  /\ pc \in [1..N -> {"ready", "sent"}]


\* Invariant: clocks are always non-negative
ClockNonNegative == \A p \in 1..N: clock[p] >= 0

\* Invariant: if process p sent message with timestamp t, clock[p] was t at some point
\* (This is a simplified version for verification)


\* GOV-016 bounded verification: exploration bound only, not a spec change
StateConstraint ==
    /\ Len(msg) <= 6
    /\ \A sc_i \in DOMAIN clock : clock[sc_i] <= 6

=============================================================================
