----------------------------- MODULE Cache_TTL_NoCAS -----------------------------
\* Platform module: a shared cache (Redis, Memcached) used with plain
\* GET and SET, entries expiring after a TTL, no persistence.
\*
\* Trust statement: assumes single-key GET and SET are atomic and that an expired or
\* evicted key reads as Default. Models no compare-and-set: two clients that GET then
\* SET the same key can lose an update. CacheExpire models TTL expiry, eviction and a
\* restart without persistence alike.
\* Stronger sibling: Cache_CAS (same operators; a SET whose GET is stale fails).
EXTENDS Naturals

CONSTANTS CKeys, CVals, Clients, Default

VARIABLES cache, fresh

CacheVars == <<cache, fresh>>

CacheTypeOK == /\ cache \in [CKeys -> CVals]
               /\ fresh \in [Clients -> [CKeys -> BOOLEAN]]

CacheInit(init) == /\ cache = init
                   /\ fresh = [c \in Clients |-> [k \in CKeys |-> FALSE]]

\* GET k: the client copies cache[k] in the same step.
CacheGet(c, k) == /\ fresh' = [fresh EXCEPT ![c][k] = TRUE]
                  /\ UNCHANGED cache

\* Plain SET always succeeds.
CacheCanSet(c, k) == TRUE

CacheSet(c, k, v) == /\ cache' = [cache EXCEPT ![k] = v]
                     /\ fresh' = [o \in Clients |-> IF o = c THEN fresh[o] ELSE [fresh[o] EXCEPT ![k] = FALSE]]

CacheExpire(k) == /\ cache[k] # Default
                  /\ cache' = [cache EXCEPT ![k] = Default]
                  /\ fresh' = [o \in Clients |-> [fresh[o] EXCEPT ![k] = FALSE]]
=============================================================================
