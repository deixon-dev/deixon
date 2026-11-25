"""The options checklist (F1) lists real settings, not ordinary keyword parameters. Fixtures are synthetic, written to ``tmp_path`` and read statically."""

import textwrap

from deixon_engine.deploy.options import option_checklist
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

PKG = """\
    import os


    class Pool:
        def __init__(self, task_limit=0, mode="fast"):
            self.task_limit = task_limit
            if mode == "fast":
                self.workers = 1

        def submit(self, fn):
            if self.task_limit and len(self.queued) >= self.task_limit:
                raise RuntimeError("full")
            fn()


    class Server:
        def __init__(self, bind=None):
            if bind is None:
                bind = "0.0.0.0"
            self.bind = bind

        def close(self, sock=None):
            if sock is None:
                socks = [self._sock]
            else:
                socks = [sock]
            for s in socks:
                s.close()


    class Client:
        def request(self, headers=None, body=None):
            if "Host" not in headers:
                raise ValueError("no host")
            if body is not None:
                self.send(body)

        def on_response(self, response):
            if response.headers.get("Connection") == "close":
                self.close()


    class Worker:
        def init(self, process=False):
            self.process = process
            if process:
                self.start_process()


    class URL:
        def __init__(self, fragment=""):
            self._fragment = fragment

        def __eq__(self, other):
            return self._fragment == other._fragment


    class Registry:
        def remove_handler(self, event=None):
            if event is None:
                self.handlers.clear()

        def wait(self, state):
            if state.event is not None:
                self.ready(state)
    """


def _options(root) -> dict:
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("from pkg.core import Pool, Server\n")
    (root / "pkg" / "core.py").write_text(textwrap.dedent(PKG))
    facts = concurrency_facts(build_index(root))
    return {o["name"]: o for o in option_checklist(facts)["options"]}


def test_per_call_parameters_tested_in_their_own_method_are_not_options(tmp_path):
    """An event framework's shape: ``sock``/``headers``/``body``/``event`` are per-call parameters tested
    in their own method (or on another object's attribute): they guard branches but are not checklist options."""
    opts = _options(tmp_path)
    for noise in ("sock", "headers", "body", "event"):
        assert noise not in opts, noise


def test_an_option_observed_only_in_eq_is_not_an_option(tmp_path):
    """``fragment`` is compared in ``URL.__eq__`` but never branches behaviour: observers do not list it."""
    assert "fragment" not in _options(tmp_path)


def test_configured_keywords_stay_options(tmp_path):
    """Control: constructor keywords (``__init__`` and the ``init`` idiom) tested where defined, and keywords
    stored and read as their own object's attribute, are still listed."""
    opts = _options(tmp_path)
    for keep in ("task_limit", "mode", "bind", "process"):
        assert keep in opts, keep
