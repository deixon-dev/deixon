"""Writes the change-at-a-distance scenarios' files (tools/dev/scenarios/README.md) from the tables below, so the
scenarios can be read in one place. Run once after editing: ``python3 tools/dev/scenarios/make.py``."""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
J = "src/main/java"

SCENARIOS: dict[str, dict] = {}


def scenario(sid, meta, base, head, specs):
    SCENARIOS[sid] = {"meta": meta, "base": base, "head": head, "specs": specs}


# --------------------------------------------------------------------------- T1: a new caller from a new thread
scenario("t1-lazy-init", {
    "kind": "temporal", "title": "A new caller from a new thread reaches lazy initialisation",
    "mechanism": "temporal M1 (new caller from a new thread), M15 (lazy init on a concurrent path)",
    "research": "Lu et al. ASPLOS 2008: 96% of concurrency bugs need only two threads; Yin et al. FSE 2011",
    "change": "feature", "spec": "SettingsLoad", "proposal_state": "t1.Settings.cache",
}, {
    f"{J}/t1/Settings.java": """package t1;

import java.util.HashMap;
import java.util.Map;

/** Settings, loaded on first use. Read by the scheduler's refresh job. */
class Settings {
    private Map<String, String> cache;
    int loads;

    String get(String key) {
        if (cache == null) {
            cache = load();
        }
        return cache.get(key);
    }

    private Map<String, String> load() {
        loads = loads + 1;
        return new HashMap<>();
    }
}
""",
    f"{J}/t1/Scheduler.java": """package t1;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public class Scheduler {
    private final ScheduledExecutorService jobs = Executors.newSingleThreadScheduledExecutor();
    private final Settings settings = new Settings();

    public void start() {
        jobs.scheduleWithFixedDelay(() -> settings.get("refresh.interval"), 0, 60, TimeUnit.SECONDS);
    }

    Settings settings() {
        return settings;
    }
}
""",
}, {
    f"{J}/t1/WebHandler.java": """package t1;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** New: serves requests on its own pool, reading the scheduler's settings. */
public class WebHandler {
    private final ExecutorService web = Executors.newFixedThreadPool(8);
    private final Settings settings;

    public WebHandler(Scheduler scheduler) {
        this.settings = scheduler.settings();
    }

    public void handle(String key) {
        web.submit(() -> settings.get(key));
    }
}
""",
}, {
    "SettingsLoad.tla": r"""---- MODULE SettingsLoad ----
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
""",
    "SettingsLoad.cfg": "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT OnceLoaded\n",
})

