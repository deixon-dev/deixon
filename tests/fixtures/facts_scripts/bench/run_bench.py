"""A benchmark script: its thread builds its own client and stats (no __init__.py; nothing imports it)."""
import threading

from lib.core import Client, Stats


class Worker(threading.Thread):
    def run(self):
        client = Client()
        stats = Stats()
        client.stats = stats            # handed to the client before bump(): not provably private (publication rule)
        client.send(1)
        stats.bump()


if __name__ == "__main__":
    Worker().start()
