class Loops:
    """Paths that leave or go round a loop, and one that returns early, for ``switch_window``.

    ``drain``: from the loop body to the statement after the loop, the only path runs through the
    ``for`` loop's back-edge. ``spin``: one line the ``while`` loop runs again (a same-line window is
    one pass, so it is empty; round trips go through ``_switch_wrap``). ``guard`` and
    ``guard_in_loop``: the line in the ``if ...: return`` arm never reaches the statement after the
    ``if``.
    """

    def __init__(self):
        self.items = []
        self.total = 0
        self.flag = False

    def drain(self):
        for x in self.items:
            self.total = x
        self.flag = True

    def spin(self):
        while self.flag:
            self.total += 1

    def guard(self, item):
        if self.flag:
            self.total = 0
            return False
        self.items.append(item)
        return True

    def guard_in_loop(self, item):
        while self.flag:
            if self.total:
                self.total = 0
                return False
            self.items.append(item)
        return True
