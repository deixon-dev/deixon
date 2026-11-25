"""Script entry: starts the package worker's drain on its own thread."""

import threading

from pkg.w import Worker

w = Worker()
t = threading.Thread(target=w.drain)
t.start()
t.join()
