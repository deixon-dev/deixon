"""Stock with an unlocked read-then-write reserve (oversell shape after the reserve in
tests/fixtures/shop/shop/inventory/service.py, simplified to in-process state)."""

INITIAL = 2


class Stock:
    def __init__(self):
        self.stock = INITIAL
        self.sold = 0

    def reserve(self, n):
        row = self.stock
        if self.stock >= n:
            self._audit(row)
            self.stock = row - n
            self.sold += n
            return True
        return False

    def query(self):
        if self.stock >= 0:
            return self.stock
        return -1

    def _audit(self, row):
        pass
