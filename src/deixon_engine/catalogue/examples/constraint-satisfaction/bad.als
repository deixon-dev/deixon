module subscriptions_bad
-- Catalogue example: constraint-satisfaction (meta-pattern 7), BAD model.
-- Same model as good.als with one deliberate flaw: the uniqueness is not enforced.
--
-- Template (catalogue constraint-satisfaction):
--   assert <Constraint> { all x: <Sig> | <Holds>[x] }

sig Customer {}
sig Subscription { customer: one Customer }
sig Active in Subscription {}

pred HasAtMostOneActive[c: Customer] { lone customer.c & Active }

-- FLAW: the partial unique index was never created; the code only checks "already active?"
-- before inserting, which two concurrent sign-ups both pass. Nothing enforces uniqueness,
-- so the only fact left is that an active subscription belongs to a customer (the FK).
fact ActiveHasCustomer { all s: Active | one s.customer }

assert AtMostOneActive { all c: Customer | HasAtMostOneActive[c] }

run Witness { some c: Customer | some customer.c & Active } for 3
check AtMostOneActive for 4
