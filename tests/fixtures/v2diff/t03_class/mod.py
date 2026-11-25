"""A small class with a lock and a thread start: the first real facts."""

import threading


class Counter:
    def __init__(self):
        self.n = 0
        self.mu = threading.Lock()

    def bump(self):
        with self.mu:
            self.n += 1

    def run(self):
        t = threading.Thread(target=self.bump)
        t.start()
        t.join()
