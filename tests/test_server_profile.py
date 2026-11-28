"""``propose_deployment_model`` forced profile ``library`` on a server.

A job-queue server: ``python -m <pkg>`` and a console script run ``cli.main``, an argparse
``main()`` that binds a listening socket and runs a select() reactor. It ships no manifest, so ``propose`` proposed
nothing and only the library questions ("Is this a library?") were offered; the user passed ``library`` to every
later tool. A server with a command-line entry point now gets profile ``server`` (one instance, one process unless
the code forks or spawns workers), each value with its evidence; ``library`` is listed beside it when the package is
also importable as a library; unanswered dimensions stay questions. Controls: a pure library (no entry point, even
with socket code), and a CLI client (an entry point that reaches no listening socket), still propose nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.deploy.infer import propose
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server

SERVER = '''import select
import socket


class Reactor:
    def __init__(self):
        self._running = True
        self._readers = {}

    def run_once(self):
        r, _, _ = select.select(list(self._readers), [], [], 0.1)
        for s in r:
            self._readers[s]()

    def run(self):
        while self._running:
            self.run_once()


class Server:
    def __init__(self, reactor):
        self.reactor = reactor
        self.sock = None

    def listen(self, host, port):
        sock = socket.socket()
        sock.bind((host, port))
        sock.listen(16)
        self.sock = sock
        return sock.getsockname()
'''

CLI = '''import argparse

from .server import Reactor, Server


def main(argv=None):
    args = argparse.ArgumentParser(prog="srv").parse_args(argv)
    reactor = Reactor()
    server = Server(reactor)
    server.listen("127.0.0.1", 0)
{extra}    reactor.run()
    return 0
'''

PYPROJECT = '''[project]
name = "srv"
version = "1.0"

[project.scripts]
srv = "srv.cli:main"
'''


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _server(root: Path, *, meta: str = "pyproject", init: str = "", extra: str = "", main_py: bool = True) -> Path:
    pkg = root / "srv"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(init)
    (pkg / "server.py").write_text(SERVER)
    (pkg / "cli.py").write_text(CLI.format(extra=extra))
    if main_py:
        (pkg / "__main__.py").write_text("import sys\n\nfrom .cli import main\n\nsys.exit(main())\n")
    if meta == "pyproject":
        (root / "pyproject.toml").write_text(PYPROJECT)
    elif meta == "setup.cfg":
        (root / "setup.cfg").write_text("[metadata]\nname = srv\n\n[options.entry_points]\nconsole_scripts =\n"
                                        "    srv = srv.cli:main\n")
        (root / "setup.py").write_text("from setuptools import setup\nsetup()\n")
    elif meta == "setup.py":
        (root / "setup.py").write_text("from setuptools import setup\nsetup(name='srv', entry_points="
                                       "{'console_scripts': ['srv = srv.cli:main']})\n")
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "profile tests run outside a run")
    return root


# ---------------------------------------------------------------- the server profile

@pytest.mark.parametrize("meta", ["pyproject", "setup.cfg", "setup.py", "none"])
def test_a_server_with_a_cli_entry_point_gets_a_server_profile(tmp_path, meta):
    root = _server(tmp_path / "srv", meta=meta)
    models = propose(root, "srv", index=build_index(root))
    assert list(models) == ["server"], models                      # unfixed: {} (then library questions)
    m = models["server"]
    assert m.kind == "service"
    assert (m.get("instances"), m.get("processes"), m.get("threads")) == ("1", "1", "1")
    assert m.values["processes"].status == "inferred"
    assert "no fork or process spawn reachable" in m.values["processes"].source
    assert "srv/server.py:" in m.values["instances"].source          # the evidence names file and line
    assert m.checked_copies()[0] == 1


def test_the_tool_shows_the_server_profile_with_evidence_and_keeps_questions(tmp_path):
    root = _server(tmp_path / "srv")
    out = _tool("propose_deployment_model")(root=str(root), service="srv")
    assert "server" in out, out                                     # unfixed: profiles [] and library questions
    ev = out["server"]["evidence"]
    assert any(e.startswith("entry point: console script `srv = srv.cli:main` (srv/cli.py:") for e in ev), ev
    assert any(e.startswith("entry point: `python -m srv` (srv/__main__.py)") for e in ev), ev
    assert any("sock.bind() at srv/server.py:" in e and "sock.listen() at srv/server.py:" in e for e in ev), ev
    assert any(e.startswith("serving loop: a while loop at srv/server.py:") for e in ev), ev
    asked = {q["dimension"] for q in out["server"]["questions"]}
    assert {"python_runtime", "failure", "rollout"} <= asked          # questions stay questions
    assert "library_usage" not in asked
    assert out["server"]["label"].startswith("server (UNCONFIRMED)")
    assert "library" not in out                                     # nothing exports an API: no library reading
    assert out["server"]["note"].startswith("library not proposed")  # ... but the way to it is said
    assert (root / ".deixon").exists()                          # stored UNCONFIRMED, as any proposal


@pytest.mark.parametrize("init", ["from .server import Server\n", "__all__ = ['x']\nx = 1\n"])
def test_library_stays_an_option_when_the_package_is_also_importable_as_one(tmp_path, init):
    root = _server(tmp_path / "srv", init=init)
    out = _tool("propose_deployment_model")(root=str(root), service="srv")
    assert "server" in out
    lib = out.get("library")
    assert lib is not None and lib["option"] is True, out
    assert "srv/__init__.py:1" in lib["note"]
    assert {q["dimension"] for q in lib["questions"]} == {"python_runtime", "gil_specialisation",
                                                          "library_usage"}


def test_a_readme_import_also_keeps_the_library_option(tmp_path):
    root = _server(tmp_path / "srv")
    (root / "README.md").write_text("Use it:\n\n    from srv.server import Server\n")
    out = _tool("propose_deployment_model")(root=str(root), service="srv")
    assert "README.md:3" in out["library"]["note"]


def test_a_forking_server_leaves_processes_a_question(tmp_path):
    root = _server(tmp_path / "srv", extra="    import os\n    os.fork()\n")
    m = propose(root, "srv", index=build_index(root))["server"]
    assert m.values["processes"].status == "unknown"
    assert "os.fork() at srv/cli.py:" in m.values["processes"].source
    assert "processes" in dict(m.questions())


def test_a_thread_starting_server_leaves_threads_a_question(tmp_path):
    root = _server(tmp_path / "srv", extra="    import threading\n    threading.Thread(target=print).start()\n")
    m = propose(root, "srv", index=build_index(root))["server"]
    assert m.values["threads"].status == "unknown"
    assert "threading.Thread() at srv/cli.py:" in m.values["threads"].source


# ---------------------------------------------------------------- controls: no server reading

def test_control_a_pure_library_with_no_entry_point_stays_a_library(tmp_path):
    root = _server(tmp_path / "lib", main_py=False)
    (root / "pyproject.toml").write_text('[project]\nname = "srv"\nversion = "1.0"\n')
    assert propose(root, "srv", index=build_index(root)) == {}
    out = _tool("propose_deployment_model")(root=str(root), service="srv")
    assert out["profiles"] == [] and {q["profile"] for q in out["questions"]} == {"library"}


def test_control_a_cli_client_that_listens_on_nothing_stays_a_library(tmp_path):
    root = tmp_path / "cli"
    (root / "cl").mkdir(parents=True)
    (root / "cl" / "__init__.py").write_text("")
    (root / "cl" / "__main__.py").write_text(
        "import select\nimport socket\n\n\ndef main():\n    s = socket.create_connection(('h', 1))\n"
        "    while True:\n        select.select([s], [], [])\n        data = s.recv(10)\n        if not data:\n"
        "            break\n\n\nmain()\n")             # a loop waiting on select(), but no listening socket
    (root / "pyproject.toml").write_text('[project]\nname = "cl"\nversion = "1"\n\n[project.scripts]\n'
                                         'cl = "cl.__main__:main"\n')
    assert propose(root, "cl", index=build_index(root)) == {}


def test_control_a_manifest_still_decides_the_profile(tmp_path):
    root = _server(tmp_path / "srv")
    (root / "deploy").mkdir()
    (root / "deploy" / "prod.yaml").write_text("kind: Deployment\nspec:\n  replicas: 3\n")
    models = propose(root, "srv", index=build_index(root))
    assert list(models) == ["prod"] and models["prod"].get("instances") == "3"
