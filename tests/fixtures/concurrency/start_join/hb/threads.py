"""Start/join fixture: writes ordered by a thread's start or join (good: no pair), and look-alikes that are not (bad)."""
import threading


class BoundStart:                       # good: written, then started through the attribute
    def __init__(self):
        self.x = None
        self.t = None

    def open(self):
        self.x = 1
        self.t = threading.Thread(target=self._run)
        self.t.start()

    def _run(self):
        print(self.x)


class Chained:                          # good: written, then a chained start
    def __init__(self):
        self.x = None

    def open(self):
        self.x = 1
        threading.Thread(target=self._run).start()

    def _run(self):
        print(self.x)


class RetryLoop:                        # good: a connect whose retry path joins through close()
    def __init__(self):
        self.x = None
        self.t = None

    def connect(self):
        while True:
            self.x = 1
            self.t = threading.Thread(target=self._run)
            self.t.start()
            if not self.ready():
                self.close()
                continue
            break

    def ready(self):
        return True

    def close(self):
        if self.x is not None:
            if self.t is not None:
                self.t.join()
            self.t = None

    def _run(self):
        print(self.x)


class JoinedAfter:                      # good: the second write comes after a guarded join in another method
    def __init__(self):
        self.x = None
        self.t = None

    def open(self):
        self.x = 1
        self.t = threading.Thread(target=self._run)
        self.t.start()

    def close(self):
        if self.t is not None:
            self.t.join()
        self.x = None

    def _run(self):
        print(self.x)


class LocalJoin:                        # good: a local thread joined before the write
    def __init__(self):
        self.x = None

    def work(self):
        t = threading.Thread(target=self._run)
        t.start()
        t.join()
        self.x = 2

    def _run(self):
        print(self.x)


class AfterStart:                       # bad: written after the start
    def __init__(self):
        self.x = None
        self.t = None

    def open(self):
        self.t = threading.Thread(target=self._run)
        self.t.start()
        self.x = 1

    def _run(self):
        print(self.x)


class OtherBranch:                      # bad: the write is in a branch that does not precede the start
    def __init__(self):
        self.x = None
        self.t = None

    def open(self, flag):
        if flag:
            self.x = 1
        else:
            self.t = threading.Thread(target=self._run)
            self.t.start()

    def _run(self):
        print(self.x)


class RetryNoJoin:                      # bad: the retry path goes round again with the old thread running
    def __init__(self):
        self.x = None
        self.t = None

    def connect(self):
        while True:
            self.x = 1
            self.t = threading.Thread(target=self._run)
            self.t.start()
            if not self.ready():
                continue
            break

    def ready(self):
        return True

    def _run(self):
        print(self.x)


class JoinTimeout:                      # bad: join(1.0) may return with the thread still running
    def __init__(self):
        self.x = None
        self.t = None

    def open(self):
        self.x = 1
        self.t = threading.Thread(target=self._run)
        self.t.start()

    def close(self):
        self.t.join(1.0)
        self.x = None

    def _run(self):
        print(self.x)


class JoinInStartFn:                    # bad (not handled): joined and written in the start function itself
    def __init__(self):
        self.x = None
        self.t = None

    def open(self):
        self.t = threading.Thread(target=self._run)
        self.t.start()
        self.t.join()
        self.x = 1

    def _run(self):
        print(self.x)


class TwoStarters:                      # bad: a second start site in another function
    def __init__(self):
        self.x = None

    def first(self):
        self.x = 1
        threading.Thread(target=self._run).start()

    def second(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        print(self.x)


class CalleeWrite:                      # bad (not handled): the write is in a function the starter calls
    def __init__(self):
        self.x = None
        self.t = None

    def open(self):
        self._set()
        self.t = threading.Thread(target=self._run)
        self.t.start()

    def _set(self):
        self.x = 1

    def _run(self):
        print(self.x)
