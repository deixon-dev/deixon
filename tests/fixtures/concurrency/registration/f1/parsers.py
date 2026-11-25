"""Publication-rule fixture: a parser built and filled through a local, then published to an attribute a thread reads
(good: the fill is not paired with the thread), and look-alikes whose object is reachable during the fill (bad)."""
import threading

_seen = []


def keep(p):
    _seen.append(p)


class _GoodParser:
    def __init__(self):
        self.table = {}

    def fill(self, d):
        for k, v in d.items():
            self.table[k] = v

    def get(self, k):
        return self.table.get(k)


class _AfterParser:
    def __init__(self):
        self.table = {}

    def fill(self, d):
        for k, v in d.items():
            self.table[k] = v

    def get(self, k):
        return self.table.get(k)


class _PassedParser:
    def __init__(self):
        self.table = {}

    def fill(self, d):
        for k, v in d.items():
            self.table[k] = v

    def get(self, k):
        return self.table.get(k)


class _LeakParser:
    def __init__(self):
        self.table = {}
        _seen.append(self)

    def fill(self, d):
        for k, v in d.items():
            self.table[k] = v

    def get(self, k):
        return self.table.get(k)


class _TwiceParser:
    def __init__(self):
        self.table = {}

    def fill(self, d):
        for k, v in d.items():
            self.table[k] = v

    def get(self, k):
        return self.table.get(k)


class Holder:
    def __init__(self):
        self.good = self.after = self.passed = self.leak = self.twice = None

    def start(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        while True:
            for p in (self.good, self.after, self.passed, self.leak, self.twice):
                pass
            if self.good is not None:
                self.good.get(1)
            if self.after is not None:
                self.after.get(1)
            if self.passed is not None:
                self.passed.get(1)
            if self.leak is not None:
                self.leak.get(1)
            if self.twice is not None:
                self.twice.get(1)

    def connect_good(self):             # good: a SerialReader.connect shape
        p = _GoodParser()
        p.fill({1: 2})
        self.good = p

    def connect_after(self):            # bad: published, then filled
        p = _AfterParser()
        self.after = p
        p.fill({1: 2})

    def connect_passed(self):           # bad: handed out before the fill
        p = _PassedParser()
        keep(p)
        p.fill({1: 2})
        self.passed = p

    def connect_leak(self):             # bad: the class lets the object out
        p = _LeakParser()
        p.fill({1: 2})
        self.leak = p

    def connect_twice(self):            # bad: the local is bound twice
        p = _TwiceParser()
        p = _TwiceParser()
        p.fill({1: 2})
        self.twice = p


class _SameParser:                      # within one context: the fresh fill keeps the kind "?" gave it
    def __init__(self):
        self.table = {}

    def fill(self, d):
        for k, v in d.items():
            self.table[k] = self.table.get(k, 0) + v


class SameHolder:
    def __init__(self):
        self.p = None

    def connect(self):
        p = _SameParser()
        p.fill({1: 2})
        self.p = p

    def refill(self):
        self.p.fill({3: 4})
