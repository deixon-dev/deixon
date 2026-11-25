------------------------------- MODULE CrashLoss -------------------------------
\* Probe for Pod_CrashRestart: an instance acknowledges writes it keeps only in memory.
\* A crash wipes the memory; the acknowledgements stand. With MaxCrashes = 0 nothing is lost.
EXTENDS Naturals

CONSTANTS MaxCrashes, MaxWrites

VARIABLES up, crashes, mem, acked

Pod == INSTANCE Pod_CrashRestart WITH Instances <- {1}

vars == <<up, crashes, mem, acked>>

TypeOK == /\ Pod!PodTypeOK
          /\ mem \in 0..MaxWrites
          /\ acked \in 0..MaxWrites

Init == /\ Pod!PodInit
        /\ mem = 0
        /\ acked = 0

\* @bound MaxWrites acked
Write == /\ Pod!PodUp(1)
         /\ acked < MaxWrites
         /\ mem' = mem + 1
         /\ acked' = acked + 1
         /\ UNCHANGED <<up, crashes>>

Crash == /\ Pod!PodCrash(1)
         /\ mem' = 0
         /\ UNCHANGED acked

Restart == /\ Pod!PodRestart(1)
           /\ UNCHANGED <<mem, acked>>

\* @saturation
Done == /\ acked = MaxWrites
        /\ Pod!PodUp(1)
        /\ UNCHANGED vars

Next == Write \/ Crash \/ Restart \/ Done

Spec == Init /\ [][Next]_vars

\* Every acknowledged write is still held.
NothingAckedIsLost == mem = acked
=============================================================================
