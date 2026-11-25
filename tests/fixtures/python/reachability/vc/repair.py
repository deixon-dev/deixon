"""Repair fixtures (R1-R6): each shape real code showed the reachability rules needed."""


class Toggle:
    """R1: if/else-exhaustive setup is unconditional."""

    def __init__(self, flag):
        if flag:
            self.mode = 1
        else:
            self.mode = 2

    def read(self):
        return self.mode


class SelfFix:
    """R2: the use re-establishes the attribute before reading it."""

    def __init__(self, flag):
        if flag:
            self.cache = {}

    def run(self):
        if self.cache is None:
            self.cache = {}
        return len(self.cache)


class Dispatch:
    """R3: handlers referenced only from a dispatch table."""

    def __init__(self):
        self.hooks = {"close": self._on_close}

    def serve(self, kind):
        hook = self.hooks.get(kind)
        if hook is not None:
            hook()

    def _on_close(self):
        return 1


class Base:
    def __init__(self):
        self.state = None

    def _handle(self):
        return self.state


class Sub(Base):
    """R5: override of a live base method."""

    def _handle(self):
        return (self.state, 1)


class Events:
    """R6: decorator-registered handler (an event framework's shape)."""

    def __init__(self):
        self.n = 0

    def _fire(self):
        return self.n

    @handler("_fire")
    def _on_fire(self):
        self.n += 1
        return self._fire()


CBS = []


def register(cb):
    CBS.append(cb)


def handler(_name):
    def wrap(f):
        return f
    return wrap


class Chain:
    """R4: callee under a callback root (a client library's shape)."""

    def __init__(self):
        register(self._process)
        self.base_h = Base._handle

    def _process(self):
        return self._finish() + 1

    def _finish(self):
        return 2
