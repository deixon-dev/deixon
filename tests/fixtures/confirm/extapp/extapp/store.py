"""Read-then-write of a value held in another system, for the variable-kind tests of static
confirmation (tests/test_confirm_variables.py). Never imported or run: confirm.py reads it with ast
and dis only.

Each class reads the node, makes a call between (a switch point), and writes the node back plus one,
from a worker thread and from the user's threads. They differ in what the write calls.
"""

import threading

import redis

from extapp.zk import ZkClient

_seen = []          # a module global the Registry appends to: Python state, for the module-global case


def note(value):
    return value


class Registry:
    """The client's class is known (an annotated parameter): the write resolves to ZkClient.set."""

    def __init__(self, client: ZkClient):
        self.client = client
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.register()

    def register(self):
        v = self.client.get("/n")
        note(v)
        self.client.set("/n", v + 1)
        _seen.append(v)


class Loose:
    """The client's class is unknown (nothing says what is passed in): .set is matched by name."""

    def __init__(self, client):
        self.client = client
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.register()

    def register(self):
        v = self.client.get("/n")
        note(v)
        self.client.set("/n", v + 1)


class Forgetful:
    """The write never reaches the store: it only keeps the value."""

    def __init__(self, client: ZkClient):
        self.client = client
        self.last = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.register()

    def register(self):
        v = self.client.get("/n")
        note(v)
        self.last = v + 1


class Opaque:
    """The client is typed only as None (a None-first attribute the facts never otherwise assign):
    None names no API surface, so .set is matched by name."""

    def __init__(self):
        self.client = None
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.register()

    def register(self):
        v = self.client.get("/n")
        note(v)
        self.client.set("/n", v + 1)


class Cache:
    """A library client whose class is known: redis.Redis."""

    def __init__(self):
        self.r = redis.Redis()
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.register()

    def register(self):
        v = self.r.get("n")
        note(v)
        self.r.set("n", v + 1)
