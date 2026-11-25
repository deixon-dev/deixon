"""ctypes foreign functions: external targets with GIL-release shapes."""

import ctypes
import threading


class Native:
    def __init__(self):
        self.lib = ctypes.CDLL("libm.so.6")
        self.mu = threading.Lock()
        self.last = 0.0

    def hypot(self, x, y):
        with self.mu:
            out = self.lib.hypot(x, y)
            self.last = out
            return out
