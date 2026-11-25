---------------------------- MODULE Scheduler ----------------------------
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS Bk, Rooms, Hours, Members, NoShowLimit, overbooked

VARIABLES st, rm, hr, who, paid, confirmed, card, left

vars == <<st, rm, hr, who, paid, confirmed, card, left>>

Live == {"booked", "in", "noshow"}

Holding(r, h) == {b \in Bk : st[b] \in Live /\ rm[b] = r /\ hr[b] = h}

Init ==
  /\ st = [b \in Bk |-> "none"]
  /\ rm = [b \in Bk |-> CHOOSE r \in Rooms : TRUE]
  /\ hr = [b \in Bk |-> CHOOSE h \in Hours : TRUE]
  /\ who = [b \in Bk |-> CHOOSE m \in Members : TRUE]
  /\ paid = [b \in Bk |-> FALSE]
  /\ confirmed = [b \in Bk |-> FALSE]
  /\ card = [b \in Bk |-> FALSE]
  /\ left = [b \in Bk |-> 0]

\* @req R1
\* @req R3
\* @req R4
\* @req R8
\* @req R9
\* @req R10
\* @input registry: registry says whether the room is free
Book(b, m, r, h, c) ==
  /\ st[b] = "none"
  /\ \/ Holding(r, h) = {}
     \/ /\ r \in overbooked
        /\ Cardinality(Holding(r, h)) = 1
  /\ Cardinality({x \in Rooms : \E p \in Bk : st[p] # "none" /\ who[p] = m /\ rm[p] = x} \cup {r}) <= 3
  /\ st' = [st EXCEPT ![b] = "booked"]
  /\ rm' = [rm EXCEPT ![b] = r]
  /\ hr' = [hr EXCEPT ![b] = h]
  /\ who' = [who EXCEPT ![b] = m]
  /\ paid' = [paid EXCEPT ![b] = TRUE]
  /\ card' = [card EXCEPT ![b] = c]
  /\ confirmed' = [confirmed EXCEPT ![b] = IF c THEN TRUE ELSE FALSE]
  /\ UNCHANGED <<left>>

\* @req R5
\* @local: uses only the previous guest status already held
CheckIn(b) ==
  /\ st[b] = "booked"
  /\ \A p \in Bk : (p # b /\ rm[p] = rm[b] /\ hr[p] = hr[b]) => st[p] # "in"
  /\ st' = [st EXCEPT ![b] = "in"]
  /\ UNCHANGED <<rm, hr, who, paid, confirmed, card, left>>

\* @req R6
\* @local: looks only at the previous guest status held here
EarlyCheckIn(b) ==
  /\ st[b] = "booked"
  /\ \E p \in Bk : p # b /\ rm[p] = rm[b] /\ hr[p] = hr[b] /\ st[p] = "in"
  /\ st' = [st EXCEPT ![b] = "in"]
  /\ UNCHANGED <<rm, hr, who, paid, confirmed, card, left>>

\* @req R5
\* @local: only changes that guest own status
CheckOut(b) ==
  /\ st[b] = "in"
  /\ st' = [st EXCEPT ![b] = "out"]
  /\ UNCHANGED <<rm, hr, who, paid, confirmed, card, left>>

\* @req R7
\* @local: uses only the scheduler own clock reading
MarkNoShow(b) ==
  /\ st[b] = "booked"
  /\ st' = [st EXCEPT ![b] = "noshow"]
  /\ left' = [left EXCEPT ![b] = NoShowLimit]
  /\ UNCHANGED <<rm, hr, who, paid, confirmed, card>>

\* @req R7
\* @local: frees the room from the no-show record held here
FreeRoom(b) ==
  /\ st[b] = "noshow"
  /\ st' = [st EXCEPT ![b] = "freed"]
  /\ left' = [left EXCEPT ![b] = 0]
  /\ UNCHANGED <<rm, hr, who, paid, confirmed, card>>

\* @req R7
\* @local: time ticks on the scheduler own clock
Tick ==
  /\ \A b \in Bk : st[b] = "noshow" => left[b] > 0
  /\ left' = [b \in Bk |-> IF st[b] = "noshow" THEN left[b] - 1 ELSE left[b]]
  /\ UNCHANGED <<st, rm, hr, who, paid, confirmed, card>>

Next ==
  \/ \E b \in Bk, m \in Members, r \in Rooms, h \in Hours, c \in BOOLEAN : Book(b, m, r, h, c)
  \/ \E b \in Bk : CheckIn(b) \/ EarlyCheckIn(b) \/ CheckOut(b) \/ MarkNoShow(b) \/ FreeRoom(b)
  \/ Tick

Sym == Permutations(Bk)

Spec == Init /\ [][Next]_vars

\* @req R1
\* @property
MaxThreePerMember ==
  \A m \in Members : Cardinality({r \in Rooms : \E b \in Bk : st[b] # "none" /\ who[b] = m /\ rm[b] = r}) <= 3

\* @req R3
\* @property
OneBookingUnlessOverbooked ==
  \A r \in Rooms, h \in Hours :
    Cardinality(Holding(r, h)) <= IF r \in overbooked THEN 2 ELSE 1

\* @req R4
\* @property
AtMostTwoEver ==
  \A r \in Rooms, h \in Hours : Cardinality(Holding(r, h)) <= 2

\* @req R8
\* @property
PaidOnceBooked == \A b \in Bk : st[b] # "none" => paid[b]

\* @req R10
\* @property
CardConfirmed == \A b \in Bk : (st[b] # "none" /\ card[b]) => confirmed[b]

\* @req R7
\* @property
NoShowFreedInTime == \A b \in Bk : st[b] = "noshow" => left[b] <= NoShowLimit

=============================================================================
