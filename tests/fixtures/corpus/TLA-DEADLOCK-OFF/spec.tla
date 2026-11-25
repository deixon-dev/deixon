---- MODULE spec ----
(* Raft Consensus Protocol - BUG1: Missing ElectionTimeout action *)
(* BUG: Followers never become candidates - no election trigger *)
(* The safety invariants all hold -- no state ever changes, so nothing can
   break them. The defect is liveness: no election is ever started. *)

EXTENDS Naturals, FiniteSets, Sequences

Nil == "nil"

Min(a, b) == IF a <= b THEN a ELSE b
MinSet(S) == CHOOSE x \in S : \A y \in S : x <= y
Max(a, b) == IF a >= b THEN a ELSE b
MaxSet(S) == CHOOSE x \in S : \A y \in S : x >= y

(* Constants *)
CONSTANT Servers
CONSTANT MaxLogSize
CONSTANT ELECTION_TIMEOUT_MIN
CONSTANT ELECTION_TIMEOUT_MAX
CONSTANT HEARTBEAT_INTERVAL
CONSTANT MaxTime

ASSUME MaxLogSize \geq 1
ASSUME ELECTION_TIMEOUT_MIN < ELECTION_TIMEOUT_MAX
ASSUME HEARTBEAT_INTERVAL < ELECTION_TIMEOUT_MIN
ASSUME MaxTime > 0

(* Time-based randomization *)
RandomElectionTimeout == ELECTION_TIMEOUT_MIN + (CHOOSE r \in 0..(ELECTION_TIMEOUT_MAX - ELECTION_TIMEOUT_MIN) : TRUE)

(* State variables *)
VARIABLE currentTerm    \* Logical clock
VARIABLE votedFor       \* Vote record per server
VARIABLE log            \* Log entries per server
VARIABLE state          \* Follower/Candidate/Leader per server
VARIABLE commitIndex    \* Highest committed index per server
VARIABLE lastApplied    \* Highest applied index per server
VARIABLE nextIndex      \* Next index to send per follower per leader
VARIABLE matchIndex     \* Highest replicated index per follower per leader
VARIABLE electionAlarm  \* Election timeout alarm per server
VARIABLE heartbeatAlarm \* Heartbeat timer per server
VARIABLE messages       \* Set of pending RPC messages
VARIABLE votesReceived  \* Votes received per candidate per term
VARIABLE time           \* Logical clock for time-based actions

vars == << currentTerm, votedFor, log, state, commitIndex, lastApplied,
           nextIndex, matchIndex, electionAlarm, heartbeatAlarm, messages,
           votesReceived, time >>

(* ===== Type definitions ===== *)

Quorum == {Q \in SUBSET Servers : Cardinality(Q) * 2 > Cardinality(Servers)}

LastLogIndex(srv) == Len(log[srv])
LastLogTerm(srv) == IF LastLogIndex(srv) = 0 THEN 0 ELSE log[srv][LastLogIndex(srv)].term

(* ===== Initial state ===== *)

Init ==
    /\ currentTerm = [s \in Servers |-> 0]
    /\ votedFor = [s \in Servers |-> Nil]
    /\ votesReceived = [s \in Servers |-> {}]
    /\ log = [s \in Servers |-> <<>>]
    /\ state = [s \in Servers |-> "follower"]
    /\ commitIndex = [s \in Servers |-> 0]
    /\ lastApplied = [s \in Servers |-> 0]
    /\ nextIndex = [s \in Servers |-> [t \in Servers |-> 1]]
    /\ matchIndex = [s \in Servers |-> [t \in Servers |-> 0]]
    /\ electionAlarm = [s \in Servers |-> RandomElectionTimeout]
    /\ heartbeatAlarm = [s \in Servers |-> HEARTBEAT_INTERVAL]
    /\ messages = {}
    /\ time = 0

