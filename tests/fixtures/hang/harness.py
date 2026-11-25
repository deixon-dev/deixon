import os
from lostwakeup import Result
import lostwakeup


def setup(copies):
    mode = os.environ.get("DXE_FIXED")
    return {"r": Result(fixed="broken" if mode == "broken" else mode == "1")}


def workers(ctx, threads):
    return {"setter": ctx["r"].set, "waiter": ctx["r"].wait}


def points():
    import inspect
    path = inspect.getsourcefile(lostwakeup)
    lines = open(path).read().splitlines()
    def at(func):
        start = next(i for i, l in enumerate(lines) if l.strip().startswith(f"def {func}("))
        return path, next(i for i in range(start, len(lines)) if "with self._cond" in lines[i]) + 1
    return {at("set"): "set", at("wait"): "wait"}


def check(ctx, results):
    return None
