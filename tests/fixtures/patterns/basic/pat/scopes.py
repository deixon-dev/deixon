"""A release the scope performs: a ``with`` statement releases what was acquired on the object it made and
bound, on every exit path.

``good_scope_managed`` registers on the selector the ``with`` owns and returns early out of its body: the
``__exit__`` closes the selector, so no registration survives the early return. ``bad_scope_kept`` is the
same early exit with the selector made outside the ``with``: that one leaks, and must stay reported.

A scope frees on every exit path or it is not that release: ``bad_partial_scope`` (a release under an ``if``
in ``__exit__``) and ``bad_early_exit_scope`` (a release after an early ``return`` there) walk past it on one
path, so the skipped release in the body stands, while ``good_branching_scope``, whose both branches release,
does free every registration. A release loop is that release only when nothing in its body ahead of the release
can leave the turn: ``good_unconditional_loop_scope`` (``for fd in tags: unregister(fd)``, and ``Watched.close``)
frees every registration whenever the loop runs at all, while ``bad_continue_skip_scope`` and its ``break`` twin
jump past the release on the turn they take. Only a jump of the loop that holds the release is that skip: the
``continue``/``break`` of a loop nested ahead of the release
(``good_nested_loop_continue_scope``/``good_nested_loop_break_scope``) leaves the inner loop and the turn goes on
to the release, and a jump written after the release (``good_jump_after_release_scope``) leaves no turn short of it.
And the object is the one the ``with`` bound, not the name it bound
it to: ``bad_rebound_before_use`` registers through a name already given another object, while
``good_rebinding_after_use`` (a dead name reused) and ``good_alias_of_the_scope`` (``sc = w``) are still the
scope's own.
"""

from selectors import EVENT_WRITE, DefaultSelector


def good_scope_managed(sources, timeout):
    with DefaultSelector() as sel:
        for s in sources:
            sel.register(s.fileno(), EVENT_WRITE, key=s)
        for _ in range(2):
            ready = sel.select(timeout)
            if not ready:
                return []
        sel.unregister(sources[0].fileno())
        return list(sources)


def bad_scope_kept(sources, timeout):
    sel = DefaultSelector()
    for s in sources:
        sel.register(s.fileno(), EVENT_WRITE, key=s)
    if not sel.select(timeout):
        return []
    sel.unregister(sources[0].fileno())
    return list(sources)


