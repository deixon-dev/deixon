import queue
import threading

from .settings import Settings
from .channel import SpoolChannel


class Server:
    def __init__(self, **kw):
        self.settings = Settings(**kw)
        self.channels = []
        self.tasks = queue.Queue()
        self.worker = threading.Thread(target=self.worker_loop)
        self.worker.start()

    def accept(self, sock):
        self.channels.append(SpoolChannel(self, sock, self.settings))

    def post_job(self, channel):
        self.tasks.put(channel)

    def execute(self, job):
        return job == b"bad"

    def worker_loop(self):
        while True:
            channel = self.tasks.get()
            channel.run_job()

    def run(self):
        while True:
            for channel in list(self.channels):
                if channel.ready():
                    channel.read_in()
