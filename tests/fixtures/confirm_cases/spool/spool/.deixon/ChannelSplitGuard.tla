---- MODULE ChannelSplitGuard ----
\* @origin agent
\* The lookahead shape (ChannelLookahead): ready() paused INSIDE its expression, after the
\* closing / drain_then_close terms and before len(self.jobs); then read_in()/queue_job()
\* queueing a pipelined job, against a task thread's run_job() deciding to close (drain_then_close, then
\* jobs emptied). Lookahead stands for settings.job_lookahead; the finding needs it > 0.
\* jobs is modelled by its length; pending_out_len is not modelled.
EXTENDS Integers

CONSTANTS
    \* @origin agent
    \* settings.job_lookahead (code default 0)
    Lookahead

\* @origin agent
Main == "main"
\* @origin agent
Wk == "worker"
\* @origin agent
Threads == {Main, Wk}
\* @origin agent
NoOne == "none"

VARIABLES
    \* @origin agent
    \* @code spool.channel.SpoolChannel.jobs_lock
    lock,
    \* @origin agent
    \* @code spool.channel.SpoolChannel.drain_then_close
    drain_then_close,
    \* @origin agent
    \* @code spool.channel.SpoolChannel.jobs
    jobs,
    \* @origin agent
    \* @code spool.channel.SpoolChannel.closing
    closing,
    \* @origin agent
    pc

\* @origin agent
vars == <<lock, drain_then_close, jobs, closing, pc>>

\* @origin agent
TypeOK == /\ lock \in Threads \cup {NoOne}
          /\ drain_then_close \in BOOLEAN
          /\ closing \in BOOLEAN
          /\ jobs \in 0..3
          /\ pc \in [Threads -> {"readstate", "ready", "enqueue", "runcloseflag", "runclosereqs", "done"}]

\* @origin agent
Init == /\ lock = NoOne
        /\ drain_then_close = FALSE
        /\ closing = FALSE
        /\ jobs = 1
        /\ pc = [t \in Threads |-> IF t = Main THEN "readstate" ELSE "runcloseflag"]

\* @origin agent
\* @code spool.channel.SpoolChannel.ready
\* @at spool/channel.py: self.closing within SpoolChannel.ready
\* ready(), first half: the closing / drain_then_close terms.
ReadState(t) == /\ t = Main /\ pc[t] = "readstate"
                /\ pc' = [pc EXCEPT ![t] = IF closing \/ drain_then_close THEN "done" ELSE "ready"]
                /\ UNCHANGED <<lock, drain_then_close, jobs, closing>>

\* @origin agent
\* @code spool.channel.SpoolChannel.ready
\* @at spool/channel.py: or len(self.jobs) > self.settings.job_lookahead within SpoolChannel.ready
\* ready(), second half: the lookahead term (pending_out_len assumed 0).
Ready(t) == /\ t = Main /\ pc[t] = "ready"
               /\ pc' = [pc EXCEPT ![t] = IF jobs > Lookahead THEN "done" ELSE "enqueue"]
               /\ UNCHANGED <<lock, drain_then_close, jobs, closing>>

\* @origin agent
\* @code spool.channel.SpoolChannel.read_in spool.channel.SpoolChannel.queue_job
\* @at spool/channel.py: with self.jobs_lock: within SpoolChannel.queue_job
Enqueue(t) == /\ t = Main /\ pc[t] = "enqueue"
               /\ lock = NoOne
               /\ jobs' = jobs + 1
               /\ pc' = [pc EXCEPT ![t] = "done"]
               /\ UNCHANGED <<lock, drain_then_close, closing>>

\* @origin agent
\* @code spool.channel.SpoolChannel.run_job
\* @at spool/channel.py: with self.jobs_lock: within SpoolChannel.run_job occurrence 2
RunCloseFlag(t) == /\ t = Wk /\ pc[t] = "runcloseflag"
                       /\ lock = NoOne
                       /\ lock' = t
                       /\ drain_then_close' = TRUE
                       /\ pc' = [pc EXCEPT ![t] = "runclosereqs"]
                       /\ UNCHANGED <<jobs, closing>>

\* @origin agent
\* @code spool.channel.SpoolChannel.run_job
\* @at spool/channel.py: self.jobs = [] within SpoolChannel.run_job
RunCloseReqs(t) == /\ t = Wk /\ pc[t] = "runclosereqs"
                       /\ jobs' = 0
                       /\ lock' = NoOne
                       /\ pc' = [pc EXCEPT ![t] = "done"]
                       /\ UNCHANGED <<drain_then_close, closing>>

\* @origin agent
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

\* @origin agent
Next == \/ \E t \in Threads : ReadState(t) \/ Ready(t) \/ Enqueue(t) \/ RunCloseFlag(t) \/ RunCloseReqs(t)
        \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* A channel marked to close holds no queued job whenever jobs_lock is free.
NoJobAfterClose == (lock = NoOne /\ (drain_then_close \/ closing)) => jobs = 0

====