(* Type invariant: the domain of every variable *)
TypeOK ==
    LET Entry == [term : Nat, command : 1..10]
        AppendEntriesMsg == [type : {"AppendEntries"}, from : Servers, to : Servers, term : Nat, prevLogIndex : Nat, prevLogTerm : Nat, entries : Seq(Entry), leaderCommit : Nat]
        RequestVoteMsg == [type : {"RequestVote"}, from : Servers, to : Servers, term : Nat, lastLogIndex : Nat, lastLogTerm : Nat]
        RequestVoteReplyMsg == [type : {"RequestVoteReply"}, from : Servers, to : Servers, term : Nat, voteGranted : BOOLEAN]
        AppendEntriesReplyMsg == [type : {"AppendEntriesReply"}, from : Servers, to : Servers, term : Nat, success : BOOLEAN, lastIndex : Nat]
    IN  /\ currentTerm \in [Servers -> Nat]
        /\ votedFor \in [Servers -> Servers \cup {Nil}]
        /\ log \in [Servers -> Seq(Entry)]
        /\ state \in [Servers -> {"follower", "candidate", "leader"}]
        /\ commitIndex \in [Servers -> Nat]
        /\ lastApplied \in [Servers -> Nat]
        /\ nextIndex \in [Servers -> [Servers -> Nat]]
        /\ matchIndex \in [Servers -> [Servers -> Nat]]
        /\ electionAlarm \in [Servers -> Nat]
        /\ heartbeatAlarm \in [Servers -> Nat]
        /\ messages \subseteq (AppendEntriesMsg \cup RequestVoteMsg \cup RequestVoteReplyMsg \cup AppendEntriesReplyMsg)
        /\ votesReceived \in [Servers -> SUBSET Servers]
        /\ time \in 0..MaxTime

(* ===== Invariants ===== *)

ElectionSafety ==
    \A t \in 0..MaxTime :
        Cardinality({s \in Servers : state[s] = "leader" /\ currentTerm[s] = t}) <= 1

LogMatching ==
    \A s1, s2 \in Servers :
        \A i \in 1..Min(LastLogIndex(s1), LastLogIndex(s2)) :
            (log[s1][i].term = log[s2][i].term) =>
                \A j \in 1..i : log[s1][j] = log[s2][j]

StateMachineSafety ==
    \A s \in Servers : lastApplied[s] <= commitIndex[s]

(* ===== Temporal actions ===== *)

\* Advance time
TickTime ==
    /\ time < MaxTime
    /\ time' = time + 1
    /\ UNCHANGED << currentTerm, votedFor, log, state, commitIndex, lastApplied,
                   nextIndex, matchIndex, electionAlarm, heartbeatAlarm, messages,
                   votesReceived >>

\* BUG1: ElectionTimeout action is MISSING
\* This means followers never become candidates when their timeout expires
\* The spec has no way to trigger elections, causing deadlock

\* Heartbeat timer action (periodic, leader-only)
HeartbeatTimeout(srv) ==
    /\ state[srv] = "leader"
    /\ heartbeatAlarm[srv] <= time
    /\ heartbeatAlarm' = [heartbeatAlarm EXCEPT ![srv] = time + HEARTBEAT_INTERVAL]
    /\ messages' = messages \cup {
        [type |-> "AppendEntries",
         from |-> srv,
         to |-> t,
         term |-> currentTerm[srv],
         prevLogIndex |-> nextIndex[srv][t] - 1,
         prevLogTerm |-> IF nextIndex[srv][t] = 1 THEN 0
                         ELSE log[srv][nextIndex[srv][t] - 1].term,
         entries |-> SubSeq(log[srv], nextIndex[srv][t], Len(log[srv])),
         leaderCommit |-> commitIndex[srv]]
        : t \in Servers \ {srv}
     }
    /\ UNCHANGED << currentTerm, votedFor, log, state, commitIndex, lastApplied,
                   nextIndex, matchIndex, electionAlarm, votesReceived, time >>

BecomeLeader(srv) ==
    /\ state[srv] = "candidate"
    /\ Cardinality(votesReceived[srv]) * 2 > Cardinality(Servers)
    /\ state' = [state EXCEPT ![srv] = "leader"]
    /\ nextIndex' = [nextIndex EXCEPT ![srv] = [t \in Servers |-> LastLogIndex(srv) + 1]]
    /\ matchIndex' = [matchIndex EXCEPT ![srv] = [t \in Servers |-> 0]]
    /\ votesReceived' = [votesReceived EXCEPT ![srv] = {}]
    /\ heartbeatAlarm' = [heartbeatAlarm EXCEPT ![srv] = time + HEARTBEAT_INTERVAL]
    /\ messages' = messages \cup {
        [type |-> "AppendEntries",
         from |-> srv,
         to |-> t,
         term |-> currentTerm[srv],
         prevLogIndex |-> 0,
         prevLogTerm |-> 0,
         entries |-> <<>>,
         leaderCommit |-> commitIndex[srv]]
        : t \in Servers \ {srv}
     }
    /\ UNCHANGED << currentTerm, votedFor, log, commitIndex, lastApplied, electionAlarm, time >>

