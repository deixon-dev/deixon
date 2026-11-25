"""A shared counter reset at every call (a retry helper's shape before its fix, written for the tests)."""


class Shared:
    def __init__(self):
        self.n = 0

    def call(self):
        self.n = 0
        self.n += 1
        self.n += 1
        return self.n
