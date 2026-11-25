import inspect
import shared


def setup(copies):
    return {"s": shared.Shared()}


def workers(ctx, threads):
    return {t: ctx["s"].call for t in threads}


def points():
    path = inspect.getsourcefile(shared)
    lines = open(path).read().splitlines()
    idx = [i + 1 for i, l in enumerate(lines) if l.strip().startswith("self.n")][1:]   # skip __init__
    return {(path, idx[0]): "reset", (path, idx[1]): "incr", (path, idx[2]): "incr2"}


def check(ctx, results):
    bad = {t: r for t, r in results.items() if r != 2}
    return f"calls returned {bad}, expected 2 each" if bad else None
