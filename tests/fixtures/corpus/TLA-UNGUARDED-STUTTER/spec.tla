---- MODULE spec ----
EXTENDS Naturals, Sequences, FiniteSets

(* A cuckoo hash set of two tables of M slots, as CorrectCuckooHash (Python,  *)
(* C++) and CuckooHash (Go, Java, Node.js) implement it. Every key has two    *)
(* homes, t1[H1(key)] and t2[H2(key)]; an insert into an occupied slot evicts *)
(* the occupant to its other home, for at most MaxEvictions rounds.           *)
CONSTANT M, Keys, MaxEvictions

Nil == 0

Slots == 1..M

VARIABLE t1, t2, size

vars == <<t1, t2, size>>

(* The two hash functions every implementation uses: key % m and             *)
(* (key // m + 7 * key) % m.                                                 *)
H1(k) == k % M
H2(k) == ((k \div M) + 7 * k) % M

(* The keys a table holds, and how many slots it occupies.                   *)
Stored(t) == { t[i] : i \in Slots } \ {Nil}
Occupied(t) == Cardinality({ i \in Slots : t[i] # Nil })

(* The two-probe lookup: k is stored iff it sits in one of its own two homes. *)
InTable(k) == t1[H1(k) + 1] = k \/ t2[H2(k) + 1] = k

TypeOK ==
  /\ \A i \in Slots : t1[i] \in Keys \cup {Nil}
  /\ \A i \in Slots : t2[i] \in Keys \cup {Nil}
  /\ size \in 0..(2 * M)

(* The placement half of assertPlacementInvariant: a stored key sits at its   *)
(* OWN hash position in whichever table holds it. This is what makes the      *)
(* two-probe lookup complete -- a key not in its two homes is not stored.     *)
HashInvariant ==
  /\ \A i \in Slots : t1[i] # Nil => H1(t1[i]) + 1 = i
  /\ \A j \in Slots : t2[j] # Nil => H2(t2[j]) + 1 = j

(* The no-duplicate half of assertPlacementInvariant, and the VDM facet's     *)
(* Stored(a) inter Stored(b) = {}: no key is stored twice, in either table or  *)
(* across the two.                                                            *)
NoCollisions ==
  /\ \A i, j \in Slots : (i # j /\ t1[i] # Nil /\ t1[j] # Nil) => t1[i] # t1[j]
  /\ \A i, j \in Slots : (i # j /\ t2[i] # Nil /\ t2[j] # Nil) => t2[i] # t2[j]
  /\ Stored(t1) \cap Stored(t2) = {}

(* prose.txt's named defect: "the table's size counter now disagrees with     *)
(* what the table actually contains". The VDM facet's fourth state conjunct.  *)
SizeMatchesContents == size = Occupied(t1) + Occupied(t2)

(* The eviction chain, transcribed from the VDM facet's Place: place cur,     *)
(* carrying each evicted key to its other home, for at most n rounds. When    *)
(* the rounds run out the carried key is dropped and the tables keep the      *)
(* rearrangement, exactly as every implementation's "needs rehash" return     *)
(* does -- which is why the occupied count, and so size, does not change.     *)
RECURSIVE Place(_, _, _, _)
Place(a, b, cur, n) ==
  IF n = 0
  THEN [t1 |-> a, t2 |-> b, placed |-> FALSE]
  ELSE LET p1 == H1(cur) + 1
       IN IF a[p1] = Nil
          THEN [t1 |-> [a EXCEPT ![p1] = cur], t2 |-> b, placed |-> TRUE]
          ELSE LET e1 == a[p1]
                   a2 == [a EXCEPT ![p1] = cur]
                   p2 == H2(e1) + 1
               IN IF b[p2] = Nil
                  THEN [t1 |-> a2, t2 |-> [b EXCEPT ![p2] = e1], placed |-> TRUE]
                  ELSE Place(a2, [b EXCEPT ![p2] = e1], b[p2], n - 1)

Init ==
  /\ t1 = [i \in Slots |-> Nil]
  /\ t2 = [i \in Slots |-> Nil]
  /\ size = 0

(* insert(key): a key already present is a no-op (every implementation's      *)
(* `if self.contains(key): return True`); otherwise run the eviction chain.   *)
Insert(k) ==
  /\ ~InTable(k)
  /\ LET r == Place(t1, t2, k, MaxEvictions)
     IN /\ t1' = r.t1
        /\ t2' = r.t2
        /\ size' = IF r.placed THEN size + 1 ELSE size

Next ==
  \/ \E k \in Keys : Insert(k)
  \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars

====
