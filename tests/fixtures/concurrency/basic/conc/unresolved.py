class Widget:
    def frobnicate(self):
        return 1


def use(cb, thing):
    cb()
    thing.frobnicate()
    len([1])
    w = Widget()
    return w.frobnicate()
