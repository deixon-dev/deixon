------------------------------ MODULE Session_Sticky ------------------------------
\* Platform module: sessions in instance memory behind a load
\* balancer with sticky sessions.
\*
\* Trust statement: assumes the load balancer sends every request of a user to the
\* instance that served its first one, for as long as that instance lives. Instance
\* loss is not modelled here; combine with Pod_CrashRestart for that. The stronger
\* sibling of Session_LocalMemory, with the same operators; SessRoute is never enabled.
EXTENDS Naturals

CONSTANTS SInstances, Users

VARIABLES sessions, route

SessVars == <<sessions, route>>

SessTypeOK == /\ sessions \in [SInstances -> SUBSET Users]
              /\ route \in [Users -> SInstances]

SessInit(r) == /\ sessions = [i \in SInstances |-> {}]
               /\ route = r

\* Sticky: a user's route never changes.
SessRoute(u, i) == /\ route[u] # i
                   /\ route[u] = i
                   /\ UNCHANGED <<sessions, route>>

SessLogin(u) == /\ sessions' = [sessions EXCEPT ![route[u]] = @ \cup {u}]
                /\ UNCHANGED route

SessHas(u) == u \in sessions[route[u]]
=============================================================================
