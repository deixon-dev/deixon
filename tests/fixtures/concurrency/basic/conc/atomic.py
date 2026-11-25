import threading


class Box:
    """``offer`` checks ``state`` then appends with nothing in between that can switch threads;
    ``offer2`` calls a Python method between the check and the append."""

    def __init__(self):
        self.state = "open"
        self.queue = []
        self.state2 = "open"
        self.queue2 = []

    def start(self):
        threading.Thread(target=self._close).start()

    def _close(self):
        self.state = "closed"
        self.queue.clear()
        self.state2 = "closed"
        self.queue2.clear()

    def offer(self, item):
        if self.state == "closed":
            return False
        self.queue.append(item)
        return True

    def offer2(self, item):
        if self.state2 == "closed":
            return False
        self.log(item)
        self.queue2.append(item)
        return True

    def log(self, item):
        return item
