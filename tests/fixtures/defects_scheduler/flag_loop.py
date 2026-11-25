"""A ``with`` re-entered straight after its exit: ``while True`` emits no line event of its own."""

import threading

_LOCK = threading.Lock()


def spin(box, n):
    while True:
        with _LOCK:  # @step enter
            box.append(len(box))
            if len(box) == n:
                return