(* ===== Leader operations ===== *)

AppendLogEntry(srv, cmd) ==
    /\ state[srv] = "leader"
    /\ Len(log[srv]) < MaxLogSize
    /\ log' = [log EXCEPT ![srv] = Append(@, [term |-> currentTerm[srv], command |-> cmd])]
    /\ messages' = messages \cup {
        [type |-> "AppendEntries",
         from |-> srv,
         to |-> t,
         term |-> currentTerm[srv],
         prevLogIndex |-> nextIndex[srv][t] - 1,
         prevLogTerm |-> IF nextIndex[srv][t] = 1 THEN 0
                         ELSE log'[srv][nextIndex[srv][t] - 1].term,
         entries |-> SubSeq(log'[srv], nextIndex[srv][t], Len(log'[srv])),
         leaderCommit |-> commitIndex[srv]]
        : t \in Servers \ {srv}
     }
    /\ UNCHANGED << currentTerm, votedFor, state, commitIndex, lastApplied, nextIndex,
                   matchIndex, electionAlarm, heartbeatAlarm, votesReceived, time >>

AdvanceCommitIndex(srv) ==
    /\ state[srv] = "leader"
    /\ \E idx \in commitIndex[srv] + 1..LastLogIndex(srv) :
        /\ log[srv][idx].term = currentTerm[srv]
        /\ Cardinality({t \in Servers : matchIndex[srv][t] >= idx}) * 2 > Cardinality(Servers)
        /\ commitIndex' = [commitIndex EXCEPT ![srv] = idx]
    /\ UNCHANGED << currentTerm, votedFor, log, state, lastApplied, nextIndex, matchIndex,
                   electionAlarm, heartbeatAlarm, messages, votesReceived, time >>

ApplyEntries(srv) ==
    /\ lastApplied[srv] < commitIndex[srv]
    /\ lastApplied' = [lastApplied EXCEPT ![srv] = lastApplied[srv] + 1]
    /\ UNCHANGED << currentTerm, votedFor, log, state, commitIndex, nextIndex, matchIndex,
                   electionAlarm, heartbeatAlarm, messages, votesReceived, time >>

(* ===== Follower/Candidate transitions ===== *)

BecomeFollower(srv, newTerm) ==
    /\ currentTerm' = [currentTerm EXCEPT ![srv] = newTerm]
    /\ state' = [state EXCEPT ![srv] = "follower"]
    /\ votedFor' = [votedFor EXCEPT ![srv] = Nil]
    /\ votesReceived' = [votesReceived EXCEPT ![srv] = {}]
    /\ electionAlarm' = [electionAlarm EXCEPT ![srv] = time + RandomElectionTimeout]
    /\ UNCHANGED << log, commitIndex, lastApplied, nextIndex, matchIndex, heartbeatAlarm, messages, time >>

(* ===== RPC handlers ===== *)

