"""The library's own sender thread, and a benchmark script's thread that builds its own client.
Read statically, never run."""
import threading

from vendored import Pump  # noqa: F401  (a lone module the package imports: package code, not a script)


class Client:
    def __init__(self):
        self.pending = []
        self.closed = False
        self._sender = Sender(self)
        self._sender.start()

    def send(self, item):
        self.pending.append(item)

    def close(self):
        self.closed = True


class Sender(threading.Thread):
    def __init__(self, client):
        super().__init__(daemon=True)
        self.client = client

    def run(self):
        while not self.client.closed:
            if self.client.pending:
                self.client.pending.pop()


class Stats:
    def __init__(self):
        self.count = 0

    def bump(self):
        self.count = self.count + 1
