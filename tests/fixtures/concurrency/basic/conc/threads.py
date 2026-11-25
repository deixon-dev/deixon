import _thread
import threading
from concurrent.futures import ThreadPoolExecutor


def work():
    return 1


def tick():
    return 2


def low():
    return 3


def main():
    threading.Thread(target=work).start()
    threading.Timer(1.0, tick).start()
    ThreadPoolExecutor().submit(work)
    _thread.start_new_thread(low, ())
    return sorted([3, 1], key=tick)
