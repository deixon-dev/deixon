"""Fixture: state owned by one package, written from a thread started in another."""


class Ledger:
    def __init__(self):
        self.total = 0

    def add(self, n):
        v = self.total
        print(v)
        self.total = v + n
