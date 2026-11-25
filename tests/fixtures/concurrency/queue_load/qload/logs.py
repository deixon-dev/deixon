"""A queue handed on by a plain load, drained by a worker thread (a queue logger's shape)."""
import queue
import threading


class Handler:
    def __init__(self, q):
        self.q = q

    def emit(self, record):
        self.q.put_nowait(record)


class Listener:
    def __init__(self):
        self.bg_queue = queue.Queue()
        self.bg_thread = threading.Thread(target=self._bg_thread)
        self.bg_thread.start()

    def _bg_thread(self):
        while True:
            record = self.bg_queue.get(True)
            if record is None:
                break


def setup():
    ql = Listener()
    return Handler(ql.bg_queue)


class Restarting:
    """The same, but ``stop`` rebinds the queue: a real conflict with the worker's load."""
    def __init__(self):
        self.jobs = queue.Queue()
        self.worker = threading.Thread(target=self._run)
        self.worker.start()

    def _run(self):
        while True:
            job = self.jobs.get()
            if job is None:
                break

    def stop(self):
        self.jobs.put(None)
        self.worker.join()
        self.jobs = queue.Queue()

    def handle(self):
        return Handler(self.jobs)
