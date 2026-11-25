------------------------------- MODULE LostSession -------------------------------
\* Probe: a user logs in on the instance its request reached, then keeps making requests.
\* Session_LocalMemory admits a request landing where the session is not;
\* Session_Sticky excludes it.
EXTENDS Naturals

CONSTANTS SInstances

VARIABLES sessions, route, loggedIn

S == INSTANCE Session_LocalMemory WITH Users <- {"u"}

vars == <<sessions, route, loggedIn>>

TypeOK == /\ S!SessTypeOK
          /\ loggedIn \in BOOLEAN

Init == /\ S!SessInit([u \in {"u"} |-> 1])
        /\ loggedIn = FALSE

Login == /\ ~loggedIn
         /\ S!SessLogin("u")
         /\ loggedIn' = TRUE

NextRequest == \E i \in SInstances :
                  /\ S!SessRoute("u", i)
                  /\ UNCHANGED loggedIn

\* @saturation
Done == /\ loggedIn
        /\ UNCHANGED vars

Next == Login \/ NextRequest \/ Done

Spec == Init /\ [][Next]_vars

\* A logged-in user's request reaches an instance holding the session.
StaysLoggedIn == loggedIn => S!SessHas("u")
=============================================================================
