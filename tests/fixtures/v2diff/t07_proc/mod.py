"""Multiprocessing: process contexts, queues, shared memory shapes."""

import multiprocessing


def worker(q, counter):
    while True:
        job = q.get()
        if job is None:
            return
        with counter.get_lock():
            counter.value += 1


def main():
    q = multiprocessing.Queue()
    counter = multiprocessing.Value("i", 0)
    p = multiprocessing.Process(target=worker, args=(q, counter))
    p.start()
    q.put(1)
    q.put(None)
    p.join()
    return counter.value
