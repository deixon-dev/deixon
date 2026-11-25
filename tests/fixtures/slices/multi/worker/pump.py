"""Fixture: a thread in this package writes the other package's state."""
import threading

from store.ledger import Ledger


class Pump:
    def __init__(self):
        self.ledger = Ledger()
        self.t = threading.Thread(target=self.run)

    def run(self):
        led = self.ledger
        v = led.total
        print(v)
        led.total = v + 1
