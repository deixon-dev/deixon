---- MODULE Bad ----
\* Catalogue example, data-consistency, with a deliberate flaw: N workers each handle one request that the queue
\* delivers twice (a redelivery). A worker reads the shared counter and writes it back in two
\* steps, under a lock; an idempotency record (applied) makes the redelivery a no-op.
EXTENDS Naturals

CONSTANT N

Requests == 1..N
MaxDeliveries == 2

VARIABLES shared, tmp, lock, pc, deliveries, applied
vars == <<shared, tmp, lock, pc, deliveries, applied>>

Init == /\ shared = 0
        /\ tmp = [r \in Requests |-> 0]
        /\ lock = 0
        /\ pc = [r \in Requests |-> "idle"]
        /\ deliveries = [r \in Requests |-> 0]
        /\ applied = [r \in Requests |-> 0]

\* A delivery arrives: take the lock and read the counter (value = counter.get()).
Receive(r) == /\ pc[r] = "idle"
              /\ deliveries[r] < MaxDeliveries
              \* FLAW: the read does not wait for the lock (the guard "lock = 0" is missing), so two
              \* workers can read the same value and the second write loses the first update.
              /\ lock' = r
              /\ tmp' = [tmp EXCEPT ![r] = shared]
              /\ deliveries' = [deliveries EXCEPT ![r] = @ + 1]
              /\ pc' = [pc EXCEPT ![r] = "write"]
              /\ UNCHANGED <<shared, applied>>

\* First delivery: write the incremented value back, record it as applied, release the lock.
Apply(r) == /\ pc[r] = "write"
            /\ applied[r] = 0
            /\ shared' = tmp[r] + 1
            /\ applied' = [applied EXCEPT ![r] = @ + 1]
            /\ lock' = 0
            /\ pc' = [pc EXCEPT ![r] = "idle"]
            /\ UNCHANGED <<tmp, deliveries>>

\* Redelivery: already applied, so only release the lock.
Skip(r) == /\ pc[r] = "write"
           /\ applied[r] # 0
           /\ lock' = 0
           /\ pc' = [pc EXCEPT ![r] = "idle"]
           /\ UNCHANGED <<shared, tmp, deliveries, applied>>

\* @saturation
Done == (\A r \in Requests : pc[r] = "idle" /\ deliveries[r] = MaxDeliveries) /\ UNCHANGED vars

Next == (\E r \in Requests : Receive(r) \/ Apply(r) \/ Skip(r)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ shared \in 0..(MaxDeliveries * N)
          /\ tmp \in [Requests -> 0..(MaxDeliveries * N)]
          /\ lock \in 0..N
          /\ pc \in [Requests -> {"idle", "write"}]
          /\ deliveries \in [Requests -> 0..MaxDeliveries]
          /\ applied \in [Requests -> 0..MaxDeliveries]

AllDone == \A r \in Requests : pc[r] = "idle" /\ deliveries[r] = MaxDeliveries
ExpectedFromEveryUpdate == N
TimesApplied(r) == applied[r]

\* Template: NoLostUpdate == <AllDone> => <Shared> = <ExpectedFromEveryUpdate>
\* Once everything is done, the total reflects every update.
NoLostUpdate == AllDone => shared = ExpectedFromEveryUpdate
\* Template: AtMostOnce   == \A r \in <Requests> : <TimesApplied>(r) <= 1
\* Every request is applied at most once.
AtMostOnce == \A r \in Requests : TimesApplied(r) <= 1
====
