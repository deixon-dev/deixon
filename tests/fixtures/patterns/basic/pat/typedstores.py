"""Stores that live in the type rather than in one ``__init__``: the three shapes a reader gets wrong when
it looks at a single function's stores instead of the whole type.

Each ``good_*`` method reads an attribute some store in the type always makes, so the read cannot raise
``AttributeError``. The subscriber is a subclass in the first case, the same class through a helper call in
the second, and the class body in the third.
"""


class BasePool:
    """The base ``__init__`` stores ``_open_implicit`` unconditionally."""

    def __init__(self, open_implicit):
        self._open_implicit = False
        self._opened = open_implicit

    def close(self):
        self._opened = False


class Pool(BasePool):
    def __init__(self, conninfo, open_implicit=None):
        super().__init__(open_implicit)
        if open_implicit is None:
            self._open_implicit = True
        self._conninfo = conninfo

    def good_open_mode(self):
        return self._open_implicit


class Registry:
    """Both branches of ``__init__`` store ``_own_state``: one directly, one through ``clear()``."""

    def __init__(self, template):
        self._template = template
        if template is not None:
            self._own_state = False
        else:
            self.clear()

    def clear(self):
        self._own_state = True
        self._template = None

    def good_state(self):
        return self._own_state


class TimestampLoader:
    """A class attribute is a store on every instance, whatever ``__init__`` does."""

    _re_format = None

    def __init__(self, style):
        self._style = style
        if style == "P":
            self._re_format = "%d/%m/%Y"

    def good_format(self):
        return self._re_format


class Conn:
    """The sibling branch calls a helper that calls itself in a branch. Nothing guarantees the store, so the read
    is still reported; the point here is that the analysis terminates on it."""

    def __init__(self, ok):
        if ok:
            self._sock = 1
        else:
            self.reconnect()

    def reconnect(self):
        if self._probe():
            self._sock = 2
        else:
            self.reconnect()

    def _probe(self):
        return False

    def bad_read(self):
        return self._sock


class Annotated:
    """A bare annotation defines nothing: there is no class attribute to fall back on."""

    _conn: object

    def __init__(self, url):
        self._url = url
        if url:
            self._conn = url

    def bad_conn(self):
        return self._conn


class Peer:
    def reset(self):
        self._state = 0


class Node:
    """``else: peer.reset()`` stores the *peer's* state, not this node's: the sibling branch stores nothing here.
    The peer is typed, so the call resolves and the receiver is what decides it."""

    def __init__(self, peer: Peer, fresh):
        self._peer = peer
        if fresh:
            self._state = 1
        else:
            peer.reset()

    def bad_state(self):
        return self._state


class Cache:
    """The sibling branch calls a helper that only *conditionally* calls the storing method: nothing settles the
    store, so the read is still reported."""

    def __init__(self, flag, other):
        self._other = other
        if flag:
            self._slot = 1
        else:
            self.maybe_reset(other)

    def maybe_reset(self, other):
        if other:
            self.reset()

    def reset(self):
        self._slot = 0

    def bad_slot(self):
        return self._slot



class EarlyReturnHelper:
    """The helper returns before it calls the storing method: on that path nothing is stored."""

    def __init__(self, flag, other):
        self._other = other
        if flag:
            self._slot = 1
        else:
            self.maybe_reset(other)

    def maybe_reset(self, other):
        if not other:
            return
        self.reset()

    def reset(self):
        self._slot = 0

    def bad_slot(self):
        return self._slot


class FastPath:
    """The base ``__init__`` returns before it stores on one path: the subclass's conditional store is not the
    only one, but nothing guarantees either, so the read is still reported."""

    def __init__(self, mode):
        self._mode = mode
        if mode == "fast":
            return
        self._slug = None


class FastChild(FastPath):
    def __init__(self, mode, url):
        super().__init__(mode)
        if url:
            self._slug = url

    def bad_slug(self):
        return self._slug


class Validated:
    """A validation ``raise`` in ``__init__``: when it fires no instance exists, so the store that follows sets
    the attribute on every object that reaches a reader."""

    def __init__(self, url):
        if not url:
            raise ValueError("url required")
        self._conn = url

    def good_conn(self):
        return self._conn


class HelperRaises:
    """A helper that raises before it stores: the object is alive after the raise, and the store may not have run."""

    def __init__(self, flag, other):
        self._other = other
        if flag:
            self._slot = 1
        else:
            self.maybe(other)

    def maybe(self, other):
        if not other:
            raise LookupError("no other")
        self._slot = 0

    def bad_slot(self):
        return self._slot


class Defaults:
    """The base ``__init__`` stores ``_conn`` unconditionally, for the subclasses that run it."""

    def __init__(self):
        self._conn = None


class OwnInit(Defaults):
    """This ``__init__`` never calls the base's, so the base's store runs on no construction of this type: the
    attribute is unset on the objects the reader is called on."""

    def __init__(self, url):
        if url:
            self._conn = url

    def bad_conn(self):
        return self._conn


class BranchSuper(Defaults):
    """``super().__init__()`` runs on one branch only: the base's store is no guarantee on the other."""

    def __init__(self, flag, url):
        if flag:
            super().__init__()
        else:
            self._mode = "lazy"
        if url:
            self._conn = url

    def bad_conn(self):
        return self._conn


class ChainSuper(Defaults):
    """``super().__init__()`` runs on every path, so the base's unconditional store settles the attribute."""

    def __init__(self, url, flag):
        super().__init__()
        if url:
            self._conn = url

    def good_conn(self):
        return self._conn


class RouteBase:
    """The base ``__init__`` stores ``_route`` unconditionally."""

    def __init__(self, route):
        self._route = route


class GuardedBeforeSuper(RouteBase):
    """A conditional before ``super().__init__()`` that cannot leave the constructor early, including a nested
    validation raise on one branch: the base store still runs on every instance."""

    def __init__(self, route, fast, mode):
        if fast and mode:
            if route is None:
                raise ValueError("route required")
            route = route.strip()
        super().__init__(route)
        if fast:
            self._route = route

    def good_route(self):
        return self._route


class LoopedBeforeSuper(RouteBase):
    """A loop and a ``try`` before ``super().__init__()``, neither returning early: the base store still runs."""

    def __init__(self, route, steps):
        for step in steps:
            route = step
        try:
            self._draft = route
        except AttributeError:
            pass
        super().__init__(route)
        if steps:
            self._route = route

    def good_loop_route(self):
        return self._route


class PlainBase:
    """A base that does not store ``_token``: the subclass's conditional store is still the only one."""

    def __init__(self):
        self._ready = False


class ConditionalBeforeSuper(PlainBase):
    """Control: the base does not store ``_token``, so the conditional store before ``super()`` is still a
    finding even when the conditional no longer hides the call."""

    def __init__(self, token, flag):
        if flag:
            self._token = token
        super().__init__()

    def bad_token(self):
        return self._token


class ReturnBeforeSuper(RouteBase):
    """Control: an early ``return`` before ``super().__init__()`` leaves a live instance without the base
    store, so the base store is not unconditional and the read is still reported."""

    def __init__(self, route, flag, skip):
        if skip:
            return
        super().__init__(route)
        if flag:
            self._route = route

    def bad_return_route(self):
        return self._route