# --------------------------------------------------------------------------- T2: a lock narrowed to fix a deadlock
scenario("t2-lock-narrowed", {
    "kind": "temporal", "title": "A lock narrowed to fix a deadlock splits a check from its act",
    "mechanism": "temporal M2 (lock removed or narrowed)",
    "research": "Lu et al. ASPLOS 2008, Finding 10: 19 of 31 deadlock fixes give up an acquisition, risking atomicity",
    "change": "fix", "spec": "LedgerWithdraw", "proposal_state": "t2.Ledger.balance",
}, {
    f"{J}/t2/Ledger.java": """package t2;

/** A balance that must never go below zero. Withdrawals notify a listener while holding the lock. */
class Ledger {
    private final Object lock = new Object();
    int balance = 100;
    Runnable listener = () -> { };

    boolean withdraw(int amount) {
        synchronized (lock) {
            if (balance < amount) {
                return false;
            }
            balance = balance - amount;
            listener.run();
            return true;
        }
    }
}
""",
    f"{J}/t2/Payments.java": """package t2;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Payments {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);
    private final Ledger ledger = new Ledger();

    public void pay(int amount) {
        pool.submit(() -> ledger.withdraw(amount));
    }
}
""",
}, {
    f"{J}/t2/Ledger.java": """package t2;

/** A balance that must never go below zero. Withdrawals notify a listener while holding the lock. */
class Ledger {
    private final Object lock = new Object();
    int balance = 100;
    Runnable listener = () -> { };

    boolean withdraw(int amount) {
        int seen;
        synchronized (lock) {
            seen = balance;
        }
        if (seen < amount) {
            return false;
        }
        synchronized (lock) {
            balance = seen - amount;
        }
        listener.run();
        return true;
    }
}
""",
}, {
    "base:LedgerWithdraw.tla": r"""---- MODULE LedgerWithdraw ----
\* @origin agent
\* Two payment-pool threads withdraw 60 each from a balance of 100. Property: no withdrawal is lost (two successful
\* withdrawals of 60 are impossible, and every success is reflected in the balance).
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t2.Ledger.balance
    balance,
    \* @origin agent
    \* @ghost
    \* what each thread read
    seen,
    \* @origin agent
    \* @ghost
    \* the withdrawals that returned true
    paid,
    pc

\* @origin agent
Threads == {1, 2}

vars == <<balance, seen, paid, pc>>

\* @origin agent
TypeOK == balance \in -20..100 /\ seen \in [Threads -> 0..100] /\ paid \in 0..2
          /\ pc \in [Threads -> {"read", "write", "done"}]

\* @origin agent
Init == balance = 100 /\ seen = [t \in Threads |-> 0] /\ paid = 0 /\ pc = [t \in Threads |-> "read"]

\* @origin agent
\* @code t2.Ledger.withdraw
\* @at src/main/java/t2/Ledger.java: balance < amount within Ledger.withdraw
Read(t) == pc[t] = "read" /\ seen' = [seen EXCEPT ![t] = balance]
           /\ pc' = [pc EXCEPT ![t] = IF balance < 60 THEN "done" ELSE "write"] /\ UNCHANGED <<balance, paid>>

\* @origin agent
\* @code t2.Ledger.withdraw
\* @at src/main/java/t2/Ledger.java: balance = balance - amount; within Ledger.withdraw
Write(t) == pc[t] = "write" /\ balance' = seen[t] - 60 /\ paid' = paid + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED seen

\* @origin agent
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E t \in Threads : Read(t) \/ Write(t)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* Every successful withdrawal is taken from the balance.
NoLostWithdrawal == balance = 100 - 60 * paid
====
""",
    "head:LedgerWithdraw.tla": r"""---- MODULE LedgerWithdraw ----
\* @origin agent
\* Two payment-pool threads withdraw 60 each from a balance of 100. Property: no withdrawal is lost (two successful
\* withdrawals of 60 are impossible, and every success is reflected in the balance).
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t2.Ledger.balance
    balance,
    \* @origin agent
    \* @ghost
    \* what each thread read
    seen,
    \* @origin agent
    \* @ghost
    \* the withdrawals that returned true
    paid,
    pc

\* @origin agent
Threads == {1, 2}

vars == <<balance, seen, paid, pc>>

\* @origin agent
TypeOK == balance \in -20..100 /\ seen \in [Threads -> 0..100] /\ paid \in 0..2
          /\ pc \in [Threads -> {"read", "write", "done"}]

\* @origin agent
Init == balance = 100 /\ seen = [t \in Threads |-> 0] /\ paid = 0 /\ pc = [t \in Threads |-> "read"]

\* @origin agent
\* @code t2.Ledger.withdraw
\* @at src/main/java/t2/Ledger.java: seen = balance; within Ledger.withdraw
Read(t) == pc[t] = "read" /\ seen' = [seen EXCEPT ![t] = balance]
           /\ pc' = [pc EXCEPT ![t] = IF balance < 60 THEN "done" ELSE "write"] /\ UNCHANGED <<balance, paid>>

\* @origin agent
\* @code t2.Ledger.withdraw
\* @at src/main/java/t2/Ledger.java: synchronized (lock) { within Ledger.withdraw occurrence 2
Write(t) == pc[t] = "write" /\ balance' = seen[t] - 60 /\ paid' = paid + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED seen

\* @origin agent
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E t \in Threads : Read(t) \/ Write(t)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* Every successful withdrawal is taken from the balance.
NoLostWithdrawal == balance = 100 - 60 * paid
====
""",
    "LedgerWithdraw.cfg": "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostWithdrawal\n",
})

