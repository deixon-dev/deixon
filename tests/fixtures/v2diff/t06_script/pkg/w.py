"""A package whose worker is started from a script outside it."""

import threading


class Worker:
    def __init__(self):
        self.jobs = []
        self.mu = threading.Lock()

    def add(self, job):
        with self.mu:
            self.jobs.append(job)

    def drain(self):
        while True:
            with self.mu:
                if not self.jobs:
                    return
                job = self.jobs.pop()
            job()
