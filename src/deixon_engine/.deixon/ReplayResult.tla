---------------------------- MODULE ReplayResult ----------------------------
\* @origin agent
\* The replay process (repro.child_main): the main thread and the watchdog thread can both reach
\* finish(), which writes the run's record to one temporary file and moves it into place, then ends
\* the process. The model leaves finish's lock out on purpose. Its counterexample is a schedule in
\* which a thread moves the other thread's record into place, and static confirmation decides
\* whether the code allows it. Today the lock finish takes first, and never releases, rules it out;
\* a change that drops the lock lets it through, and the property blocks.
EXTENDS Integers

VARIABLES
    \* @external pathlib.Path.write_text
    tmp,
    \* @external os.replace
    result,
    \* @ghost
    crossed,
    \* per-thread program counter
    pc

Threads == {"main", "watchdog"}
Writers == Threads \cup {"none"}
vars == <<tmp, result, crossed, pc>>

\* @origin agent
TypeOK == /\ tmp \in Writers
          /\ result \in Writers
          /\ crossed \in BOOLEAN
          /\ pc \in [Threads -> {"write", "replace", "done"}]

\* @origin agent
Init == /\ tmp = "none"
        /\ result = "none"
        /\ crossed = FALSE
        /\ pc = [t \in Threads |-> "write"]

\* @origin agent
\* @code deixon_engine.repro.child_main.finish
\* @at src/deixon_engine/repro.py: tmp.write_text(json.dumps(rec, default=str)) within child_main.finish
WriteTmp(t) == /\ pc[t] = "write"
               /\ tmp' = t
               /\ pc' = [pc EXCEPT ![t] = "replace"]
               /\ UNCHANGED <<result, crossed>>

\* @origin agent
\* @code deixon_engine.repro.child_main.finish
\* @at src/deixon_engine/repro.py: os.replace(tmp, job["result"]) within child_main.finish
Replace(t) == /\ pc[t] = "replace"
              /\ result' = tmp
              /\ crossed' = (crossed \/ tmp # t)
              /\ pc' = [pc EXCEPT ![t] = "done"]
              /\ UNCHANGED tmp

\* @origin agent
\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : WriteTmp(t) \/ Replace(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* @origin agent
\* Each published result is the publishing thread's own record: the main thread never moves the
\* watchdog's hang record into place over a finished run, and the watchdog never moves the main
\* thread's record.
OwnRecordPublished == ~crossed
=============================================================================
