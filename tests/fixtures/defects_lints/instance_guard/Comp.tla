---- MODULE Comp ----
\* Defect 13: MaxCompletions is guarded only inside H!CompleteAll (passed in by name).
EXTENDS Naturals

CONSTANTS
    Callers,
    \* @bound MaxCompletions completions
    MaxCompletions

VARIABLES ready, completions

vars == <<ready, completions>>

H == INSTANCE Async WITH Requests <- Callers

TypeOK == /\ ready \in [1..Callers -> BOOLEAN]
          /\ completions \in [1..Callers -> 0..MaxCompletions]

Init == H!AInit

Expire == H!CompleteAll(1..Callers)

\* @saturation
Done == /\ \A r \in 1..Callers : ready[r]
        /\ UNCHANGED vars

Next == Expire \/ Done

Spec == Init /\ [][Next]_vars

Bounded == \A r \in 1..Callers : completions[r] <= MaxCompletions
====
