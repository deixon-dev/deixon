"""Confinement fixture: a pinger built in a thread and held only as a private iterator (good: no pair against the thread),
and look-alikes whose object can leave the thread (bad). Each pinger is public, so its methods are caller entries."""
import sys
import threading
import time

if sys.version_info > (3, ):
    advance = next
else:
    def advance(it):
        return it.next()

_registry = []


class KPinger:                          # good: an RWPinger-style pinger, through a factory and a module alias of next
    def __init__(self, hosts):
        self.hosts = hosts
        self.last = None

    def __iter__(self):
        if not self.last:
            self.last = time.time()
        while True:
            yield self._step()

    def _step(self):
        if time.time() < self.last + 1:
            return False
        self.last = time.time()
        return True


class KHolder:
    def __init__(self):
        self._ro = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _make(self):
        return KPinger([])

    def _loop(self):
        self._ro = iter(self._make())
        while True:
            if self._ro:
                advance(self._ro)


class DPinger:                          # good: a direct construction, the builtin next, an `is not None` test
    def __init__(self):
        self.last = None

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class DHolder:
    def __init__(self):
        self._it = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _loop(self):
        self._it = iter(DPinger())
        while self._it is not None:
            next(self._it)


class LeakPinger:                       # bad: __init__ lets the object out
    def __init__(self):
        self.last = None
        _registry.append(self)

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class LeakHolder:
    def __init__(self):
        self._it = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _loop(self):
        self._it = iter(LeakPinger())
        next(self._it)


class SelfPinger:                       # bad: a method returns the object
    def __init__(self):
        self.last = None

    def reset(self):
        self.last = None
        return self

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class SelfHolder:
    def __init__(self):
        self._it = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _loop(self):
        self._it = iter(SelfPinger())
        next(self._it)


class PubPinger:                        # bad: the holder is public
    def __init__(self):
        self.last = None

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class PubHolder:
    def __init__(self):
        self.it = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _loop(self):
        self.it = iter(PubPinger())
        next(self.it)


class CopyPinger:                       # bad: the holder is copied, not only tested or advanced
    def __init__(self):
        self.last = None

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class CopyHolder:
    def __init__(self):
        self._cp = None
        self.saved = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _loop(self):
        self._cp = iter(CopyPinger())
        self.saved = self._cp
        next(self._cp)


class PokePinger:                       # bad: a public method of the holder advances it from the caller
    def __init__(self):
        self.last = None

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class PokeHolder:
    def __init__(self):
        self._pk = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _loop(self):
        self._pk = iter(PokePinger())
        next(self._pk)

    def poke(self):
        if self._pk:
            next(self._pk)


class LoopPinger:                       # bad: the thread is started in a loop (several runs)
    def __init__(self):
        self.last = None

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class LoopHolder:
    def __init__(self):
        self._lp = None

    def start(self):
        for _ in range(2):
            threading.Thread(target=self._loop).start()

    def _loop(self):
        self._lp = iter(LoopPinger())
        next(self._lp)


class KeptPinger:                       # bad: the factory also keeps the object, so it is not fresh
    def __init__(self):
        self.last = None

    def __iter__(self):
        while True:
            self.last = time.time()
            yield self.last


class KeptHolder:
    def __init__(self):
        self._kp = None
        self.kept = None

    def start(self):
        threading.Thread(target=self._loop).start()

    def _make(self):
        p = KeptPinger()
        self.kept = p
        return p

    def _loop(self):
        self._kp = iter(self._make())
        next(self._kp)
