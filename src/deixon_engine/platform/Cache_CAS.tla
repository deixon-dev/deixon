-------------------------------- MODULE Cache_CAS --------------------------------
\* Platform module: a shared cache used with compare-and-set (WATCH/
\* MULTI, CAS tokens, versioned SET).
\*
\* Trust statement: assumes the cache's compare-and-set is atomic and fails when the key
\* changed since the client's GET. The stronger sibling of Cache_TTL_NoCAS, with the same
\* operators; expiry is modelled the same way, so values can still be lost to a TTL.
EXTENDS Naturals

CONSTANTS CKeys, CVals, Clients, Default

VARIABLES cache, fresh

CacheVars == <<cache, fresh>>

CacheTypeOK == /\ cache \in [CKeys -> CVals]
               /\ fresh \in [Clients -> [CKeys -> BOOLEAN]]

CacheInit(init) == /\ cache = init
                   /\ fresh = [c \in Clients |-> [k \in CKeys |-> FALSE]]

CacheGet(c, k) == /\ fresh' = [fresh EXCEPT ![c][k] = TRUE]
                  /\ UNCHANGED cache

\* The SET succeeds only if nothing changed k since this client's GET.
CacheCanSet(c, k) == fresh[c][k]

CacheSet(c, k, v) == /\ cache' = [cache EXCEPT ![k] = v]
                     /\ fresh' = [o \in Clients |-> IF o = c THEN fresh[o] ELSE [fresh[o] EXCEPT ![k] = FALSE]]

CacheExpire(k) == /\ cache[k] # Default
                  /\ cache' = [cache EXCEPT ![k] = Default]
                  /\ fresh' = [o \in Clients |-> [fresh[o] EXCEPT ![k] = FALSE]]
=============================================================================
