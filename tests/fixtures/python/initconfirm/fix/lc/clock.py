"""Init-confirm fixture (fix): a divisor whose default __init__ sets."""


class Clock:
    def __init__(self):
        self.freq = 1.

    def default(self):
        return 1.

    def connect(self, freq):
        self.freq = freq

    def to_time(self, clock):
        return clock / self.freq
