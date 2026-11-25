---- MODULE Async ----
\* Interface: completes results. CompleteAll guards the completion count with MaxCompletions.
EXTENDS Naturals

CONSTANTS Requests, MaxCompletions

VARIABLES ready, completions

AInit == /\ ready = [r \in 1..Requests |-> FALSE]
         /\ completions = [r \in 1..Requests |-> 0]

CompleteAll(S) == /\ \A r \in S : completions[r] < MaxCompletions
                  /\ ready' = [r \in 1..Requests |-> IF r \in S THEN TRUE ELSE ready[r]]
                  /\ completions' = [r \in 1..Requests |-> IF r \in S THEN completions[r] + 1 ELSE completions[r]]
====
