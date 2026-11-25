# shop — a multi-module system with planted weaknesses

A small Python service written for deixon_engine's tests. It is not a real system;
every weakness in it is planted, and `CENSUS_HAND_COUNT.json` records the hand count the
census is compared against.

Planted:
- an import cycle: `shop.orders` ↔ `shop.notify`;
- shared state with several writers: `stock.qty` (inventory, admin), `orders.status`
  (orders, payments);
- a check-then-act on `stock` guarded only by an in-process lock (inventory) — safe as
  one instance, a lost update with two;
- a retry without an idempotency key (payments) and one with a key (notify);
- an in-memory cache used across requests (payments);
- an at-least-once consumer with no idempotency key (notify);
- an import of a module that is not in this clone (`shop.billing`);
- data-model defects: `refunds.payment_id` points at `payments` by name only (no
  `REFERENCES`) while `admin.purge_payment` deletes payments, so a refund can dangle; and
  `payments.refund_order` reads one payment per order (`fetchone`) though nothing makes
  `payments.order_id` unique; and `orders.cancel_order` writes status `'cancelled'`,
  which the schema's `CHECK` on `orders.status` does not allow;
- deployment: `deploy/prod` runs 3 replicas (autoscaling 2–12); `deploy/dev` runs one.
  The queue's delivery semantics are not stated anywhere, so they must be asked.
