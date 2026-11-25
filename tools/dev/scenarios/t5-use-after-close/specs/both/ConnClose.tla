---- MODULE ConnClose ----
\* @origin agent
\* A sender checks the connection is open, then sends; the reloader closes it. Property: a send that passed the
\* check is not lost to a close in between.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t5.Conn.closed
    closed,
    \* @origin agent
    \* @ghost
    \* the sender passed the open check while the connection was open
    passed,
    pc

vars == <<closed, passed, pc>>

\* @origin agent
TypeOK == closed \in BOOLEAN /\ passed \in BOOLEAN /\ pc \in [{"s", "r"} -> {"check", "send", "close", "done"}]

\* @origin agent
Init == closed = FALSE /\ passed = FALSE /\ pc = [t \in {"s", "r"} |-> IF t = "s" THEN "check" ELSE "close"]

\* @origin agent
\* @code t5.Conn.send
\* @at src/main/java/t5/Conn.java: if (!closed) { within Conn.send
Check == pc["s"] = "check" /\ passed' = ~closed /\ pc' = [pc EXCEPT !["s"] = IF closed THEN "done" ELSE "send"]
         /\ UNCHANGED closed

\* @origin agent
\* @code t5.Conn.send
\* @at src/main/java/t5/Conn.java: sent = sent + 1; within Conn.send
Send == pc["s"] = "send" /\ pc' = [pc EXCEPT !["s"] = "done"] /\ UNCHANGED <<closed, passed>>

\* @origin agent
\* @code t5.Conn.close
\* @at src/main/java/t5/Conn.java: closed = true; within Conn.close
Close == pc["r"] = "close" /\ closed' = TRUE /\ pc' = [pc EXCEPT !["r"] = "done"] /\ UNCHANGED passed

\* @origin agent
Done == pc["s"] = "done" /\ pc["r"] = "done" /\ UNCHANGED vars

\* @origin agent
Next == Check \/ Send \/ Close \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* A message that passed the open check is sent on an open connection.
SentWhileOpen == pc["s"] = "send" => ~closed
====
