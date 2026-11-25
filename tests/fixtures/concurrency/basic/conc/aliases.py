"""Writes made through a local alias of an attribute."""
import queue


class Pumps:
    def __init__(self):
        self.a = queue.Queue()
        self.b = queue.Queue()
        self.d = {}
        self.workers = []

    def stop_both(self):
        for q in (self.a, self.b):                 # q aliases self.a, then self.b
            q.put(None)

    def put_one(self):
        q = self.a                                 # q aliases self.a
        q.put(1)

    def store(self, k, v):
        d = self.d
        d[k] = v                                   # a subscript store through the alias

    def join_all(self):
        for w in self.workers:                     # w is an element, not the container
            w.clear()                              # mutates the element, not self.workers

    def param(self, q):
        q.put(2)                                   # a parameter: not an alias of any attribute

    def param_or_attr(self, q, flag):
        if flag:
            q = self.a                             # sometimes the attribute, sometimes the caller's queue
        q.put(4)                                   # so not known to write self.a

    def rebound(self, flag):
        q = self.a
        if flag:
            q = queue.Queue()                      # one binding is not an attribute: unknown
        q.put(3)
