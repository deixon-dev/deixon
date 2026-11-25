# A Python 2 module: it does not parse under Python 3 as it is.
import threading
import codec
from session import Session

MASK = 0xffffffffL
MODE = 0644


class Link (threading.Thread):

    def __init__(self, sock):
        threading.Thread.__init__(self, target=self._loop)
        self.sock = sock
        self.active = True
        self.lock = threading.Lock()
        self.sessions = {}
        self.ready = False

    def _loop(self):
        while self.active:
            try:
                kind, m = codec.read(self.sock)
            except IOError, e:
                print >>sys.stderr, 'read failed', `e`
                self.active = False
                continue
            if kind <> 0 and self._handlers.has_key(kind):
                self._handlers[kind](self, m)
            elif self._session_handlers.has_key(kind):
                sess = self.sessions[m]
                self._session_handlers[kind](sess, m)
            else:
                print 'unknown kind', kind

    def _on_open(self, m):
        self.lock.acquire()
        self.sessions[m] = Session(self)
        self.lock.release()

    def _on_ready(self, m):
        self.ready = True

    def _on_close(self, m):
        raise IOError, 'closed by peer'

    _handlers = {
        1: _on_open,
        2: _on_ready,
        3: _on_close,
        }

    _session_handlers = {
        10: Session._on_data,
        11: Session._on_eof,
        }
