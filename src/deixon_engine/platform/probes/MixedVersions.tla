------------------------------ MODULE MixedVersions ------------------------------
\* Probe: the new version writes data in a new format that the old version cannot read.
\* RollingDeploy_TwoVersions admits an old instance reading new data; Deploy_Recreate
\* excludes it.
EXTENDS Naturals

CONSTANTS DInstances

VARIABLES version, format, badRead

D == INSTANCE RollingDeploy_TwoVersions

vars == <<version, format, badRead>>

TypeOK == /\ D!DeployTypeOK
          /\ format \in {1, 2}
          /\ badRead \in BOOLEAN

Init == /\ D!DeployInit
        /\ format = 1
        /\ badRead = FALSE

Upgrade == \E i \in DInstances :
              /\ D!DeployUpgrade(i)
              /\ UNCHANGED <<format, badRead>>

\* An instance writes data in its own version's format.
Write == \E i \in DInstances :
            /\ format # D!DeployVersion(i)
            /\ format' = D!DeployVersion(i)
            /\ UNCHANGED <<version, badRead>>

\* An instance reads the data.
Read == \E i \in DInstances :
           /\ ~badRead
           /\ format > D!DeployVersion(i)
           /\ badRead' = TRUE
           /\ UNCHANGED <<version, format>>

\* @saturation
Done == /\ \A i \in DInstances : D!DeployVersion(i) = 2
        /\ format = 2
        /\ UNCHANGED vars

Next == Upgrade \/ Write \/ Read \/ Done

Spec == Init /\ [][Next]_vars

\* No instance reads data in a format newer than it understands.
NoNewerFormatRead == ~badRead
=============================================================================
