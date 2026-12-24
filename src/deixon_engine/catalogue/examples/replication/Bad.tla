---- MODULE Bad ----
\* Catalogue example, replication, with a deliberate flaw: a primary (replica 1) and one read replica (replica 2) hold a
\* register. NC clients each write once to the primary, which numbers the write (a version) and
\* ships it to the replica asynchronously; the channel may reorder messages. Clients read from
\* the primary.
EXTENDS Naturals

CONSTANT NC

Replicas == 1..2
Clients == 1..NC
Versions == 0..NC
NotRead == NC + 1

VARIABLES state, version, msgs, lastw, readv
vars == <<state, version, msgs, lastw, readv>>

Init == /\ state = [r \in Replicas |-> 0]
        /\ version = 0
        /\ msgs = {}
        /\ lastw = [c \in Clients |-> 0]
        /\ readv = [c \in Clients |-> NotRead]

Write(c) == /\ lastw[c] = 0
            /\ version' = version + 1
            /\ state' = [state EXCEPT ![1] = version + 1]
            /\ msgs' = msgs \cup {version + 1}
            /\ lastw' = [lastw EXCEPT ![c] = version + 1]
            /\ UNCHANGED readv

\* FLAW: the replica applies every shipped write as it arrives, with no version check; when the
\* channel reorders two writes, the replica ends on the older one and never converges.
Replicate(m) == /\ m \in msgs
                /\ msgs' = msgs \ {m}
                /\ state' = [state EXCEPT ![2] = m]
                /\ UNCHANGED <<version, lastw, readv>>

\* A client that has written reads the register from the primary.
ReadPrimary(c) == /\ lastw[c] # 0
                  /\ readv[c] = NotRead
                  /\ readv' = [readv EXCEPT ![c] = state[1]]
                  /\ UNCHANGED <<state, version, msgs, lastw>>

\* @saturation
Done == (\A c \in Clients : readv[c] # NotRead) /\ msgs = {} /\ UNCHANGED vars

Next == (\E c \in Clients : Write(c) \/ ReadPrimary(c)) \/ (\E m \in Versions : Replicate(m)) \/ Done

\* Replication is guaranteed to deliver every shipped write.
Spec == Init /\ [][Next]_vars /\ \A m \in Versions : WF_vars(Replicate(m))

TypeOK == /\ state \in [Replicas -> Versions]
          /\ version \in Versions
          /\ msgs \subseteq Versions
          /\ lastw \in [Clients -> Versions]
          /\ readv \in [Clients -> Versions \cup {NotRead}]

State == state
Read(c) == readv[c] # NotRead
LastWrite(c) == lastw[c]
Sees(c, v) == readv[c] >= v

\* Template: Converges        == <>[](\A r1, r2 \in <Replicas> : <State>[r1] = <State>[r2])
\* All copies eventually hold the same content.
Converges == <>[](\A r1, r2 \in Replicas : State[r1] = State[r2])
\* Template: ReadYourWrites   == \A c \in <Clients> : <Read>(c) => <Sees>(c, <LastWrite>(c))
\* A client always sees its own last write.
ReadYourWrites == \A c \in Clients : Read(c) => Sees(c, LastWrite(c))
====
