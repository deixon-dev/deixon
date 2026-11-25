"""create-without-cleanup: positives and negatives."""


def process(work):
    return [work]


class NoNodeError(Exception):
    pass


class NodeExistsError(Exception):
    pass


class Queue(object):
    def __init__(self, client, path):
        self.client = client
        self._lock_path = path + "/locks"
        self._entries_path = path + "/entries"

    def bad_take(self, id_):
        try:
            self.client.create("{path}/{id}".format(path=self._lock_path, id=id_), ephemeral=True)
            value = self.client.get("{path}/{id}".format(path=self._entries_path, id=id_))
        except (NoNodeError, NodeExistsError):
            return None
        return (id_, value)

    def good_take(self, id_):
        try:
            self.client.create("{path}/{id}".format(path=self._lock_path, id=id_), ephemeral=True)
        except NodeExistsError:
            return None
        try:
            value = self.client.get("{path}/{id}".format(path=self._entries_path, id=id_))
        except NoNodeError:
            self.client.delete("{path}/{id}".format(path=self._lock_path, id=id_))
            return None
        return (id_, value)

    def good_create_only(self, id_):
        # nothing after the create can raise inside the try
        try:
            self.client.create("{path}/{id}".format(path=self._lock_path, id=id_))
        except NodeExistsError:
            return False
        return True

    def release(self, id_):
        self.client.delete("{path}/{id}".format(path=self._lock_path, id=id_))


def bad_early_return(lock, work):
    lock.acquire()
    if not work:
        return None
    result = process(work)
    lock.release()
    return result


def good_finally(lock, work):
    lock.acquire()
    try:
        if not work:
            return None
        return process(work)
    finally:
        lock.release()


def good_with(path):
    with open(path) as f:
        return f.read()


def good_every_exit(lock, work):
    lock.acquire()
    if not work:
        lock.release()
        return None
    result = process(work)
    lock.release()
    return result


def good_nonblocking(lock, work):
    got = lock.acquire(False)
    if not got:
        return None
    result = process(work)
    lock.release()
    return result


def bad_open_swallow(path, parse):
    f = open(path)
    try:
        data = parse(f.read())
    except ValueError:
        return None
    f.close()
    return data


def good_unpaired(client, path):
    # no release anywhere in sight: ownership is handed on, nothing to compare against
    try:
        client.create(path)
        client.set(path, b"x")
    except NodeExistsError:
        return False
    return True


class Entries(object):
    def __init__(self, client, path):
        self.client = client
        self._items_path = path + "/items"
        self._stale_path = path + "/stale"

    def good_unrelated_delete(self, id_):
        # the class deletes, but only under another path: the create has no visible pair
        try:
            self.client.create(self._items_path + "/" + id_)
            self.client.set(self._items_path, b"x")
        except NodeExistsError:
            return None
        return id_

    def purge(self):
        self.client.delete(self._stale_path)


def good_closed_before_return(path, parse):
    # the first file is closed before the early return; the second open is a new acquisition
    f = open(path)
    lines = f.readlines()
    f.close()
    if not lines:
        return None
    f = open(path, "w")
    f.write(parse(lines))
    f.close()
    return lines


class DeviceError(Exception):
    pass


def good_handler_closes(path, check):
    # every early raise is of DeviceError, and the enclosing handler for DeviceError closes both files
    # (a false positive before the handler was read)
    f = None
    g = None
    try:
        try:
            f = open(path, "rb")
        except EnvironmentError:
            raise DeviceError("cannot open")
        g = open(path, "rb")
        if not check(path):
            raise DeviceError("not a device")
        g.close()
        return f
    except DeviceError:
        if f is not None:
            f.close()
        if g is not None:
            g.close()
        raise


def bad_handler_misses(path, check):
    # the handler closes the file, but catches only DeviceError: the ValueError escapes with the file open
    g = None
    try:
        g = open(path, "rb")
        if not check(path):
            raise ValueError("bad contents")
        data = g.read()
        g.close()
        return data
    except DeviceError:
        if g is not None:
            g.close()
        raise