HandleRequestVote(msg) ==
    /\ msg.type = "RequestVote"
    /\ msg.to \in Servers
    /\ IF msg.term > currentTerm[msg.to]
       THEN BecomeFollower(msg.to, msg.term)
            /\ LET grantVote == (votedFor[msg.to] = Nil \/ votedFor[msg.to] = msg.from)
                            /\ (msg.lastLogTerm > LastLogTerm(msg.to)
                                \/ (msg.lastLogTerm = LastLogTerm(msg.to) /\ msg.lastLogIndex >= LastLogIndex(msg.to)))
               IN /\ IF grantVote THEN votedFor' = [votedFor EXCEPT ![msg.to] = msg.from]
                      ELSE UNCHANGED votedFor
                  /\ messages' = (messages \ {msg}) \cup {
                       [type |-> "RequestVoteReply",
                        from |-> msg.to,
                        to |-> msg.from,
                        term |-> currentTerm'[msg.to],
                        voteGranted |-> grantVote]
                     }
       ELSE IF msg.term = currentTerm[msg.to]
            THEN LET grantVote == (votedFor[msg.to] = Nil \/ votedFor[msg.to] = msg.from)
                              /\ (msg.lastLogTerm > LastLogTerm(msg.to)
                                  \/ (msg.lastLogTerm = LastLogTerm(msg.to) /\ msg.lastLogIndex >= LastLogIndex(msg.to)))
                 IN /\ IF grantVote THEN votedFor' = [votedFor EXCEPT ![msg.to] = msg.from]
                        ELSE UNCHANGED votedFor
                    /\ messages' = (messages \ {msg}) \cup {
                         [type |-> "RequestVoteReply",
                          from |-> msg.to,
                          to |-> msg.from,
                          term |-> currentTerm[msg.to],
                          voteGranted |-> grantVote]
                       }
                    /\ UNCHANGED << currentTerm, log, state, commitIndex, lastApplied, nextIndex,
                                   matchIndex, electionAlarm, heartbeatAlarm, votesReceived, time >>
            ELSE messages' = (messages \ {msg}) \cup {
                  [type |-> "RequestVoteReply",
                   from |-> msg.to,
                   to |-> msg.from,
                   term |-> currentTerm[msg.to],
                   voteGranted |-> FALSE]
                }
                 /\ UNCHANGED << currentTerm, votedFor, log, state, commitIndex, lastApplied,
                               nextIndex, matchIndex, electionAlarm, heartbeatAlarm, votesReceived, time >>

HandleRequestVoteReply(reply) ==
    /\ reply.type = "RequestVoteReply"
    /\ reply.to \in Servers
    /\ IF reply.voteGranted THEN
         /\ votesReceived' = [votesReceived EXCEPT ![reply.to] =
              votesReceived[reply.to] \cup {reply.from}]
       ELSE UNCHANGED votesReceived
    /\ messages' = messages \ {reply}
    /\ UNCHANGED << currentTerm, votedFor, log, state, commitIndex, lastApplied,
                   nextIndex, matchIndex, electionAlarm, heartbeatAlarm, time >>

