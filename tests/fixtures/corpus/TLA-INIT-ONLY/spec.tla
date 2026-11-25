---- MODULE spec ----
EXTENDS Naturals

CONSTANT MaxDepth

CONSTANTS DepthLimit

VARIABLES depth, status

vars == <<depth, status>>

StatusValues == {"active", "limit_reached", "terminated"}

TypeOK ==
    /\ depth \in 0..MaxDepth
    /\ status \in StatusValues

\* Depth never exceeds the limit in active state
depth_limit_enforced == (status = "active") => depth <= DepthLimit

\* On limit reached, system immediately terminates
immediate_termination == (status = "limit_reached") => <>(status = "terminated")

init ==
    /\ depth = 0
    /\ status = "active"

increase_depth ==
    /\ status = "active"
    /\ depth < DepthLimit
    /\ depth' = depth + 1
    /\ UNCHANGED status

enforce_limit ==
    /\ status = "active"
    /\ depth = DepthLimit
    /\ status' = "terminated"
    /\ UNCHANGED depth

Init == init

\* End: depth reached DepthLimit and the system terminated.
finished == status = "terminated"

Done == finished /\ UNCHANGED vars

Next ==
    \/ increase_depth
    \/ enforce_limit
    \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(increase_depth \/ enforce_limit)

\* Termination: system eventually terminates
Termination == <>(status = "terminated")

====
