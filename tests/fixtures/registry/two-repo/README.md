# Two-repo registry fixture

The payments/orders composition case as two separate trees sharing one registry:
`payments/` publishes its interface, `orders/` binds it and checks a composition over
both teams' interfaces. All specs are byte copies of `tests/fixtures/composition/`
except `payments/Payments_Iface.tla`, which carries the composition fixture's fix
(`status[o] = "reserved"` in `PCharge`) as the canonical v1; the test derives v2 by
removing that line. The `payments.py`/`orders.py` sources exist so `@code` tags
resolve and interfaces publish; the module specs live in each tree's `.deixon/`,
the composition spec in `orders/system/`.

Expected verdicts (written before the registry code, mirroring the composition fixture):

| check | v1 (fixed) | v2 (original) |
|---|---|---|
| `ShopSystem` composition in orders | holds | fails `CancelledNeverCharged` |
| `PaymentsMod` refines its interface (payments-local) | holds | holds |

Note: the orders property could have been "never refunded more than it paid"; the
fixture keeps the composition fixture's `CancelledNeverCharged` (same verdict structure,
proven TLC behavior) instead of inventing a new domain.
