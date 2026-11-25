------------------------- MODULE RollingDeploy_TwoVersions -------------------------
\* Platform module: a rolling deploy, upgrading one instance at a
\* time, so the old and the new version run side by side.
\*
\* Trust statement: assumes instances are upgraded one by one and never downgraded;
\* models two versions (1 = old, 2 = new). Code that only the new version understands
\* (a new data or message format) can be read by an old instance mid-rollout.
\* Stronger sibling: Deploy_Recreate (same operators; every instance switches together).
EXTENDS Naturals

CONSTANTS DInstances

VARIABLES version

DeployVars == <<version>>

DeployTypeOK == version \in [DInstances -> {1, 2}]

DeployInit == version = [i \in DInstances |-> 1]

DeployUpgrade(i) == /\ version[i] = 1
                    /\ version' = [version EXCEPT ![i] = 2]

DeployVersion(i) == version[i]
=============================================================================
