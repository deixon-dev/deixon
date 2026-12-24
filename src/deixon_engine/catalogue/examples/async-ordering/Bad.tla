---- MODULE Bad ----
\* Catalogue example, async-ordering, with a deliberate flaw: a future with N done-callbacks, registered in order
\* (fut.add_done_callback(cb_1) ... cb_N), some possibly after the result is set. One
\* dispatcher runs them.
EXTENDS Naturals

CONSTANT N

Callbacks == 1..N

VARIABLES registered, resolved, runs
vars == <<registered, resolved, runs>>

Init == registered = 0 /\ resolved = FALSE /\ runs = [c \in Callbacks |-> 0]

Register == /\ registered < N
            /\ registered' = registered + 1
            /\ UNCHANGED <<resolved, runs>>

Resolve == /\ ~resolved
           /\ resolved' = TRUE
           /\ UNCHANGED <<registered, runs>>

\* FLAW: each callback is scheduled as its own task (loop.create_task per callback), so the
\* tasks run in any order: the guard "\A d \in Callbacks : d < c => runs[d] > 0" is gone.
Run(c) == /\ resolved
          /\ c <= registered
          /\ runs[c] = 0
          /\ runs' = [runs EXCEPT ![c] = @ + 1]
          /\ UNCHANGED <<registered, resolved>>

\* @saturation
Done == resolved /\ registered = N /\ (\A c \in Callbacks : runs[c] > 0) /\ UNCHANGED vars

Next == Register \/ Resolve \/ (\E c \in Callbacks : Run(c)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ registered \in 0..N
          /\ resolved \in BOOLEAN
          /\ runs \in [Callbacks -> 0..2]

TimesRun(c) == runs[c]
RegisteredBefore(c1, c2) == c1 < c2
Ran(c) == runs[c] > 0

\* Template: CallbackOnce    == \A c \in <Callbacks> : <TimesRun>(c) <= 1
\* Every registered callback runs at most once.
CallbackOnce == \A c \in Callbacks : TimesRun(c) <= 1
\* Template: CallbackInOrder == \A c1, c2 \in <Callbacks> : <RegisteredBefore>(c1, c2) /\ <Ran>(c2) => <Ran>(c1)
\* A callback never runs before a callback registered ahead of it.
CallbackInOrder == \A c1, c2 \in Callbacks : RegisteredBefore(c1, c2) /\ Ran(c2) => Ran(c1)
====
