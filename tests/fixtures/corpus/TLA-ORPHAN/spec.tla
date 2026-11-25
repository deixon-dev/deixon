--------------------------- MODULE spec ---------------------------
(*
  Peterson's Mutual Exclusion Algorithm for two processes.
  Uses two shared variables: flag[i] (interest in entering critical section)
  and turn (whose turn it is).

  Follows PetersonMutex in code/python/system_003_peterson_mutex.py and
  code/go/system_003_peterson_mutex.go. wait_for_turn / WaitForTurn first
  yields the turn to the other process and only then tests the entry
  condition, (not flag[other]) or turn = self; the caller repeats the call
  until it enters. The yield and the test are separate steps here because the
  other process can run between them, and that interleaving is what the
  "turn = self" disjunct exists for.

  An earlier version of this module tested the entry condition against the
  turn value from before the yield, in a single step. That let the second
  process in while the first was still inside: TLC reported both processes in
  the critical section.
*)

EXTENDS Naturals, FiniteSets

VARIABLE flag, turn, pc

vars == <<flag, turn, pc>>

Procs == {0, 1}

Init ==
  /\ flag = [i \in Procs |-> FALSE]
  /\ turn = 0
  /\ pc = [i \in Procs |-> "noncrit"]

\* want_to_enter: process i declares interest.
EnterWant(i) ==
  /\ pc[i] = "noncrit"
  /\ flag' = [flag EXCEPT ![i] = TRUE]
  /\ pc' = [pc EXCEPT ![i] = "want"]
  /\ UNCHANGED turn

\* wait_for_turn, first half: yield the turn to the other process.
Yield(i) ==
  /\ pc[i] = "want"
  /\ turn' = 1 - i
  /\ pc' = [pc EXCEPT ![i] = "wait"]
  /\ UNCHANGED flag

\* wait_for_turn, second half: enter if the other process is not interested
\* or the turn is still ours; otherwise the caller calls again.
Test(i) ==
  /\ pc[i] = "wait"
  /\ LET j == 1 - i IN
       pc' = [pc EXCEPT ![i] = IF ~flag[j] \/ turn = i THEN "crit" ELSE "want"]
  /\ UNCHANGED <<flag, turn>>

\* Process i does its critical work.
InCrit(i) ==
  /\ pc[i] = "crit"
  /\ pc' = [pc EXCEPT ![i] = "exit"]
  /\ UNCHANGED <<flag, turn>>

\* exit_critical_section: withdraw interest.
Exit(i) ==
  /\ pc[i] = "exit"
  /\ flag' = [flag EXCEPT ![i] = FALSE]
  /\ pc' = [pc EXCEPT ![i] = "noncrit"]
  /\ UNCHANGED turn

Next == \E i \in Procs :
  \/ EnterWant(i) \/ Yield(i) \/ Test(i) \/ InCrit(i) \/ Exit(i)

Spec == Init /\ [][Next]_vars

TypeOK ==
  /\ flag \in [Procs -> BOOLEAN]
  /\ turn \in Procs
  /\ pc \in [Procs -> {"noncrit", "want", "wait", "crit", "exit"}]

\* Mutual exclusion: at most one process in critical section
MutualExclusion ==
  LET count == Cardinality({i \in Procs : pc[i] = "crit"}) IN
  count <= 1

\* A process's flag is raised exactly while it is outside noncrit.
FlagPCConsistency ==
  \A i \in Procs : flag[i] <=> pc[i] /= "noncrit"

\* A process in the critical section while the other has yielded holds the
\* turn: the other's yield was the last write to turn.
TurnOrdering ==
  \A i \in Procs : (pc[i] = "crit" /\ pc[1 - i] = "wait") => turn = i

\* Combined strengthened invariant
StrengthenedInvariant == MutualExclusion /\ FlagPCConsistency /\ TurnOrdering

=============================================================================
