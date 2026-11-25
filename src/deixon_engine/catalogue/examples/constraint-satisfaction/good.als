module subscriptions
-- Catalogue example: constraint-satisfaction (meta-pattern 7), GOOD model.
-- A billing system: a customer may have many subscriptions over time, but at most one active.
--
-- Template (catalogue constraint-satisfaction):
--   assert <Constraint> { all x: <Sig> | <Holds>[x] }
-- Placeholders: <Constraint> = AtMostOneActive, <Sig> = Customer, <Holds> = HasAtMostOneActive.

sig Customer {}
sig Subscription { customer: one Customer }
sig Active in Subscription {}

-- the constraint, stated per customer
pred HasAtMostOneActive[c: Customer] { lone customer.c & Active }

-- source: the schema's partial unique index
--   CREATE UNIQUE INDEX one_active ON subscriptions (customer_id) WHERE status = 'active'
fact OneActiveIndex { all disj s, t: Active | s.customer != t.customer }

assert AtMostOneActive { all c: Customer | HasAtMostOneActive[c] }

run Witness { some c: Customer | some customer.c & Active and some customer.c - Active } for 3
check AtMostOneActive for 4
