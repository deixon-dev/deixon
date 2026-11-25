"""Orders: placing and cancelling. Calls inventory to reserve stock."""

from shop.inventory import InventoryService
from shop.notify import sender


def place_order(conn, inventory: InventoryService, order_id, sku):
    conn.execute("INSERT INTO orders (id, sku, status) VALUES (?, ?, ?)", (order_id, sku, "new"))
    if inventory.reserve(sku):
        conn.execute("UPDATE orders SET status = 'reserved' WHERE id = ?", (order_id,))
        sender.queue_notice(order_id, "reserved")
        return True
    conn.execute("UPDATE orders SET status = 'rejected' WHERE id = ?", (order_id,))
    return False


def cancel_order(conn, inventory: InventoryService, order_id):
    row = conn.execute("SELECT sku, status FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is None or row[1] != "reserved":
        return False
    conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (order_id,))
    inventory.restock(row[0], 1)
    return True


def invoice(order_id):
    from shop.billing import make_invoice  # not in this clone
    return make_invoice(order_id)


class Order:
    def __init__(self, order_id):
        self.order_id = order_id
        self.status = "new"

    def mark_paid(self):
        if self.status == "reserved":
            self.status = "paid"
