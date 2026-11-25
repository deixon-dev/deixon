"""Reproduction harness for Counting.tla's AllCounted (run by deixon_engine.repro)."""
import inspect

from counterapp import counter


def setup(copies):
    return {"c": counter.Counter()}


def workers(ctx, threads):
    return {t: ctx["c"].incr for t in threads}


def points():
    # the composition's steps are the interface's operators (TLC labels them C!CRead, C!CWrite)
    path = inspect.getsourcefile(counter)
    lines = open(path).read().splitlines()
    at = {l.strip(): i for i, l in enumerate(lines, start=1)}
    return {(path, at["v = self.val"]): "cread", (path, at["self.val = v + 1"]): "cwrite"}


def check(ctx, results):
    done = len(results)
    return None if ctx["c"].val == done else f"{done} calls returned but the counter is {ctx['c'].val}: lost update"
