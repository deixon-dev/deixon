# -*- coding: latin-1 -*-
import threading

NAME = "café"


class Box:
    def __init__(self):
        self.lock = threading.Lock()
        self.n = 0

    def bump(self):
        self.n += 1
