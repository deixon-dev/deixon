---- MODULE spec ----
(*
  Lease-based lock service with fencing tokens -- written from
  code/*/system_027_distributed_lock.* (the same design in all five languages).

  The service (DistributedLock) keeps a map key -> LeasedLock(holder, token,
  expiresAt) and one token counter. acquire(key, holder) runs under the
  service mutex: if the key has a lease and now < expiresAt it refuses;
  otherwise it increments the counter and stores a new lease that expires TTL
  after now (overwriting an expired one). release(key, token) removes the
  lease only if it still carries that token. The protected FencedResource
  accepts write(token, value) only if token >= the highest token it has seen.

  Each client (a worker thread / goroutine / async task in main) repeats
  MaxRounds times: acquire (retrying while refused), write to the resource,
  release. Every service and resource method is one atomic step here because
  the code runs each under a mutex (Node: synchronously on the event loop).
  A refused acquire changes nothing, so it is a stutter and not an action.
  The clock is `now`, advanced by Tick; a client may be paused for any number
  of ticks between its steps, which is how a lease can expire while its
  holder is still in the critical section.

  main uses one key, "resource-1"; the spec models that key. Keys are
  independent map entries in the code, sharing only the token counter.
*)
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS
  Clients,    \* worker threads in main (code: THREADS = 8 names client-0..client-7)
  TTL,        \* lease length in ticks (code: CONCURRENT_TTL_MS = 10000, DEMO_TTL_MS = 100)
  MaxTime,    \* clock bound for the model
  MaxRounds   \* critical sections per client (code: ROUNDS = 200)

ASSUME Cardinality(Clients) >= 2            \* contention needs two clients (code has 8)
ASSUME TTL \in Nat /\ TTL >= 1              \* a lease is valid for at least one tick
ASSUME MaxTime \in Nat /\ MaxTime > TTL     \* expiry is reachable, as in the demo (t=150 > TTL 100)
ASSUME MaxRounds \in Nat /\ MaxRounds >= 1  \* scaled down from ROUNDS = 200

Key == "resource-1"
NoValue == "none"

VARIABLES
  leases,       \* service map: partial function Key -> [holder, token, expiresAt]
  lastToken,    \* service token counter (tokens handed out are 1, 2, ...)
  now,          \* clock
  pc,           \* client -> "idle" | "acquired" | "wrote"
  token,        \* client -> fencing token from its last successful acquire (0 before any)
  grantedUntil, \* client -> expiresAt of that grant (ghost: the lease record the client was given)
  rounds,       \* client -> critical sections completed
  highest,      \* FencedResource.highest_token
  value,        \* FencedResource.value: the client whose write was last accepted
  accepted      \* ghost: tokens of accepted writes, in order

vars == <<leases, lastToken, now, pc, token, grantedUntil, rounds, highest, value, accepted>>

LeaseValid == Key \in DOMAIN leases /\ now < leases[Key].expiresAt

Init ==
  /\ leases = [k \in {} |-> 0]
  /\ lastToken = 0
  /\ now = 0
  /\ pc = [c \in Clients |-> "idle"]
  /\ token = [c \in Clients |-> 0]
  /\ grantedUntil = [c \in Clients |-> 0]
  /\ rounds = [c \in Clients |-> 0]
  /\ highest = 0
  /\ value = NoValue
  /\ accepted = <<>>

\* DistributedLock.acquire succeeding: no lease, or the lease has expired.
Acquire(c) ==
  /\ pc[c] = "idle"
  /\ rounds[c] < MaxRounds
  /\ ~LeaseValid
  /\ lastToken' = lastToken + 1
  /\ leases' = (Key :> [holder |-> c, token |-> lastToken + 1, expiresAt |-> now + TTL]) @@ leases
  /\ token' = [token EXCEPT ![c] = lastToken + 1]
  /\ grantedUntil' = [grantedUntil EXCEPT ![c] = now + TTL]
  /\ pc' = [pc EXCEPT ![c] = "acquired"]
  /\ UNCHANGED <<now, rounds, highest, value, accepted>>

\* FencedResource.write: accepted iff token >= highest; the client moves on either way.
Write(c) ==
  /\ pc[c] = "acquired"
  /\ IF token[c] >= highest
       THEN /\ highest' = token[c]
            /\ value' = c
            /\ accepted' = Append(accepted, token[c])
       ELSE UNCHANGED <<highest, value, accepted>>
  /\ pc' = [pc EXCEPT ![c] = "wrote"]
  /\ UNCHANGED <<leases, lastToken, now, token, grantedUntil, rounds>>

\* DistributedLock.release: removes the lease only if it still carries the client's token.
Release(c) ==
  /\ pc[c] = "wrote"
  /\ leases' = IF Key \in DOMAIN leases /\ leases[Key].token = token[c]
                 THEN [k \in DOMAIN leases \ {Key} |-> leases[k]]
                 ELSE leases
  /\ pc' = [pc EXCEPT ![c] = "idle"]
  /\ rounds' = [rounds EXCEPT ![c] = rounds[c] + 1]
  /\ UNCHANGED <<lastToken, now, token, grantedUntil, highest, value, accepted>>

Tick ==
  /\ now < MaxTime
  /\ now' = now + 1
  /\ UNCHANGED <<leases, lastToken, pc, token, grantedUntil, rounds, highest, value, accepted>>

\* The legitimate end: every client has finished its rounds (and so is idle).
Finished == \A c \in Clients : rounds[c] = MaxRounds

Done == Finished /\ UNCHANGED vars

Next ==
  \/ \E c \in Clients : Acquire(c) \/ Write(c) \/ Release(c)
  \/ Tick
  \/ Done

Spec == Init /\ [][Next]_vars

----
LeaseRec == [holder : Clients, token : 1..lastToken, expiresAt : 0..(MaxTime + TTL)]

TypeOK ==
  /\ DOMAIN leases \subseteq {Key}
  /\ \A k \in DOMAIN leases : leases[k] \in LeaseRec
  /\ lastToken \in Nat
  /\ now \in 0..MaxTime
  /\ pc \in [Clients -> {"idle", "acquired", "wrote"}]
  /\ token \in [Clients -> 0..lastToken]
  /\ grantedUntil \in [Clients -> 0..(MaxTime + TTL)]
  /\ rounds \in [Clients -> 0..MaxRounds]
  /\ highest \in 0..lastToken
  /\ value \in Clients \cup {NoValue}
  /\ accepted \in Seq(1..lastToken)

InSection(c) == pc[c] \in {"acquired", "wrote"}

\* Mutual exclusion: at most one client is in its critical section on an unexpired lease.
MutualExclusion ==
  \A c1, c2 \in Clients :
    (c1 # c2 /\ InSection(c1) /\ InSection(c2)) =>
      ~(now < grantedUntil[c1] /\ now < grantedUntil[c2])

\* Token monotonicity: of two clients in their sections, the one granted later holds the larger token,
\* and the service's lease always carries the newest token.
FencingTokensIncrease ==
  /\ \A c1, c2 \in Clients :
       (c1 # c2 /\ InSection(c1) /\ InSection(c2) /\ grantedUntil[c1] < grantedUntil[c2])
         => token[c1] < token[c2]
  /\ Key \in DOMAIN leases => leases[Key].token = lastToken

\* Fencing: the resource never accepts a write whose token is below one it accepted earlier.
FencedWritesMonotonic ==
  \A i, j \in 1..Len(accepted) : i < j => accepted[i] <= accepted[j]

\* Action form of token monotonicity: every grant hands out a token larger than any before it.
GrantsStrictlyIncrease ==
  [][\A c \in Clients : (pc[c] = "idle" /\ pc'[c] = "acquired") => token'[c] > lastToken]_vars
====
