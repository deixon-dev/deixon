"""Executor tasks held in locals, and project ``Thread`` subclasses the type solver cannot resolve, start contexts.
Small trees are written here; ``tests/fixtures/java/unresolved_thread`` is a dispatcher whose constructor builds a
``Thread`` subclass with ``this`` and hands it to an executor, where the subclass's collaborators and the executor
come from a library missing from the tree, so the solver leaves the subclass unqualified."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
UNRESOLVED = Path(__file__).parent / "fixtures" / "java" / "unresolved_thread"

TASKS = """package t;

import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;

public class Tasks {
    int n;
    ExecutorService pool;

    public void lambda() {
        Runnable r = () -> { n = 1; };
        CompletableFuture.runAsync(r);
    }

    void work() {
        n = 2;
    }

    public void ref() {
        Runnable r = this::work;
        pool.execute(r);
    }

    public void mixed(Runnable given) {
        Runnable r = () -> { n = 3; };
        if (given != null) {
            r = given;
        }
        pool.execute(r);
    }
}
"""

SUB = """package t;

public class Owner {
    Worker w;

    public Owner() {
        w = new Worker(this);
    }
}

class Worker extends Thread {
    Owner o;

    Worker(Owner o) {
        this.o = o;
    }

    public void run() {
    }
}
"""


def _starts(tmp_path, text, name):
    root = tmp_path / "tree"
    src = root / "src" / "main" / "java" / "t"
    src.mkdir(parents=True)
    (src / name).write_text(text)
    return {(s["function"], tuple(s["targets"])) for s in extract(root)["starts"]}


def test_a_lambda_held_in_a_local_is_the_async_start_s_task(tmp_path):
    starts = _starts(tmp_path, TASKS, "Tasks.java")
    lam = [t for f, t in starts if f == "t.Tasks.lambda"]
    assert len(lam) == 1 and lam[0][0].startswith("t.Tasks.lambda$lambda@11:")


def test_a_local_that_may_hold_another_task_starts_nothing(tmp_path):
    starts = _starts(tmp_path, TASKS, "Tasks.java")
    assert not [t for f, t in starts if f == "t.Tasks.mixed"]


def test_a_method_reference_held_in_a_local_is_the_executor_s_task(tmp_path):
    starts = _starts(tmp_path, TASKS, "Tasks.java")
    assert ("t.Tasks.ref", ("t.Tasks.work",)) in starts


def test_an_unresolved_thread_subclass_is_started_by_its_owner_s_constructor():
    starts = {(s["function"], tuple(s["targets"])) for s in extract(UNRESOLVED)["starts"]}
    assert ("dev.example.sched.Dispatcher.<init>", ("dev.example.sched.DispatchLoop.run",)) in starts


def test_a_thread_subclass_constructed_with_this_runs_only_its_own_run(tmp_path):
    starts = _starts(tmp_path, SUB, "Owner.java")
    assert ("t.Owner.<init>", ("t.Worker.run",)) in starts
