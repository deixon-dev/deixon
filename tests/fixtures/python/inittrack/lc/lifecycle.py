"""Init-track fixture: the init track's three shapes and their near misses."""


class Sync:
    """R1 (connect_file skips est) and R2 (freq defaults to 0 and is a divisor)."""

    def __init__(self):
        self.freq = 0
        self.est = (0, 0)
        self.avg = 0.

    def connect(self, serial):
        self.freq = serial.freq
        self.est = (1, self.freq)
        self.avg = 1.

    def connect_file(self, serial):
        self.freq = serial.freq
        self.avg = 1.

    def get_clock(self, t):
        return self.est[1] * t

    def to_time(self, clock):
        return clock / self.freq


class Mux:
    """R3: a cache compared through a zip and then stored."""

    def __init__(self, n):
        self.oids = list(range(n))
        self.values = tuple(0 for _ in range(n))

    def activate(self, wanted):
        for oid, old, new in zip(self.oids, self.values, wanted):
            if old != new:
                self.send(oid, new)
        self.values = wanted

    def send(self, oid, value):
        pass


class Pair:
    """Near miss for R1: two entries that are not variants by name (start, connect)."""

    def __init__(self):
        self.a = 0
        self.b = 0
        self.c = 0

    def start(self):
        self.a = 1
        self.b = 1
        self.c = 1

    def connect(self):
        self.a = 2
        self.b = 2

    def use(self):
        return self.c


class OneDefault:
    """Near miss for R2: a non-zero default divisor; and a compare that never stores (no R3)."""

    def __init__(self):
        self.freq = 1
        self.mode = None

    def connect(self, f):
        self.freq = f

    def to_time(self, clock):
        return clock / self.freq

    def is_mode(self, m):
        return self.mode == m


class Guards:
    """R2's three false-premise shapes (no candidate), and one open division beside a guarded one (a candidate)."""

    def __init__(self):
        self.size = 0
        self.band = 0
        self.var = 0
        self.rate = 0

    def load(self, n):
        self.size = n
        self.band = n
        self.var = n
        self.rate = n

    def progress(self, pos):
        if self.size:
            return pos / self.size
        return 0.

    def quantise(self, z):
        return self.band > 0 and z // self.band

    def show(self):
        return "rate %d" % self.rate

    def update(self, x):
        self.var = x * x
        return x / self.var

    def speed(self, d):
        if self.rate:
            d = d / self.rate
        return d / self.rate
