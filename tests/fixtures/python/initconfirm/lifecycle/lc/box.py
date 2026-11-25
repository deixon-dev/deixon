"""Fixtures: constructor stores for the init comparison."""
import threading


class Box:
    def __init__(self):
        self.q = []
        self.seen = {}
        self.mu = threading.Lock()

    def get(self):
        return self.q[0]


class Param:
    def __init__(self, x):
        self.a = x


class Two:
    def __init__(self):
        self.v = 0
        self.v = 1


class Lock:
    """A user-defined Lock: bare ``Lock()`` below is NOT threading's."""

    def __init__(self):
        self.held = True


class Bare:
    def __init__(self):
        self.m = Lock()


class Cross:
    def __init__(self):
        self.c = []
