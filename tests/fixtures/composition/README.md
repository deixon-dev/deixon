# Composition fixture

Two modules that each refine their own interface, and a composition spec over the two
interfaces that finds what neither module owns: payments checks an order, then charges
it later without checking again, so an order cancelled in between is charged anyway.
`Payments_Iface.tla` carries the planted defect; the fix is to re-check the status when
charging (`status[o] = "reserved"` in `PCharge`).

`assumed/Billing_Iface.tla` is the orders team's assumption about billing, a module not
in this clone: each order is invoiced at most once. The published billing interface
allows a second invoice, so the assumption is not implied.
