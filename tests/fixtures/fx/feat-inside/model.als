module seats

sig Seat {}
sig Reservation { seat: lone Seat }

-- @req R1
fact EveryReservationHolds { all r: Reservation | some r.seat }

-- @req R2
fact NoReservationHolds { all r: Reservation | no r.seat }

run Witness { some Reservation } for 3
