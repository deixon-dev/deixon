"""A marked call spread over several lines (a lock recipe's create call has this shape)."""


def make(a, b):
    return a + b


def work(log):
    value = make(1,
                 2)
    log.append(value)
    return value
