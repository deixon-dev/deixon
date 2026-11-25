"""A stand-in client for a coordination service (tests/test_confirm_variables.py). Written for the
tests; never imported or run: confirm.py reads it with ast and dis only."""


class ZkClient:
    def __init__(self):
        self._sent = []

    def get(self, path):
        return self._send("get", path)

    def set(self, path, value):
        return self._send("set", path, value)

    def _send(self, *args):
        self._sent.append(args)
        return 0
