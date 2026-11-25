"""Synthetic fixture for companion links (tests/test_slices_companions.py). Never imported or run."""
import threading


class Debouncer:
    def __init__(self):
        self.pending = []
        self.stopped = False
        self._t = threading.Thread(target=self.run)

    def start(self):
        self._t.start()

    def run(self):
        while not self.stopped:
            if self.pending:
                self.pending.pop()

    def push(self, x):
        self.pending.append(x)


class Restarter:
    def __init__(self):
        self.count = 0
        self.deb = Debouncer()
        self._w = threading.Thread(target=self.watch)

    def start(self):
        self._w.start()
        self.deb.start()

    def watch(self):
        while True:
            self.count += 1

    def stop(self):
        self.deb._t.join()
        self.count = 0


class Unrelated:
    def __init__(self):
        self.n = 0
        self._u = threading.Thread(target=self.spin)

    def go(self):
        self._u.start()

    def spin(self):
        self.n += 1

    def bump(self):
        self.n += 1