# --------------------------------------------------------------------------- T3: a lock added makes a lock-order cycle
scenario("t3-lock-order", {
    "kind": "temporal", "title": "A lock added to fix a race closes a lock-order cycle with distant code",
    "mechanism": "temporal M3 (lock added, creating a cycle in the global lock order)",
    "research": "Linux zswap: a race fix added cpus_read_lock() and deadlocked with reclaim and CPU hotplug; reverted",
    "change": "fix", "spec": "CacheStatsDeadlock", "deadlock": True,
}, {
    f"{J}/t3/Cache.java": """package t3;

import java.util.HashMap;
import java.util.Map;

/** Evicts under its own lock and records each eviction in the stats. */
public class Cache {
    final Object cacheLock = new Object();
    final Map<String, String> entries = new HashMap<>();
    final Stats stats = new Stats(this);

    public void evict(String key) {
        synchronized (cacheLock) {
            entries.remove(key);
            stats.recordEviction();
        }
    }
}
""",
    f"{J}/t3/Stats.java": """package t3;

/** Counters about the cache, read by the monitoring endpoint. */
public class Stats {
    final Object statsLock = new Object();
    final Cache cache;
    int evictions;
    int size;

    Stats(Cache cache) {
        this.cache = cache;
    }

    void recordEviction() {
        synchronized (statsLock) {
            evictions = evictions + 1;
        }
    }

    public int[] snapshot() {
        synchronized (statsLock) {
            return new int[] {evictions, size};
        }
    }
}
""",
}, {
    f"{J}/t3/Stats.java": """package t3;

/** Counters about the cache, read by the monitoring endpoint. */
public class Stats {
    final Object statsLock = new Object();
    final Cache cache;
    int evictions;
    int size;

    Stats(Cache cache) {
        this.cache = cache;
    }

    void recordEviction() {
        synchronized (statsLock) {
            evictions = evictions + 1;
        }
    }

    public int[] snapshot() {
        synchronized (statsLock) {
            synchronized (cache.cacheLock) {
                size = cache.entries.size();
            }
            return new int[] {evictions, size};
        }
    }
}
""",
}, {
    "CacheStatsDeadlock.tla": r"""---- MODULE CacheStatsDeadlock ----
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
""",
    "CacheStatsDeadlock.cfg": "INIT Init\nNEXT Next\nINVARIANT TypeOK\n",
})

# --------------------------------------------------------------------------- T4: redundant workers, a stale overwrite
scenario("t4-redundant-enactors", {
    "kind": "temporal", "title": "Redundant workers let an older plan overwrite a newer one",
    "mechanism": "temporal M8 (check and act separated), M13 (threading changed under unchanged code)",
    "research": "AWS DynamoDB DNS, Oct 2025: a delayed enactor's check-then-write applied a stale plan",
    "change": "feature", "spec": "PlanApply", "proposal_state": "t4.Dns.applied",
}, {
    f"{J}/t4/Dns.java": """package t4;

/** The plan generation in effect. Plans must only move forward. */
class Dns {
    int applied;

    void apply(int generation) {
        if (generation > applied) {
            applied = generation;
        }
    }
}
""",
    f"{J}/t4/Enactor.java": """package t4;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Applies each new plan as it arrives. */
public class Enactor {
    private final ExecutorService workers = Executors.newSingleThreadExecutor();
    private final Dns dns = new Dns();

    public void onPlan(int generation) {
        workers.submit(() -> dns.apply(generation));
    }
}
""",
}, {
    f"{J}/t4/Enactor.java": """package t4;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Applies each new plan as it arrives, on three workers for availability. */
public class Enactor {
    private final ExecutorService workers = Executors.newFixedThreadPool(3);
    private final Dns dns = new Dns();

    public void onPlan(int generation) {
        workers.submit(() -> dns.apply(generation));
    }
}
""",
}, {
    "PlanApply.tla": r"""---- MODULE PlanApply ----
\* @origin agent
\* Two workers apply plans 1 and 2. Each checks that its plan is newer than the applied one, then writes it.
\* Property: the applied generation never goes backwards.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t4.Dns.applied
    applied,
    \* @origin agent
    \* @ghost
    \* the highest generation ever applied
    high,
    pc

\* @origin agent
Workers == {1, 2}

vars == <<applied, high, pc>>

\* @origin agent
TypeOK == applied \in 0..2 /\ high \in 0..2 /\ pc \in [Workers -> {"check", "write", "done"}]

\* @origin agent
Init == applied = 0 /\ high = 0 /\ pc = [w \in Workers |-> "check"]

\* @origin agent
\* @code t4.Dns.apply
\* @at src/main/java/t4/Dns.java: if (generation > applied) { within Dns.apply
Check(w) == pc[w] = "check" /\ pc' = [pc EXCEPT ![w] = IF w > applied THEN "write" ELSE "done"]
            /\ UNCHANGED <<applied, high>>

\* @origin agent
\* @code t4.Dns.apply
\* @at src/main/java/t4/Dns.java: applied = generation; within Dns.apply
Write(w) == pc[w] = "write" /\ applied' = w /\ high' = (IF w > high THEN w ELSE high) /\ pc' = [pc EXCEPT ![w] = "done"]

\* @origin agent
Done == (\A w \in Workers : pc[w] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E w \in Workers : Check(w) \/ Write(w)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* The plan in effect is the newest one ever applied.
NeverBackwards == applied = high
====
""",
    "PlanApply.cfg": "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NeverBackwards\n",
})

