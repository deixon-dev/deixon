"""late-binding-closure-in-loop: positives and negatives."""

import functools


class Async(object):
    def __init__(self, queue):
        self._queue = queue
        self._callbacks = []

    def bad_set(self):
        for callback in self._callbacks:
            self._queue.put(lambda: callback(self))

    def good_set_partial(self):
        for callback in self._callbacks:
            self._queue.put(functools.partial(callback, self))

    def good_set_default(self):
        for callback in self._callbacks:
            self._queue.put(lambda callback=callback: callback(self))

    def good_called_now(self):
        for callback in self._callbacks:
            (lambda: callback(self))()


def bad_nested_def(names, registry):
    handlers = []
    for name in names:
        def handler():
            return registry[name]
        handlers.append(handler)
    return handlers


def bad_stored(items, obj):
    i = 0
    while i < len(items):
        value = items[i]
        obj.hook = lambda: value
        i += 1


def good_sorted_key(rows, columns):
    out = []
    for col in columns:
        out.append(sorted(rows, key=lambda r: r[col]))
    return out


def good_returned(items, wanted):
    for item in items:
        if item == wanted:
            return lambda: item
    return None


def good_no_loop_name(items, out, prefix):
    for item in items:
        out.append(lambda: prefix)
