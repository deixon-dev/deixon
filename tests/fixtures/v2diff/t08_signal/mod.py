"""Signal handlers: signal-facts shapes."""

import signal
import threading


class Server:
    def __init__(self):
        self.running = True
        self.mu = threading.Lock()

    def stop(self, signum, frame):
        with self.mu:
            self.running = False

    def serve(self):
        signal.signal(signal.SIGTERM, self.stop)
        while self.running:
            pass
