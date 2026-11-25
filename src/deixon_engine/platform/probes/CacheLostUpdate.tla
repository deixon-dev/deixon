---------------------------- MODULE CacheLostUpdate ----------------------------
\* Probe: two clients increment a cached counter by GET then SET.
\* Cache_TTL_NoCAS admits a lost increment; Cache_CAS excludes it (the late SET fails).
EXTENDS Naturals

CONSTANTS Clients

VARIABLES cache, fresh, pc, seen, committed

Cache == INSTANCE Cache_TTL_NoCAS WITH CKeys <- {"n"}, CVals <- 0..2, Default <- 0

vars == <<cache, fresh, pc, seen, committed>>

TypeOK == /\ Cache!CacheTypeOK
          /\ pc \in [Clients -> {"idle", "got", "done"}]
          /\ seen \in [Clients -> 0..2]
          /\ committed \in 0..2

Init == /\ Cache!CacheInit([k \in {"n"} |-> 0])
        /\ pc = [c \in Clients |-> "idle"]
        /\ seen = [c \in Clients |-> 0]
        /\ committed = 0

Get(c) == /\ pc[c] = "idle"
          /\ Cache!CacheGet(c, "n")
          /\ seen' = [seen EXCEPT ![c] = cache["n"]]
          /\ pc' = [pc EXCEPT ![c] = "got"]
          /\ UNCHANGED committed

Set(c) == /\ pc[c] = "got"
          /\ IF Cache!CacheCanSet(c, "n")
                THEN Cache!CacheSet(c, "n", seen[c] + 1) /\ committed' = committed + 1
                ELSE UNCHANGED <<cache, fresh, committed>>
          /\ pc' = [pc EXCEPT ![c] = "done"]
          /\ UNCHANGED seen

\* @saturation
Done == /\ \A c \in Clients : pc[c] = "done"
        /\ UNCHANGED vars

Next == \/ \E c \in Clients : Get(c) \/ Set(c)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Every successful increment is in the cache.
NoLostIncrement == cache["n"] = committed
=============================================================================
