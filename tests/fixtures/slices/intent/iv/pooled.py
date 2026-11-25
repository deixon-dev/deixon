"""A caller thread and an executor's worker both write ``Tally.total``: a cross-context race through a hand-off."""

from concurrent.futures import ThreadPoolExecutor


class Tally(object):
    def __init__(self):
        self.total = 0
        self._pool = ThreadPoolExecutor(max_workers=2)

    def add(self, n):
        self.total = max(self.total, 0) + n

    def add_later(self, n):
        self._pool.submit(self._apply, n)

    def _apply(self, n):
        self.total = max(self.total, 0) + n
