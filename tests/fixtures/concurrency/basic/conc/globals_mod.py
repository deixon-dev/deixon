import threading

CACHE = {}
hits = 0
LIMIT = 10


def start():
    threading.Thread(target=fill).start()


def fill():
    CACHE["k"] = 1


def lookup(k):
    return CACHE.get(k), LIMIT


def count():
    global hits
    hits += 1
