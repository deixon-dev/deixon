module OrderFlow
-- @origin agent
-- t-s4 Orders: only paid orders ship.

open util/ordering[State]

sig Order {}
abstract sig Status {}
one sig Open, Paid, Refunded extends Status {}

sig State {
  status: Order -> one Status,
  shipped: set Order
}

pred init[s: State] {
  s.status = Order -> Open
  no s.shipped
}

-- Orders.pay: OPEN to PAID
pred Op_pay[s, s2: State, o: Order] {
  o.(s.status) = Open
  s2.status = s.status ++ o -> Paid
  s2.shipped = s.shipped
}

-- Fulfillment.process: case OPEN skips; default ships
pred Op_process[s, s2: State, o: Order] {
  o.(s.status) != Open
  o not in s.shipped
  s2.shipped = s.shipped + o
  s2.status = s.status
}

-- Orders.refund: PAID to REFUNDED (new)
pred Op_refund[s, s2: State, o: Order] {
  o.(s.status) = Paid
  o not in s.shipped
  s2.status = s.status ++ o -> Refunded
  s2.shipped = s.shipped
}

pred step[s, s2: State] {
  (some o: Order | Op_pay[s, s2, o]) or (some o: Order | Op_process[s, s2, o]) or (some o: Order | Op_refund[s, s2, o])
}

-- @code s4.Orders.pay s4.Fulfillment.process s4.Orders.refund
-- the state changes only through these operations, from init
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s != first } for 4 State, 2 Order

-- An order ships only when it is paid.
assert Holds {
  all s: State | all o: s.shipped | o.(s.status) = Paid
}
check Holds for 4 State, 2 Order
