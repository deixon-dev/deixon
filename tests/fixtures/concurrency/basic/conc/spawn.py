import threading


class Handler:
    def spawn(self, func, *args):
        t = threading.Thread(target=func, args=args)
        t.start()
        return t


class Conn:
    """``loop`` runs on a thread through the project's own ``Handler.spawn``."""

    def __init__(self):
        self.handler = Handler()
        self.state = "idle"

    def start(self):
        self.handler.spawn(self.loop)

    def start_with(self, h):
        h.spawn(self.other)

    def loop(self):
        self.state = "running"

    def other(self):
        return self.state


class Worker:
    """A private thread body reached only through the spawner: never part of the caller context."""

    def __init__(self):
        self.handler = Handler()
        self.done = False

    def start(self):
        self.handler.spawn(self._loop)

    def _loop(self):
        self.done = True

    def is_done(self):
        return self.done