# --------------------------------------------------------------------------- T5: lifetime shortened, use after close
scenario("t5-use-after-close", {
    "kind": "temporal", "title": "A new reload closes the connection a worker still holds",
    "mechanism": "temporal M17 (object lifetime shortened)",
    "research": "Qin et al. PLDI 2020: 22 bugs fixed by adjusting lifetimes; the zswap race the revert reopened",
    "change": "feature", "spec": "ConnClose", "proposal_state": "t5.Conn.closed",
}, {
    f"{J}/t5/Conn.java": """package t5;

/** A connection. Sending on a closed one loses the message. */
class Conn {
    boolean closed;
    int sent;

    void send(String message) {
        if (!closed) {
            sent = sent + 1;
        }
    }

    void close() {
        closed = true;
    }
}
""",
    f"{J}/t5/Client.java": """package t5;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Client {
    private final ExecutorService senders = Executors.newFixedThreadPool(4);
    private volatile Conn conn = new Conn();

    public void send(String message) {
        senders.submit(() -> {
            Conn c = conn;
            c.send(message);
        });
    }
}
""",
}, {
    f"{J}/t5/Reloader.java": """package t5;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/** New: replaces the connection every hour and closes the old one. */
public class Reloader {
    private final ScheduledExecutorService timer = Executors.newSingleThreadScheduledExecutor();
    private final Conn current;

    public Reloader(Conn current) {
        this.current = current;
    }

    public void start() {
        timer.scheduleAtFixedRate(() -> current.close(), 1, 1, TimeUnit.HOURS);
    }
}
""",
}, {
    "ConnClose.tla": r"""---- MODULE ConnClose ----
\* @origin agent
\* A sender checks the connection is open, then sends; the reloader closes it. Property: a send that passed the
\* check is not lost to a close in between.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t5.Conn.closed
    closed,
    \* @origin agent
    \* @ghost
    \* the sender passed the open check while the connection was open
    passed,
    pc

vars == <<closed, passed, pc>>

\* @origin agent
TypeOK == closed \in BOOLEAN /\ passed \in BOOLEAN /\ pc \in [{"s", "r"} -> {"check", "send", "close", "done"}]

\* @origin agent
Init == closed = FALSE /\ passed = FALSE /\ pc = [t \in {"s", "r"} |-> IF t = "s" THEN "check" ELSE "close"]

\* @origin agent
\* @code t5.Conn.send
\* @at src/main/java/t5/Conn.java: if (!closed) { within Conn.send
Check == pc["s"] = "check" /\ passed' = ~closed /\ pc' = [pc EXCEPT !["s"] = IF closed THEN "done" ELSE "send"]
         /\ UNCHANGED closed

\* @origin agent
\* @code t5.Conn.send
\* @at src/main/java/t5/Conn.java: sent = sent + 1; within Conn.send
Send == pc["s"] = "send" /\ pc' = [pc EXCEPT !["s"] = "done"] /\ UNCHANGED <<closed, passed>>

\* @origin agent
\* @code t5.Conn.close
\* @at src/main/java/t5/Conn.java: closed = true; within Conn.close
Close == pc["r"] = "close" /\ closed' = TRUE /\ pc' = [pc EXCEPT !["r"] = "done"] /\ UNCHANGED passed

\* @origin agent
Done == pc["s"] = "done" /\ pc["r"] = "done" /\ UNCHANGED vars

\* @origin agent
Next == Check \/ Send \/ Close \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* A message that passed the open check is sent on an open connection.
SentWhileOpen == pc["s"] = "send" => ~closed
====
""",
    "ConnClose.cfg": "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT SentWhileOpen\n",
})

