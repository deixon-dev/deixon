"""Reproduction harness for Wait.tla's deadlock (run by deixon_engine.repro)."""
from dxshim.scheduler import locate

from waitapp import result


def setup(copies):
    return {"r": result.Result()}


def workers(ctx, threads):
    fns = {"setter": ctx["r"].set, "waiter": ctx["r"].wait}
    return {t: fns[t] for t in threads}


def points():
    import inspect
    lines = inspect.getsource(result).splitlines()
    path = inspect.getsourcefile(result)
    with_lines = [i for i, l in enumerate(lines, start=1) if "with self._cond" in l]
    return {(path, with_lines[0]): "set", (path, with_lines[1]): "wait"}


def check(ctx, results):
    return None
