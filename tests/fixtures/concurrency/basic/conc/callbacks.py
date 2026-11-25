import atexit


class Client:
    def get(self, path, watch=None):
        return path


class Watcher:
    """Three callbacks registered; one function merely passed to a helper is not a context."""

    def __init__(self, client: Client, fut):
        self.client = client
        self.events = []
        fut.add_done_callback(self._done)
        client.get("/x", watch=self._on_watch)
        atexit.register(self.close)
        self.helper(self._not_a_callback)

    def _done(self, f):
        self.events.append(f)

    def _on_watch(self, event):
        self.events.append(event)

    def close(self):
        self.events.clear()

    def helper(self, fn):
        return fn

    def _not_a_callback(self):
        return None
