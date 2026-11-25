---------------------------- MODULE Pod_CrashRestart ----------------------------
\* Platform module: an instance can be killed at any point and is
\* restarted with fresh in-process state.
\*
\* Trust statement: assumes the orchestrator restarts a killed instance and that a
\* restarted instance keeps nothing from memory. It says nothing about in-flight
\* requests beyond losing them. A client wipes its own per-instance variables in the
\* same step as PodCrash(i), and its actions on instance i require PodUp(i).
EXTENDS Naturals

CONSTANTS Instances, MaxCrashes

VARIABLES up, crashes

PodVars == <<up, crashes>>

PodTypeOK == /\ up \in [Instances -> BOOLEAN]
             /\ crashes \in 0..MaxCrashes

PodInit == /\ up = [i \in Instances |-> TRUE]
           /\ crashes = 0

PodUp(i) == up[i]

\* MaxCrashes keeps the model finite; the client declares it with @bound.
PodCrash(i) == /\ up[i]
               /\ crashes < MaxCrashes
               /\ up' = [up EXCEPT ![i] = FALSE]
               /\ crashes' = crashes + 1

PodRestart(i) == /\ ~up[i]
                 /\ up' = [up EXCEPT ![i] = TRUE]
                 /\ UNCHANGED crashes
=============================================================================
