"""The shapes of a message-courier client that the skeleton and the census got wrong."""

import threading
from collections import defaultdict, deque

BLATHER = 5            # a log level, not a size: never a bound
MAX_RETRIES = 3        # a size: a candidate bound

EXCEPTIONS = defaultdict(lambda: RuntimeError)   # module-level state, not a symbol


def _register(code):
    def wrap(cls):
        EXCEPTIONS[code] = cls
        return cls
    return wrap


class LinkState:
    UP = "UP"
    DIALING = "DIALING"
    DROPPED = "DROPPED"
    DOWN = "DOWN"


class CourierState:
    MISSED = "MISSED"
    UP = "UP"
    PAUSED = "PAUSED"


class Client:
    def __init__(self, debug=False):
        self._state = LinkState.DOWN
        self.state = CourierState.MISSED
        self.debug = debug
        self._queue = deque()
        self._lock = threading.Lock()

    def _make_state_change(self, state):
        # the state attribute is written through the parameter: its values are the callers' arguments
        if self.state == state:
            return
        self.state = state

    def _link_callback(self, state):
        self._state = state
        if state == LinkState.UP:
            self._make_state_change(CourierState.UP)
        elif state == LinkState.DROPPED:
            self._make_state_change(CourierState.MISSED)
        else:
            self._make_state_change(state=CourierState.PAUSED)

    def _call(self, request):
        # check-then-act: the state is checked, then the queue is appended to, with no lock held
        if self._state == LinkState.DOWN:
            return False
        elif self._state in (LinkState.DROPPED, LinkState.DIALING):
            return False
        self._queue.append(request)
        return True

    def _call_locked(self, request):
        # the same shape under the lock: not a check-then-act
        with self._lock:
            if self._state == LinkState.DOWN:
                return False
            self._queue.append(request)
        return True

    def _call_debug(self, request):
        # a check on configuration nothing writes after __init__: not a check-then-act
        if self.debug:
            return False
        self._queue.append(request)
        return True

    def get(self, path):
        return self._call(path)

    def stop(self):
        self._link_callback(LinkState.DOWN)
