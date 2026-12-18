class GoodLoader:
    """``__iter__`` refuses while a lifetime is active (the refuse half of the reentrant contract)."""

    def __init__(self):
        self._active = False
        self._epoch = 0
        self._workers = []

    def __iter__(self):
        if self._active:
            raise RuntimeError("already iterating")
        self._active = True
        self._epoch = 0
        self._workers.append(1)
        return self


class BadLoader:
    """``__iter__`` resets the epoch and grows the worker list with no re-entry guard."""

    def __init__(self):
        self._epoch = 0
        self._workers = []

    def __iter__(self):
        self._epoch = 0
        self._workers.append(1)
        return self
