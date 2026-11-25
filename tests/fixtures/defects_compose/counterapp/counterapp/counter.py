"""A read-then-write counter with no lock: a lost update (written for the tests)."""


class Counter:
    def __init__(self):
        self.val = 0

    def incr(self):
        v = self.val
        self.val = v + 1
        return v + 1
