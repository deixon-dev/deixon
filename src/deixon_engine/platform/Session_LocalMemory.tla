---------------------------- MODULE Session_LocalMemory ----------------------------
\* Platform module: sessions kept in each instance's memory, with a
\* load balancer that may send any request to any instance.
\*
\* Trust statement: assumes a session written on an instance is visible on that instance
\* only, and that routing is free to change between requests. With more than one
\* instance a logged-in user's next request can land where the session is not.
\* Stronger sibling: Session_Sticky (same operators; a user's requests stay on one
\* instance).
EXTENDS Naturals

CONSTANTS SInstances, Users

VARIABLES sessions, route

SessVars == <<sessions, route>>

SessTypeOK == /\ sessions \in [SInstances -> SUBSET Users]
              /\ route \in [Users -> SInstances]

SessInit(r) == /\ sessions = [i \in SInstances |-> {}]
               /\ route = r

\* The load balancer sends u's next request to instance i.
SessRoute(u, i) == /\ route[u] # i
                   /\ route' = [route EXCEPT ![u] = i]
                   /\ UNCHANGED sessions

\* u logs in on the instance its request reached.
SessLogin(u) == /\ sessions' = [sessions EXCEPT ![route[u]] = @ \cup {u}]
                /\ UNCHANGED route

\* Does the instance serving u's request hold u's session?
SessHas(u) == u \in sessions[route[u]]
=============================================================================
