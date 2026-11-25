"""Fixture: dropped values benign / effecting / escaping."""


class Group(dict):
    def __missing__(self, key):
        v = self[key] = []
        return v


POOLS = Group()


class Holder:
    """Benign shape: memoized, side-effect-free, unobserved losing value."""

    def __init__(self):
        self.pool = None

    def lazy(self, conn):
        if self.pool is None:
            self.pool = POOLS[conn]
        return self.pool


class Leaker:
    """Losing value created with side effects (fd opened, then dropped)."""

    def __init__(self):
        self.fd = None

    def grab(self):
        if self.fd is None:
            self.fd = open("/tmp/vc1-never-created", "w")
        return self.fd


class Escaper:
    """Losing value escapes via return."""

    def __init__(self):
        self.cur = None

    def make(self):
        obj = self.build()
        self.cur = obj
        return obj

    def build(self):
        return object()


def note(value):
    """A call between the read and the write (mirrors confapp Counters)."""
    return value


class WC:
    """Counter mirror with code-bound race variables."""

    def __init__(self):
        self.val = 0

    def incr(self):
        v = self.val
        note(v)
        self.val = v + 1


class Flag:
    """Raced literal store: not a fresh value, never benign (gevent shape)."""

    def __init__(self):
        self.on = False

    def enable(self):
        self.on = True


class Dual:
    """Multi-target store whose local co-target escapes."""

    def __init__(self):
        self.sock = None

    def bind(self):
        sock = self.sock = make_sock()
        return sock


class SplitBrain:
    """Dropped lock object means split-brain mutual exclusion."""

    def __init__(self):
        self._lock = None

    def get_lock(self):
        import threading
        if self._lock is None:
            self._lock = threading.Lock()
        return self._lock


class Wipe:
    """Loser destroys the winner's data."""

    def __init__(self):
        self.saved = {}

    def mark(self, k):
        self.saved[k] = True

    def clear(self):
        self.saved = {}

    def clear2(self):
        self.saved = dict()


class Fresh:
    """Negative: container rebind with no accumulation anywhere."""

    def __init__(self):
        self.box = {}

    def reset(self):
        self.box = {}


class Opaque:
    """Losing thread calls an unresolvable stored hook: unknown vetoes benign."""

    def __init__(self):
        self.flag = None
        self._hook = None

    def run(self):
        if self.flag is None:
            self.flag = compute()
        self._hook()
        return self.flag
