---- MODULE CacheStatsDeadlock ----
\* @origin agent
\* evict takes cacheLock then (in recordEviction) statsLock; the fixed snapshot takes statsLock then cacheLock.
\* Deadlock freedom: a deadlock is the failure.
VARIABLES
    \* @origin agent
    \* @code t3.Cache.cacheLock
    oc,
    \* @origin agent
    \* @code t3.Stats.statsLock
    os,
    pc

vars == <<oc, os, pc>>

\* @origin agent
Init == oc = "none" /\ os = "none" /\ pc = [t \in {"e", "s"} |-> IF t = "e" THEN "eouter" ELSE "souter"]

\* @origin agent
\* @code t3.Cache.evict
\* @at src/main/java/t3/Cache.java: "synchronized (cacheLock) {" within Cache.evict
EOuter == pc["e"] = "eouter" /\ oc = "none" /\ oc' = "e" /\ UNCHANGED os /\ pc' = [pc EXCEPT !["e"] = "einner"]

\* @origin agent
\* @code t3.Stats.recordEviction
\* @at src/main/java/t3/Stats.java: "synchronized (statsLock) {" within Stats.recordEviction
EInner == pc["e"] = "einner" /\ os = "none" /\ oc' = "none" /\ os' = "none" /\ pc' = [pc EXCEPT !["e"] = "done"]

\* @origin agent
\* @code t3.Stats.snapshot
\* @at src/main/java/t3/Stats.java: "synchronized (statsLock) {" within Stats.snapshot
SOuter == pc["s"] = "souter" /\ os = "none" /\ os' = "s" /\ UNCHANGED oc /\ pc' = [pc EXCEPT !["s"] = "sinner"]

\* @origin agent
\* @code t3.Stats.snapshot
\* @at src/main/java/t3/Stats.java: "synchronized (cache.cacheLock) {" within Stats.snapshot
SInner == pc["s"] = "sinner" /\ oc = "none" /\ oc' = "none" /\ os' = "none" /\ pc' = [pc EXCEPT !["s"] = "done"]

\* @origin agent
Done == pc["e"] = "done" /\ pc["s"] = "done" /\ UNCHANGED vars

\* @origin agent
Next == EOuter \/ EInner \/ SOuter \/ SInner \/ Done

\* @origin agent
TypeOK == oc \in {"none", "e", "s"} /\ os \in {"none", "e", "s"}
====