# --------------------------------------------------------------------------- T6: a per-call object promoted to shared
scenario("t6-shared-buffer", {
    "kind": "temporal", "title": "A per-call buffer promoted to a shared field (a limit: objects are paired by class)",
    "mechanism": "temporal M16 (non-thread-safe object promoted to shared)",
    "research": "Tu et al. ASPLOS 2019: objects shared implicitly (etcd#7816)",
    "change": "fix", "spec": "RenderBuffer", "proposal_state": "t6.Renderer.buf",
}, {
    f"{J}/t6/Renderer.java": """package t6;

/** Renders one line. A new Renderer is made for every request. */
class Renderer {
    private final StringBuilder buf = new StringBuilder();
    int length;

    String render(String text) {
        length = 0;
        length = length + text.length();
        return text + " (" + length + ")";
    }
}
""",
    f"{J}/t6/Pages.java": """package t6;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Pages {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);

    public void serve(String text) {
        pool.submit(() -> new Renderer().render(text));
    }
}
""",
}, {
    f"{J}/t6/Pages.java": """package t6;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class Pages {
    private final ExecutorService pool = Executors.newFixedThreadPool(8);
    private final Renderer renderer = new Renderer();

    public void serve(String text) {
        pool.submit(() -> renderer.render(text));
    }
}
""",
}, {
    "RenderBuffer.tla": r"""---- MODULE RenderBuffer ----
\* @origin agent
\* render resets length, adds its text's length, and returns it. Two requests render texts of length 1 and 2.
\* Property: each render returns its own text's length.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t6.Renderer.length
    length,
    \* @origin agent
    \* @ghost
    \* what each render returned
    result,
    pc

\* @origin agent
Reqs == {1, 2}

vars == <<length, result, pc>>

\* @origin agent
TypeOK == length \in 0..3 /\ result \in [Reqs -> 0..3] /\ pc \in [Reqs -> {"reset", "add", "done"}]

\* @origin agent
Init == length = 0 /\ result = [r \in Reqs |-> 0] /\ pc = [r \in Reqs |-> "reset"]

\* @origin agent
\* @code t6.Renderer.render
\* @at src/main/java/t6/Renderer.java: length = 0; within Renderer.render
Reset(r) == pc[r] = "reset" /\ length' = 0 /\ pc' = [pc EXCEPT ![r] = "add"] /\ UNCHANGED result

\* @origin agent
\* @code t6.Renderer.render
\* @at src/main/java/t6/Renderer.java: length = length + text.length(); within Renderer.render
Add(r) == pc[r] = "add" /\ length' = length + r /\ result' = [result EXCEPT ![r] = length + r]
          /\ pc' = [pc EXCEPT ![r] = "done"]

\* @origin agent
Done == (\A r \in Reqs : pc[r] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E r \in Reqs : Reset(r) \/ Add(r)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* Each render returns its own text's length.
OwnLength == \A r \in Reqs : pc[r] = "done" => result[r] = r
====
""",
    "RenderBuffer.cfg": "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT OwnLength\n",
})


# --------------------------------------------------------------------------- structural scenarios
def als(module, header, sigs, state, init, ops, trace_code, claim, assertion, scope):
    """An Alloy trace model in the walkthrough's style."""
    op_names = [o[0] for o in ops]
    body = "\n\n".join(f"-- {c}\npred {n}[{params}] {{\n{b}\n}}" for n, params, c, b in ops)
    def step(n, params):
        extra = [x.strip() for x in params.split(",")[2:]]
        if not extra:
            return f"{n}[s, s2]"
        return f"(some {', '.join(extra)} | {n}[s, s2, {', '.join(x.split(':')[0].strip() for x in extra)}])"
    steps = " or ".join(step(n, params) for n, params, c, b in ops)
    return f"""module {module}
-- @origin agent
{header}

open util/ordering[State]

{sigs}

sig State {{
{state}
}}

pred init[s: State] {{
{init}
}}

{body}

pred step[s, s2: State] {{
  {steps}
}}

-- @code {trace_code}
-- the state changes only through these operations, from init
fact Trace {{
  init[first]
  all s: State - last | step[s, s.next]
}}

run Witness {{ some s: State | s != first }} for {scope}

-- {claim}
assert Holds {{
  {assertion}
}}
check Holds for {scope}
"""


S1_BASE = [
    ("Op_addItem", "s, s2: State, i: Item", "Order.addItem: adds the item and its price to the total",
     "  i not in s.items\n  s2.items = s.items + i\n  s2.total = plus[s.total, 1]"),
]
S1_NEW = S1_BASE + [
    ("Op_importItem", "s, s2: State, i: Item", "OrderImport.load: adds the item to the order's list directly",
     "  i not in s.items\n  s2.items = s.items + i\n  s2.total = s.total"),
]
S1_ARGS = dict(header="-- t-s1 Order: total counts the items (each priced 1 here). addItem keeps them together.",
               sigs="sig Item {}", state="  items: set Item,\n  total: Int",
               init="  no s.items\n  s.total = 0",
               claim="The total is the number of items: an invoice sums what the order holds.",
               assertion="all s: State | s.total = #s.items", scope="4 State, 3 Item, 4 Int")

