"""Stock reservation. One InventoryService per process."""

import threading

MAX_RESERVE = 10


class InventoryService:
    def __init__(self, conn):
        self.conn = conn
        self._lock = threading.Lock()
        self.reserved = 0

    def reserve(self, sku, qty=1):
        """Take ``qty`` units of ``sku`` if there are enough. Safe across threads of this process."""
        if qty > MAX_RESERVE:
            raise ValueError("cannot reserve that many at once")
        with self._lock:
            row = self.conn.execute("SELECT qty FROM stock WHERE sku = ?", (sku,)).fetchone()
            if row is None or row[0] < qty:
                return False
            self.conn.execute("UPDATE stock SET qty = ? WHERE sku = ?", (row[0] - qty, sku))
            self.reserved += qty
            return True

    def restock(self, sku, qty):
        self.conn.execute("UPDATE stock SET qty = qty + ? WHERE sku = ?", (qty, sku))

    def available(self, sku):
        row = self.conn.execute("SELECT qty FROM stock WHERE sku = ?", (sku,)).fetchone()
        return 0 if row is None else row[0]
