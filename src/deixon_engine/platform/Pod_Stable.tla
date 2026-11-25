------------------------------- MODULE Pod_Stable -------------------------------
\* Platform module: instances that are never killed. The stronger
\* sibling of Pod_CrashRestart, with the same operators; PodCrash is never enabled.
\*
\* Trust statement: assumes no instance is ever killed or restarted. True of almost no
\* production system; use it only to show what a crash adds, never as a deployment.
EXTENDS Naturals

CONSTANTS Instances, MaxCrashes

VARIABLES up, crashes

PodVars == <<up, crashes>>

PodTypeOK == /\ up \in [Instances -> BOOLEAN]
             /\ crashes \in 0..MaxCrashes

PodInit == /\ up = [i \in Instances |-> TRUE]
           /\ crashes = 0

PodUp(i) == up[i]

PodCrash(i) == /\ ~up[i]
               /\ up[i]
               /\ UNCHANGED <<up, crashes>>

PodRestart(i) == /\ ~up[i]
                 /\ up' = [up EXCEPT ![i] = TRUE]
                 /\ UNCHANGED crashes
=============================================================================