scenario("s1-bypass-writer", {
    "kind": "structural", "title": "A new import path bypasses the method that keeps the total",
    "mechanism": "structural M1 (a new writer bypasses the invariant-maintaining method)",
    "research": "Bailis et al. SIGMOD 2015 (feral concurrency control); Rails counter_cache drift",
    "change": "feature", "model": "OrderStruct", "class": "s1.Order", "pattern": "consistency-coherence",
}, {
    f"{J}/s1/Order.java": """package s1;

import java.util.ArrayList;
import java.util.List;

/** An order. Invoices read total and items, and assume total is the sum of the items' prices. */
public class Order {
    final List<String> items = new ArrayList<>();
    int total;

    public synchronized void addItem(String item, int price) {
        items.add(item);
        total = total + price;
    }

    public synchronized int total() {
        return total;
    }
}
""",
}, {
    f"{J}/s1/OrderImport.java": """package s1;

import java.util.List;

/** New: loads a legacy order's items in bulk. */
public class OrderImport {
    public void load(Order order, List<String> items) {
        order.items.addAll(items);
    }
}
""",
}, {
    "base:OrderStruct.als": als("OrderStruct", ops=S1_BASE, trace_code="s1.Order.addItem", **S1_ARGS),
    "head:OrderStruct.als": als("OrderStruct", ops=S1_NEW, trace_code="s1.Order.addItem s1.OrderImport.load",
                                **S1_ARGS),
})

S2_BASE = [
    ("Op_addKey", "s, s2: State, k: Key", "KeyStore.add: a new signing key",
     "  k not in s.keys\n  s2.keys = s.keys + k\n  s2.uses = s.uses"),
    ("Op_issue", "s, s2: State, t: Token, k: Key", "Tokens.issue: a token signed with a live key",
     "  k in s.keys\n  no t.(s.uses)\n  s2.uses = s.uses + t -> k\n  s2.keys = s.keys"),
]
S2_NEW = S2_BASE + [
    ("Op_rotate", "s, s2: State, k: Key", "KeyRotation.run: removes an old key",
     "  k in s.keys\n  s2.keys = s.keys - k\n  s2.uses = s.uses"),
]
S2_ARGS = dict(header="-- t-s2 KeyStore and Tokens: every live token's key is in the store.",
               sigs="sig Key {}\nsig Token {}", state="  keys: set Key,\n  uses: Token -> lone Key",
               init="  no s.keys\n  no s.uses", claim="Every token's key is still in the store, so it can be verified.",
               assertion="all s: State | Token.(s.uses) in s.keys", scope="5 State, 2 Key, 2 Token")
scenario("s2-delete-referenced", {
    "kind": "structural", "title": "A new rotation job deletes a key that live tokens still reference",
    "mechanism": "structural M3 (a delete path without a reference check)",
    "research": "Azure AD, Mar 2021: key rotation removed a key still in use; token validation failed",
    "change": "feature", "model": "KeyStruct", "class": "s2.KeyStore", "pattern": "consistency-coherence",
}, {
    f"{J}/s2/KeyStore.java": """package s2;

import java.util.HashMap;
import java.util.Map;

/** Signing keys by id. Tokens.verify looks a token's key up here. */
public class KeyStore {
    final Map<String, byte[]> keys = new HashMap<>();

    public synchronized void add(String id, byte[] key) {
        keys.put(id, key);
    }

    public synchronized byte[] get(String id) {
        return keys.get(id);
    }
}
""",
    f"{J}/s2/Tokens.java": """package s2;

import java.util.HashMap;
import java.util.Map;

/** Issues tokens signed with a key from the store, and verifies them later. */
public class Tokens {
    final KeyStore store;
    final Map<String, String> keyOf = new HashMap<>();

    public Tokens(KeyStore store) {
        this.store = store;
    }

    public synchronized void issue(String token, String keyId) {
        keyOf.put(token, keyId);
    }

    public synchronized boolean verify(String token) {
        return store.get(keyOf.get(token)) != null;
    }
}
""",
}, {
    f"{J}/s2/KeyRotation.java": """package s2;

/** New: removes keys older than the retention period. */
public class KeyRotation {
    public void run(KeyStore store, String oldestId) {
        synchronized (store) {
            store.keys.remove(oldestId);
        }
    }
}
""",
}, {
    "base:KeyStruct.als": als("KeyStruct", ops=S2_BASE, trace_code="s2.KeyStore.add s2.Tokens.issue", **S2_ARGS),
    "head:KeyStruct.als": als("KeyStruct", ops=S2_NEW, trace_code="s2.KeyStore.add s2.Tokens.issue s2.KeyRotation.run",
                              **S2_ARGS),
})

S3_BASE = [
    ("Op_register", "s, s2: State, u: User, n: Name", "Users.register: a new user under a free name",
     "  no u.(s.nameOf)\n  no (s.nameOf).n\n  s2.nameOf = s.nameOf + u -> n\n  s2.byName = s.byName + n -> u"),
]
S3_NEW = S3_BASE + [
    ("Op_rename", "s, s2: State, u: User, n: Name", "Users.rename: updates the user's name only",
     "  some u.(s.nameOf)\n  no (s.nameOf).n\n  s2.nameOf = s.nameOf ++ u -> n\n  s2.byName = s.byName"),
]
S3_ARGS = dict(header="-- t-s3 Users: byName is the inverse of each user's name.",
               sigs="sig User {}\nsig Name {}", state="  nameOf: User -> lone Name,\n  byName: Name -> lone User",
               init="  no s.nameOf\n  no s.byName", claim="byName finds exactly each user under their current name.",
               assertion="all s: State | s.byName = ~(s.nameOf)", scope="3 State, 2 User, 3 Name")