class Watched:
    """A project class whose end releases what was registered on it: the scope owns it and closes it."""

    def __init__(self):
        self._tags = {}

    def register(self, fd, tag):
        self._tags[fd] = tag

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def close(self):
        for fd in list(self._tags):
            self.unregister(fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class RemoteSession:
    """Closing it does not undo what was written to the server, so the scope is not the release."""

    def __init__(self):
        self._open = True

    def put(self, url):
        self._url = url

    def delete(self, url):
        self._url = None

    def close(self):
        self._open = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def good_project_scope(fds, flag):
    """The scope's own end unregisters: a release, so the early return is not reported."""
    with Watched() as w:
        for fd in fds:
            w.register(fd, None)
        if flag:
            return None
        w.unregister(fds[0])
    return 1


def bad_remote_scope(ok, url):
    """The scope ends the session, not the write: the skipped delete is still a finding."""
    with RemoteSession() as s:
        s.put(url)
        if not ok:
            return None
        s.delete(url)
    return 1


class CloseNotCalled:
    """``close`` unregisters, but ``__exit__`` never calls it: the scope releases nothing."""

    def __init__(self):
        self._tags = {}

    def register(self, fd, tag):
        self._tags[fd] = tag

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def close(self):
        for fd in list(self._tags):
            self.unregister(fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DelOnly:
    """The release is only in ``__del__``, which a ``with`` does not run."""

    def __init__(self):
        self._tags = {}

    def register(self, fd, tag):
        self._tags[fd] = tag

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __del__(self):
        for fd in list(self._tags):
            self.unregister(fd)


def bad_close_not_called(flag):
    with CloseNotCalled() as w:
        w.register(1, None)
        if flag:
            return None
        w.unregister(1)
    return 1


def bad_del_only(flag):
    with DelOnly() as w:
        w.register(2, None)
        if flag:
            return None
        w.unregister(2)
    return 1


class PartialScope:
    """``close`` unregisters every registration, but ``__exit__`` reaches it on the clean path only: the
    exception path frees nothing, so the scope does not release what was registered on it on every exit path."""

    def __init__(self):
        self._tags = {}

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def close(self):
        for fd in list(self._tags):
            self.unregister(fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if exc[0] is None:
            self.close()
        return False


def bad_partial_scope(flag):
    """A scope that frees under an ``if`` in ``__exit__`` is a partially-releasing scope: the skipped
    ``unregister`` in the body is still a finding."""
    with PartialScope() as w:
        w.register(3)
        if flag:
            return None
        w.unregister(3)
    return 1


class EarlyReturnScope:
    """``__exit__`` returns before the release on the exception path: the release runs on one exit path only."""

    def __init__(self):
        self._tags = {}

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def close(self):
        for fd in list(self._tags):
            self.unregister(fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if exc[0] is not None:
            return False
        self.close()
        return False


def bad_early_exit_scope(flag):
    """``__exit__`` that returns first and releases after it frees on one path only: still a finding."""
    with EarlyReturnScope() as w:
        w.register(4)
        if flag:
            return None
        w.unregister(4)
    return 1


class BranchingScope:
    """Both branches of ``__exit__``'s ``if`` reach ``close``: no exit path skips the release."""

    def __init__(self):
        self._tags = {}

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def close(self):
        for fd in list(self._tags):
            self.unregister(fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if exc[0] is None:
            self.close()
        else:
            self.close()
        return False


def good_branching_scope(flag):
    """Every path through ``BranchingScope.__exit__`` unregisters, so the early return leaks nothing."""
    with BranchingScope() as w:
        w.register(5)
        if flag:
            return None
        w.unregister(5)
    return 1


def good_rebinding_after_use(flag):
    """The name is rebound only after its last use, so the registration was made on the object the ``with``
    owns: the scope releases it, and rebinding a dead name changes nothing."""
    with Watched() as w:
        w.register(6)
        if flag:
            return None
        w.unregister(6)
        w = None
    return 1


def good_alias_of_the_scope(flag):
    """``sc = w`` is the same object: a registration made through the alias is the scope's own."""
    with Watched() as w:
        sc = w
        sc.register(7)
        if flag:
            return None
        sc.unregister(7)
    return 1


def bad_rebound_before_use(other, flag):
    """``w = other`` first: the registration is made on an object the ``with`` does not own, so the scope does
    not release it and the skipped ``unregister`` is a finding."""
    with Watched() as w:
        w = other
        w.register(8)
        if flag:
            return None
        w.unregister(8)
    return 1


class ContinueSkipScope:
    """``__exit__`` releases in a loop that ``continue``s past the release on the exception path: that turn frees
    nothing, so the scope does not release what was registered on it on every exit path."""

    def __init__(self):
        self._tags = {}

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for fd in list(self._tags):
            if exc[0] is not None:
                continue
            self.unregister(fd)
        return False


def bad_continue_skip_scope(flag):
    """The release loop skips the release on one turn: the skipped ``unregister`` in the body is a finding."""
    with ContinueSkipScope() as w:
        w.register(9)
        if flag:
            return None
        w.unregister(9)
    return 1


class BreakSkipScope:
    """``__exit__``'s release loop ``break``s before the release on the exception path: the same partial scope,
    written with the other jump."""

    def __init__(self):
        self._tags = {}

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for fd in list(self._tags):
            if exc[0] is not None:
                break
            self.unregister(fd)
        return False


def bad_break_skip_scope(flag):
    """The ``break`` twin of ``bad_continue_skip_scope``: the loop leaves before the release, so the scope frees
    on one exit path only."""
    with BreakSkipScope() as w:
        w.register(10)
        if flag:
            return None
        w.unregister(10)
    return 1


class LoopScope:
    """``__exit__`` unregisters every registration in a loop with no jump in it: the loop's every turn releases,
    so the scope frees what was registered on it on every exit path."""

    def __init__(self):
        self._tags = {}

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for fd in list(self._tags):
            self.unregister(fd)
        return False


def good_unconditional_loop_scope(flag):
    """A release loop that skips nothing runs its release on every turn, so the scope's own end frees whatever the
    skipped ``unregister`` in the body left behind: nothing is reported."""
    with LoopScope() as w:
        w.register(11)
        if flag:
            return None
        w.unregister(11)
    return 1


class NestedContinueScope:
    """``__exit__`` unregisters every registration in a loop whose inner loop ``continue``s on some turns. The jump
    leaves the inner loop only, so the outer turn goes on to the release: the scope frees on every exit path."""

    def __init__(self):
        self._tags = {}
        self._steps = ()

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for fd in list(self._tags):
            for step in self._steps:
                if step == fd:
                    continue
            self.unregister(fd)
        return False


def good_nested_loop_continue_scope(flag):
    """The inner loop's ``continue`` skips a step of that loop, not the release: the scope's own end frees every
    registration, so the skipped ``unregister`` in the body is not a finding."""
    with NestedContinueScope() as w:
        w.register(12)
        if flag:
            return None
        w.unregister(12)
    return 1


class NestedBreakScope:
    """The ``break`` twin of ``NestedContinueScope``: leaving the inner loop early is not leaving the loop that
    holds the release, which still runs its release on that turn."""

    def __init__(self):
        self._tags = {}
        self._steps = ()

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for fd in list(self._tags):
            for step in self._steps:
                if step == fd:
                    break
            self.unregister(fd)
        return False


def good_nested_loop_break_scope(flag):
    """The inner ``break`` ends the step loop, and the outer turn still reaches the release: nothing is reported."""
    with NestedBreakScope() as w:
        w.register(13)
        if flag:
            return None
        w.unregister(13)
    return 1


class JumpAfterReleaseScope:
    """``__exit__`` unregisters each registration and only then looks at the exception: the ``break`` is written
    after the release, so no turn leaves the loop before it."""

    def __init__(self):
        self._tags = {}

    def register(self, fd):
        self._tags[fd] = None

    def unregister(self, fd):
        self._tags.pop(fd, None)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for fd in list(self._tags):
            self.unregister(fd)
            if exc[0] is not None:
                break
        return False


def good_jump_after_release_scope(flag):
    """The loop's jump comes after its release: every turn that starts releases, so the skipped ``unregister`` in
    the body is not a finding."""
    with JumpAfterReleaseScope() as w:
        w.register(14)
        if flag:
            return None
        w.unregister(14)
    return 1

