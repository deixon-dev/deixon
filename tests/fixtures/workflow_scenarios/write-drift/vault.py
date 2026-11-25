"""A tiny vault: the workflow example system (write-drift: query writes the balance)."""

MAX = 2


class Vault:
    def __init__(self):
        self.bal = 0
        self.open = True

    def deposit(self):
        if self.bal < MAX:
            self.bal += 1

    def withdraw(self):
        if self.bal > 0:
            self.bal -= 1

    def query(self):
        if self.open:
            self.bal = self.bal
            return self.bal
