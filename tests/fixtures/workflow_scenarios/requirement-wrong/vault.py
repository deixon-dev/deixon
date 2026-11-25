"""A tiny vault: the workflow example system (strengthening: withdraw also needs open)."""

MAX = 2


class Vault:
    def __init__(self):
        self.bal = 0
        self.open = True

    def deposit(self):
        if self.bal < MAX:
            self.bal += 1

    def withdraw(self):
        if self.bal > 0 and self.open:
            self.bal -= 1

    def query(self):
        if self.open:
            return self.bal
