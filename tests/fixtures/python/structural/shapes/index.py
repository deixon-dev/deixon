from typing import Optional


class Users:
    def __init__(self):
        self.by_id = {}
        self.by_name = {}

    def add(self, uid, name):
        self.by_id[uid] = name
        self.by_name[name] = uid

    def rename(self, uid, name):
        self.by_id[uid] = name


class Cache:
    def __init__(self):
        self.hits = {}
        self.misses = {}

    def hit(self, k):
        self.hits[k] = True


class Ledger:
    """Every entry is in exactly one account."""

    def __init__(self):
        self.total = 0


class Plain:
    def __init__(self):
        self.items = []

    def push(self, x):
        self.items.append(x)


class Node:
    parent: Optional["Node"]

    def __init__(self, parent=None):
        self.parent = parent
