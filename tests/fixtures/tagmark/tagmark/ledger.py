"""A tally two threads bump with no lock, for the variable-kind tests of static confirmation
(tests/test_tag_classification.py). Never imported or run: confirm.py reads it with ast and dis only.
"""

import threading


class Ledger:
    """One worker thread and the caller both run ``add``; the read and the write are one line apart."""

    def __init__(self):
        self.total = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.add()

    def read(self):
        return self.total

    def add(self):
        seen = self.total
        self.total = seen + 1
