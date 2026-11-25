---- MODULE CounterI ----
EXTENDS Naturals
VARIABLES n

\* Published interface of the existing counter module. The real behaviour the
\* stated context omits: at 2, Count wraps to 0 instead of raising.
Init == n = 0

Inc == \/ /\ n < 2
             /\ n' = n + 1
          \/ /\ n = 2
             /\ n' = 0

\* Golden Cap: the counter never leaves 0..2 (FX-b re-checks this against the feature).
Cap == n \in 0..2
====
