module shipping
-- Clean control: written to the plan's Alloy authoring rules. Every lint must accept it.

sig Order {}
sig Paid in Order {}
sig Shipment { order: one Order }

-- @code ShippingService.create
fact OnlyPaidShips { Shipment.order in Paid }

-- @req R2
assert UnpaidNeverShips { all o: Order - Paid | no order.o }

run Witness { some Shipment } for 3
check UnpaidNeverShips for 3
