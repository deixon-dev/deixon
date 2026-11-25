"""Multiple inheritance (C3 vs BFS), classmethods, decorators, docstring claims."""

import threading
import functools


def traced(fn):
    """Trace calls (decorator shape)."""
    @functools.wraps(fn)
    def inner(*a, **k):
        return fn(*a, **k)
    return inner


class Base:
    """Base class."""

    def ping(self):
        return 1


class Mixin:
    """This class is thread-safe."""

    def ping(self):
        return 2


class Child(Base, Mixin):
    def __init__(self):
        self.mu = threading.Lock()
        self.count = 0

    @traced
    def bump(self):
        with self.mu:
            self.count += 1

    @classmethod
    def make(cls):
        return cls()
