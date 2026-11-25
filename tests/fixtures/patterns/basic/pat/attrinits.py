"""Attributes stored in __init__ only under a condition, read bare in other methods."""


class Stepper:
    def __init__(self, config):
        self.printer = config.get_printer()
        if config.has_section('extra'):
            self.mcu_enable = config.get('enable_pin')

    def bad_motor_enable(self, enable):
        if self.mcu_enable is not None:
            self.mcu_enable.set_digital(enable)

    def good_caught(self, enable):
        try:
            return self.mcu_enable.set_digital(enable)
        except AttributeError:
            return None


class Either:
    def __init__(self, flag):
        if flag:
            self.mode = 'a'
        else:
            self.mode = 'b'

    def good_read(self):
        return self.mode


class Fallback:
    def __init__(self, primary):
        try:
            primary.check()
        except ConnectionError:
            self.conn = primary.spare()

    def bad_use(self):
        return self.conn.ping()

    def good_caught(self):
        try:
            return self.conn.ping()
        except AttributeError:
            return None


class Collector:
    def __init__(self, items):
        for it in items:
            self.last = it

    def bad_last(self):
        return self.last


class Lookup:
    """An endstop-phase shape. Every exit of the loop stores ``phases``."""
    def __init__(self, drivers, config):
        for d in drivers:
            if config.has(d):
                self.phases = d.steps * 4
                break
        else:
            self.phases = config.default

    def good_phases(self):
        return self.phases // 4


class WhileLookup:
    def __init__(self, queue):
        while queue:
            item = queue.pop()
            if item:
                self.found = item
                break
        else:
            self.found = None

    def good_found(self):
        return self.found


class NoBreak:
    def __init__(self, items):
        for it in items:
            self.seen = it
        else:
            self.seen = None

    def good_seen(self):
        return self.seen


class EarlyBreak:
    def __init__(self, items):
        for it in items:
            if it is None:
                break
            self.first = it
            break
        else:
            self.first = None

    def bad_first(self):
        return self.first


class ElseSkips:
    def __init__(self, items):
        for it in items:
            if it:
                self.pick = it
                break
        else:
            self.other = None

    def bad_pick(self):
        return self.pick


class SiblingStore:
    def __init__(self, items):
        for it in items:
            if it:
                self.choice = it
            else:
                break
        else:
            self.choice = None

    def bad_choice(self):
        return self.choice


class NestedBreak:
    def __init__(self, rows):
        for row in rows:
            for cell in row:
                self.cell = cell
                break
            if row:
                break
        else:
            self.cell = None

    def bad_cell(self):
        return self.cell


class NestedGood:
    """An inner loop's own break leaves only the inner loop."""
    def __init__(self, rows):
        for row in rows:
            for cell in row:
                if not cell:
                    break
            self.row = row
            break
        else:
            self.row = None

    def good_row(self):
        return self.row
