module VenueStruct
-- @origin agent
-- com.example.tix.Venue (pattern: consistency-coherence). Two maps describe one layout: sectionOf (seat to its
-- section) and seatsIn (section to its seats). addSeat assumes the seat is new, as its comment says;
-- moveSeat may be called on any seat already placed. Scopes are exact: 4 State is 3 steps.

open util/ordering[State]

sig Seat {}
sig Section {}

sig State {
  sectionOf: Seat -> lone Section,
  seatsIn: Section -> set Seat
}

pred init[s: State] {
  no s.sectionOf
  no s.seatsIn
}

-- Venue.addSeat: the seat must not be in the venue yet (its documented precondition)
pred Op_addSeat[s, s2: State, x: Seat, c: Section] {
  no x.(s.sectionOf)
  s2.seatsIn = s.seatsIn + c -> x
  s2.sectionOf = s.sectionOf ++ x -> c
}

-- Venue.moveSeat: removes the seat from its old section, adds it to the new one and repoints sectionOf
pred Op_moveSeat[s, s2: State, x: Seat, c: Section] {
  some x.(s.sectionOf)
  s2.seatsIn = s.seatsIn - x.(s.sectionOf) -> x + c -> x
  s2.sectionOf = s.sectionOf ++ x -> c
}

pred step[s, s2: State] {
  some x: Seat, c: Section | Op_addSeat[s, s2, x, c] or Op_moveSeat[s, s2, x, c]
}

-- @code com.example.tix.Venue.addSeat com.example.tix.Venue.moveSeat
-- the layout changes only through these two methods, from an empty venue
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | some s.sectionOf } for 4 State, 2 Seat, 2 Section

-- Every seat is in exactly one section's seat set, and sectionOf names that section.
assert NoDangling {
  all s: State | s.seatsIn = ~(s.sectionOf)
}
check NoDangling for 4 State, 2 Seat, 2 Section
