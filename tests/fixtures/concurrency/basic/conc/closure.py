import threading


class Deep:
    """The thread reaches the write of ``x`` two calls down from its entry."""

    def __init__(self):
        self.x = 0

    def start(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        self._step()

    def _step(self):
        self._step2()

    def _step2(self):
        self.x = 1

    def read_x(self):
        return self.x
