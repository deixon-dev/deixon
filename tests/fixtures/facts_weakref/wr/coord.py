"""A background thread holds its owner through weakref.proxy / weakref.ref (as a
HeartbeatThread(weakref.proxy(self)) does). Read statically, never run."""
import threading
import weakref


class Client:
    def __init__(self):
        self._lock = threading.Lock()
        self.inflight = {}

    def poll(self):
        with self._lock:
            self.inflight.clear()

    def send(self, key):
        self.inflight[key] = 1


class Coordinator:
    def __init__(self, client):
        self.client = client
        self._lock = threading.Condition()
        self.generation = 0
        self._heartbeat = HeartbeatThread(weakref.proxy(self))
        self._watcher = Watcher(self)
        self._heartbeat.start()
        self._watcher.start()

    def rejoin(self):
        with self._lock:
            self.generation += 1


class HeartbeatThread(threading.Thread):
    def __init__(self, coordinator):
        super().__init__(daemon=True)
        self.coordinator = coordinator

    def run(self):
        with self.coordinator._lock:
            self.coordinator.generation = 0
        self.coordinator.client.poll()


class Watcher(threading.Thread):
    def __init__(self, coordinator):
        super().__init__(daemon=True)
        self._coordinator_ref = weakref.ref(coordinator)

    def run(self):
        coordinator = self._coordinator_ref()
        if coordinator is not None:
            coordinator.client.send("ping")


def connect():
    return Coordinator(Client())
