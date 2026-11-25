"""Init-confirm fixture (fix): a variant entry that does not set a field the other entry sets."""


class Est:
    def __init__(self):
        self.freq = 1.
        self.est = (0., 0., 0.)

    def connect(self, freq):
        self.freq = freq
        self.est = (1., 1., freq)

    def connect_file(self, freq):
        self.freq = freq
        self.est = (0., 0., freq)

    def get_clock(self, t):
        a, b, f = self.est
        return b + t * f
