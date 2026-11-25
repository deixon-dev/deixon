------------------------------ MODULE Deploy_Recreate ------------------------------
\* Platform module: a recreate deploy, stopping every old instance
\* before any new one starts, so two versions never run at once.
\*
\* Trust statement: assumes the deploy tool stops all instances before starting the new
\* version (Kubernetes strategy Recreate, a blue/green switch of all traffic). The
\* stronger sibling of RollingDeploy_TwoVersions, with the same operators.
EXTENDS Naturals

CONSTANTS DInstances

VARIABLES version

DeployVars == <<version>>

DeployTypeOK == version \in [DInstances -> {1, 2}]

DeployInit == version = [i \in DInstances |-> 1]

\* Every instance switches in the same step.
DeployUpgrade(i) == /\ version[i] = 1
                    /\ version' = [j \in DInstances |-> 2]

DeployVersion(i) == version[i]
=============================================================================