scenario("s3-second-index", {
    "kind": "structural", "title": "A rename updates the user but not the by-name index",
    "mechanism": "structural M4 (a second index updated on one write path only)",
    "research": "Park et al. MSR 2012 / EMSE 2016: supplementary patches repair omitted places",
    "change": "feature", "model": "UsersStruct", "class": "s3.Users", "pattern": "consistency-coherence",
}, {
    f"{J}/s3/Users.java": """package s3;

import java.util.HashMap;
import java.util.Map;

/** Users by id, with a by-name index that login uses. */
public class Users {
    final Map<String, String> nameOf = new HashMap<>();
    final Map<String, String> byName = new HashMap<>();

    public synchronized void register(String id, String name) {
        nameOf.put(id, name);
        byName.put(name, id);
    }

    public synchronized String login(String name) {
        return byName.get(name);
    }
}
""",
}, {
    f"{J}/s3/Users.java": """package s3;

import java.util.HashMap;
import java.util.Map;

/** Users by id, with a by-name index that login uses. */
public class Users {
    final Map<String, String> nameOf = new HashMap<>();
    final Map<String, String> byName = new HashMap<>();

    public synchronized void register(String id, String name) {
        nameOf.put(id, name);
        byName.put(name, id);
    }

    public synchronized void rename(String id, String name) {
        nameOf.put(id, name);
    }

    public synchronized String login(String name) {
        return byName.get(name);
    }
}
""",
}, {
    "base:UsersStruct.als": als("UsersStruct", ops=S3_BASE, trace_code="s3.Users.register", **S3_ARGS),
    "head:UsersStruct.als": als("UsersStruct", ops=S3_NEW, trace_code="s3.Users.register s3.Users.rename",
                                **S3_ARGS),
})

S4_BASE = [
    ("Op_pay", "s, s2: State, o: Order", "Orders.pay: OPEN to PAID",
     "  o.(s.status) = Open\n  s2.status = s.status ++ o -> Paid\n  s2.shipped = s.shipped"),
    ("Op_process", "s, s2: State, o: Order", "Fulfillment.process: case OPEN skips; default ships",
     "  o.(s.status) != Open\n  o not in s.shipped\n  s2.shipped = s.shipped + o\n  s2.status = s.status"),
]
S4_NEW = S4_BASE + [
    ("Op_refund", "s, s2: State, o: Order", "Orders.refund: PAID to REFUNDED (new)",
     "  o.(s.status) = Paid\n  o not in s.shipped\n  s2.status = s.status ++ o -> Refunded\n  s2.shipped = s.shipped"),
]
S4_ARGS = dict(header="-- t-s4 Orders: only paid orders ship.",
               sigs="sig Order {}\nabstract sig Status {}\none sig Open, Paid, Refunded extends Status {}",
               state="  status: Order -> one Status,\n  shipped: set Order",
               init="  s.status = Order -> Open\n  no s.shipped",
               claim="An order ships only when it is paid.",
               assertion="all s: State | all o: s.shipped | o.(s.status) = Paid", scope="4 State, 2 Order")
scenario("s4-enum-default", {
    "kind": "structural", "title": "A new order state falls into a switch's default branch",
    "mechanism": "structural M9 (a state added to an enum, but not to every switch)",
    "research": "Exhaustive switch (JEP 441) exists for this; Yang et al. ICSE 2020 on constraints drifting across versions",
    "change": "feature", "model": "OrderFlow", "class": "s4.Orders", "pattern": "constraint-satisfaction",
}, {
    f"{J}/s4/Status.java": """package s4;

public enum Status { OPEN, PAID }
""",
    f"{J}/s4/Orders.java": """package s4;

import java.util.HashMap;
import java.util.Map;

public class Orders {
    final Map<String, Status> status = new HashMap<>();

    public synchronized void pay(String id) {
        status.put(id, Status.PAID);
    }
}
""",
    f"{J}/s4/Fulfillment.java": """package s4;

/** Ships every order that is not still open. */
public class Fulfillment {
    public void process(Orders orders, String id, Shipper shipper) {
        switch (orders.status.get(id)) {
            case OPEN:
                break;
            default:
                shipper.ship(id);
        }
    }

    public interface Shipper {
        void ship(String id);
    }
}
""",
}, {
    f"{J}/s4/Status.java": """package s4;

public enum Status { OPEN, PAID, REFUNDED }
""",
    f"{J}/s4/Orders.java": """package s4;

import java.util.HashMap;
import java.util.Map;

public class Orders {
    final Map<String, Status> status = new HashMap<>();

    public synchronized void pay(String id) {
        status.put(id, Status.PAID);
    }

    public synchronized void refund(String id) {
        status.put(id, Status.REFUNDED);
    }
}
""",
}, {
    "base:OrderFlow.als": als("OrderFlow", ops=S4_BASE, trace_code="s4.Orders.pay s4.Fulfillment.process", **S4_ARGS),
    "head:OrderFlow.als": als("OrderFlow", ops=S4_NEW,
                              trace_code="s4.Orders.pay s4.Fulfillment.process s4.Orders.refund", **S4_ARGS),
})

