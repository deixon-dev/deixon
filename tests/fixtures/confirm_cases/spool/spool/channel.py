import threading

from .settings import Settings


class SpoolChannel:
    def __init__(self, server, sock, settings: Settings):
        self.server = server
        self.sock = sock
        self.settings = settings
        self.jobs = []
        self.jobs_lock = threading.Lock()
        self.closing = False
        self.drain_then_close = False
        self.pending_out_len = 0

    def ready(self):
        # We may read more jobs only if the channel is not closing, not draining before a close, has not too
        # many tasks queued, and has no output pending
        return not (
            self.closing
            or self.drain_then_close
            or len(self.jobs) > self.settings.job_lookahead
            or self.pending_out_len
        )

    def read_in(self):
        data = self.sock.recv(self.settings.read_bytes)
        if data:
            self.queue_job(data)

    def queue_job(self, data):
        if not data:
            return False
        with self.jobs_lock:
            self.jobs.append(data)
            if len(self.jobs) == 1:
                self.server.post_job(self)
        return True

    def run_job(self):
        with self.jobs_lock:
            job = self.jobs[0]
        close_on_finish = self.server.execute(job)
        if close_on_finish:
            with self.jobs_lock:
                self.drain_then_close = True
                self.jobs = []
        else:
            with self.jobs_lock:
                self.jobs.pop(0)
