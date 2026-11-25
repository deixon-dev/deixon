"""Registration-rule fixture: a reader thread drains a handler table; clients write, then register a handler (good: no
pair against the thread), and look-alikes that are not ordered (bad)."""
import threading


class Reader:
    def __init__(self):
        self.lock = threading.Lock()
        self.handlers = {}

    def start(self):
        threading.Thread(target=self._bg).start()

    def _bg(self):
        while 1:
            name = self._pull()
            with self.lock:
                hdl = self.handlers.get(name, self.default)
            hdl(name)

    def _pull(self):
        return "x"

    def default(self, p):
        pass

    def register(self, cb, name):
        with self.lock:
            self.handlers[name] = cb


class Late:                             # good: a ClockSync.connect shape
    def __init__(self):
        self.x = None

    def connect(self, reader: Reader):
        self.x = 1
        reader.register(self._h, "late")

    def _h(self, p):
        print(self.x)
        self.x = 2


class AfterReg:                         # bad: written after the registration
    def __init__(self):
        self.x = None

    def connect(self, reader: Reader):
        reader.register(self._h, "after")
        self.x = 1

    def _h(self, p):
        print(self.x)
        self.x = 2


class TwoPlaces:                        # bad: also registered by another method
    def __init__(self):
        self.x = None

    def connect(self, reader: Reader):
        self.x = 1
        reader.register(self._h, "two")

    def again(self, reader: Reader):
        reader.register(self._h, "two-b")

    def _h(self, p):
        print(self.x)
        self.x = 2


class InCallee:                         # bad: the registration is in a callee of connect
    def __init__(self):
        self.x = None

    def connect(self, reader: Reader):
        self.x = 1
        self._reg(reader)

    def _reg(self, reader: Reader):
        reader.register(self._h, "callee")

    def _h(self, p):
        print(self.x)
        self.x = 2


class InLoop:                           # bad: the write and the registration share a loop
    def __init__(self):
        self.x = None

    def connect(self, reader: Reader):
        while True:
            self.x = 1
            reader.register(self._h, "loop")
            if reader.lock:
                break

    def _h(self, p):
        print(self.x)
        self.x = 2


class SelfDrain:                        # bad: its own thread drains its table and also calls the handler directly
    def __init__(self):
        self.x = None
        self.lock = threading.Lock()
        self.handlers = {}

    def start(self):
        threading.Thread(target=self._bg).start()

    def _bg(self):
        while 1:
            with self.lock:
                hdl = self.handlers.get("n", self._default)
            hdl("n")
            self._h("direct")

    def _default(self, p):
        pass

    def register(self, cb, name):
        with self.lock:
            self.handlers[name] = cb

    def connect(self):
        self.x = 1
        self.register(self._h, "self")

    def _h(self, p):
        print(self.x)
        self.x = 2