HandleAppendEntries(msg) ==
    /\ msg.type = "AppendEntries"
    /\ msg.to \in Servers
    /\ IF msg.term > currentTerm[msg.to]
       THEN BecomeFollower(msg.to, msg.term)
            /\ LET prevLogOk == msg.prevLogIndex = 0 \/
                            (msg.prevLogIndex <= LastLogIndex(msg.to) /\
                             log[msg.to][msg.prevLogIndex].term = msg.prevLogTerm)
               IN /\ IF prevLogOk
                     THEN /\ log' = [log EXCEPT ![msg.to] =
                                      Append(SubSeq(log[msg.to], 1, msg.prevLogIndex), msg.entries)]
                          /\ commitIndex' = [commitIndex EXCEPT ![msg.to] =
                                             Min(msg.leaderCommit, LastLogIndex(log'[msg.to]))]
                     ELSE /\ UNCHANGED << log, commitIndex >>
                  /\ messages' = (messages \ {msg}) \cup {
                       [type |-> "AppendEntriesReply",
                        from |-> msg.to,
                        to |-> msg.from,
                        term |-> currentTerm'[msg.to],
                        success |-> prevLogOk,
                        lastIndex |-> LastLogIndex(log'[msg.to])]
                     }
                  /\ UNCHANGED << votedFor, state, lastApplied, nextIndex, matchIndex, heartbeatAlarm, time >>
       ELSE IF msg.term = currentTerm[msg.to]
            THEN /\ IF state[msg.to] = "candidate"
                    THEN state' = [state EXCEPT ![msg.to] = "follower"]
                    ELSE UNCHANGED state
                 /\ electionAlarm' = [electionAlarm EXCEPT ![msg.to] = time + RandomElectionTimeout]
                 /\ LET prevLogOk == msg.prevLogIndex = 0 \/
                             (msg.prevLogIndex <= LastLogIndex(msg.to) /\
                              log[msg.to][msg.prevLogIndex].term = msg.prevLogTerm)
                    IN /\ IF prevLogOk
                          THEN /\ log' = [log EXCEPT ![msg.to] =
                                           Append(SubSeq(log[msg.to], 1, msg.prevLogIndex), msg.entries)]
                               /\ commitIndex' = [commitIndex EXCEPT ![msg.to] =
                                                  Min(msg.leaderCommit, LastLogIndex(log'[msg.to]))]
                          ELSE /\ UNCHANGED << log, commitIndex >>
                       /\ messages' = (messages \ {msg}) \cup {
                            [type |-> "AppendEntriesReply",
                             from |-> msg.to,
                             to |-> msg.from,
                             term |-> currentTerm[msg.to],
                             success |-> prevLogOk,
                             lastIndex |-> LastLogIndex(log'[msg.to])]
                          }
                       /\ UNCHANGED << currentTerm, votedFor, lastApplied, nextIndex, matchIndex,
                                      heartbeatAlarm, votesReceived, time >>
            ELSE messages' = (messages \ {msg}) \cup {
                  [type |-> "AppendEntriesReply",
                   from |-> msg.to,
                   to |-> msg.from,
                   term |-> currentTerm[msg.to],
                   success |-> FALSE,
                   lastIndex |-> LastLogIndex(log[msg.to])]
                }
                 /\ UNCHANGED << currentTerm, votedFor, log, state, commitIndex, lastApplied,
                               nextIndex, matchIndex, electionAlarm, votesReceived, time >>

HandleAppendEntriesReply(reply) ==
    /\ reply.type = "AppendEntriesReply"
    /\ reply.to \in Servers
    /\ state[reply.to] = "leader"
    /\ IF reply.success THEN
         /\ matchIndex' = [matchIndex EXCEPT ![reply.to][reply.from] = reply.lastIndex]
         /\ nextIndex' = [nextIndex EXCEPT ![reply.to][reply.from] = reply.lastIndex + 1]
       ELSE
         /\ nextIndex' = [nextIndex EXCEPT ![reply.to][reply.from] =
              Max(1, nextIndex[reply.to][reply.from] - 1)]
         /\ UNCHANGED matchIndex
    /\ messages' = messages \ {reply}
    /\ UNCHANGED << currentTerm, votedFor, log, state, commitIndex, lastApplied,
                   electionAlarm, heartbeatAlarm, votesReceived, time >>

(* ===== Next action ===== *)

Next ==
    \/ TickTime
    \* ElectionTimeout action REMOVED - THIS IS THE BUG
    \/ \E srv \in Servers : HeartbeatTimeout(srv)
    \/ \E srv \in Servers : BecomeLeader(srv)
    \/ \E srv \in Servers, cmd \in 1..10 : AppendLogEntry(srv, cmd)
    \/ \E srv \in Servers : AdvanceCommitIndex(srv)
    \/ \E srv \in Servers : ApplyEntries(srv)
    \/ \E msg \in messages : HandleRequestVote(msg)
    \/ \E msg \in messages : HandleRequestVoteReply(msg)
    \/ \E msg \in messages : HandleAppendEntries(msg)
    \/ \E msg \in messages : HandleAppendEntriesReply(msg)

(* ===== Spec ===== *)

Fairness == WF_vars(Next)

Spec == Init /\ [][Next]_vars /\ Fairness

(* ===== Properties to verify ===== *)

SafetyElectionSafety == ElectionSafety
SafetyLogMatching == LogMatching
SafetyStateMachineSafety == StateMachineSafety

(* Bug exposure: without ElectionTimeout no election ever starts.
   Case corrected: the module writes "leader", never "Leader", so this read
   the wrong state value and could not hold even of a correct Raft.
   NOT declared in spec.cfg: measured on a corrected reconstruction, three
   servers can time out into the same term, split the vote, and -- with time
   bounded at MaxTime -- never re-elect, so a correct module of this shape
   violates it too. ElectionEventuallyStarts is the obligation that separates
   this bug from that bound. *)
EventualLeader == <>(\E s \in Servers : state[s] = "leader")

(* ===== Liveness obligation ===== *)

\* The obligation BUG1 breaks. With no ElectionTimeout action nothing can move a
\* server out of "follower": no election is ever started, so no leader is ever
\* elected and no message is ever sent. Declared in spec.cfg as a PROPERTY.
\* Measured on a scratch reconstruction of the deleted action: a corrected
\* module of this shape satisfies this under Fairness (TLC exit 0, 762 states),
\* and violates it once Fairness is dropped -- so the fairness is load-bearing
\* and this failure is the bug's, not the model's.
ElectionEventuallyStarts == <>(\E s \in Servers : state[s] = "candidate")

====