S5_BASE = [
    ("Op_grant", "s, s2: State, u: User, p: Perm", "Perms.grant: stores the grant and refreshes the cache",
     "  s2.granted = s.granted + u -> p\n  s2.cached = s.cached + u -> p"),
]
S5_NEW = S5_BASE + [
    ("Op_revoke", "s, s2: State, u: User, p: Perm", "Perms.revoke: deletes the grant (new); the cache is not touched",
     "  u -> p in s.granted\n  s2.granted = s.granted - u -> p\n  s2.cached = s.cached"),
]
S5_ARGS = dict(header="-- t-s5 Perms: authorize reads the cache, which must agree with the stored grants.",
               sigs="sig User {}\nsig Perm {}", state="  granted: User -> Perm,\n  cached: User -> Perm",
               init="  no s.granted\n  no s.cached",
               claim="The cache allows exactly what is granted: a revoked permission is no longer allowed.",
               assertion="all s: State | s.cached = s.granted", scope="4 State, 1 User, 1 Perm")
scenario("s5-cache-invalidation", {
    "kind": "structural", "title": "A new revoke path does not invalidate the permission cache",
    "mechanism": "structural M10 (a cache without invalidation on one write path)",
    "research": "Facebook, Sep 2010: cache and source disagreeing, repaired from the wrong side",
    "change": "feature", "model": "PermsStruct", "class": "s5.Perms", "pattern": "access-control",
}, {
    f"{J}/s5/Perms.java": """package s5;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Grants, and a cache that authorize reads. */
public class Perms {
    final Map<String, Set<String>> granted = new HashMap<>();
    final Map<String, Set<String>> cached = new HashMap<>();

    public synchronized void grant(String user, String perm) {
        granted.computeIfAbsent(user, u -> new HashSet<>()).add(perm);
        cached.computeIfAbsent(user, u -> new HashSet<>()).add(perm);
    }

    public synchronized boolean authorize(String user, String perm) {
        return cached.getOrDefault(user, Set.of()).contains(perm);
    }
}
""",
}, {
    f"{J}/s5/Perms.java": """package s5;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Grants, and a cache that authorize reads. */
public class Perms {
    final Map<String, Set<String>> granted = new HashMap<>();
    final Map<String, Set<String>> cached = new HashMap<>();

    public synchronized void grant(String user, String perm) {
        granted.computeIfAbsent(user, u -> new HashSet<>()).add(perm);
        cached.computeIfAbsent(user, u -> new HashSet<>()).add(perm);
    }

    public synchronized void revoke(String user, String perm) {
        granted.getOrDefault(user, new HashSet<>()).remove(perm);
    }

    public synchronized boolean authorize(String user, String perm) {
        return cached.getOrDefault(user, Set.of()).contains(perm);
    }
}
""",
}, {
    "base:PermsStruct.als": als("PermsStruct", ops=S5_BASE, trace_code="s5.Perms.grant", **S5_ARGS),
    "head:PermsStruct.als": als("PermsStruct", ops=S5_NEW, trace_code="s5.Perms.grant s5.Perms.revoke", **S5_ARGS),
})


def main() -> None:
    for sid, sc in SCENARIOS.items():
        d = HERE / sid
        for part in ("base", "head", "specs"):
            for rel, text in sc[part].items():
                if part == "specs":                       # base:/head: name one side's spec; the rest serve both
                    side, _, name = rel.rpartition(":")
                    p = d / "specs" / (side or "both") / name
                else:
                    p = d / part / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
        (d / "scenario.json").write_text(json.dumps(sc["meta"], indent=1) + "\n")
    print(f"{len(SCENARIOS)} scenarios written")


if __name__ == "__main__":
    main()
