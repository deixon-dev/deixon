---- MODULE SettingsLoad ----
\* @origin agent
\* Settings.get loads the cache when it is null. Two callers: the scheduler's job and, with the feature, the web
\* pool. Property: the settings are loaded at most once.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t1.Settings.cache
    \* 0 not loaded, 1 loaded
    cache,
    \* @origin agent
    \* @code t1.Settings.loads
    loads,
    pc

\* @origin agent
Threads == {1, 2}

vars == <<cache, loads, pc>>

\* @origin agent
TypeOK == cache \in 0..1 /\ loads \in 0..2 /\ pc \in [Threads -> {"check", "load", "done"}]

\* @origin agent
Init == cache = 0 /\ loads = 0 /\ pc = [t \in Threads |-> "check"]

\* @origin agent
\* @code t1.Settings.get
\* @at src/main/java/t1/Settings.java: if (cache == null) { within Settings.get
Check(t) == pc[t] = "check" /\ pc' = [pc EXCEPT ![t] = IF cache = 0 THEN "load" ELSE "done"] /\ UNCHANGED <<cache, loads>>

\* @origin agent
\* @code t1.Settings.get
\* @at src/main/java/t1/Settings.java: cache = load(); within Settings.get
Load(t) == pc[t] = "load" /\ loads' = loads + 1 /\ cache' = 1 /\ pc' = [pc EXCEPT ![t] = "done"]

\* @origin agent
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E t \in Threads : Check(t) \/ Load(t)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* The settings are loaded at most once.
OnceLoaded == loads <= 1
====
