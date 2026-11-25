"""Fixture: conditionally-set attribute (Widget) vs unconditional (Plain)."""


class Widget:
    def __init__(self, enabled):
        self.enabled = enabled
        if enabled:
            self.state = {}

    def work(self):
        return len(self.state)

    def rebuild(self):
        self.state = {}
        return len(self.state)


class Plain:
    def __init__(self):
        self.state = {}

    def work(self):
        return len(self.state)
