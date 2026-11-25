"""A small program with a check-then-act race, for the scheduler spike.

reserve() reads the stock and writes it back as two separate steps with no lock, so two
threads can both see one unit and both take it.
"""


class Inventory:
    def __init__(self, qty: int):
        self.qty = qty
        self.reservations = 0

    def reserve(self) -> bool:
        q = self.qty                      # @step read
        if q > 0:
            self.qty = q - 1              # @step write
            self.reservations += 1
            return True
        return False
