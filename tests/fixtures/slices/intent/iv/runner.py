import threading

from iv.plain import Box


def start(box: Box):
    t = threading.Thread(target=box.drain)
    t.start()
    return t
