"""Fixture: orphan / public / callback / thread-target private functions."""

import threading


def _orphan():
    return 1


def public():
    return 2


def _cb():
    return 3


SINK = {}


def configure(handler=None):
    SINK["h"] = handler


def register():
    configure(handler=_cb)


def _runner():
    return 4


def boot():
    threading.Thread(target=_runner).start()


def _mid():
    return _dead() + 1


def _dead():
    return 0


def public2():
    return _help() + 1


def _help():
    return 5
