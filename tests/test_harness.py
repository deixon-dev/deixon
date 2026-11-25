"""The replay harness's ADOPT matcher and its stderr.

``ADOPT = {"ses": "queuelogger.QueueListener._bg_thread"}`` did not match: the matcher compares
against the bound method's ``__qualname__`` (``QueueListener._bg_thread``, no module), so the dotted
name the engine itself uses everywhere else never adopts. The started thread's names now carry the
module too, and a module-qualified entry matches exactly (a wrong module does not adopt).

The tool relays the replay child's prints and logs to its own stderr, so redirecting ``2>&1``
into the JSON file corrupts it. The child's output now travels in the result (``child_output``) and
lands in the reproduction notes; stderr carries it only on a terminal.
"""

import sys
import threading
from pathlib import Path

from deixon_engine.repro import reproduce
from test_code_started_threads import (  # noqa: F401 (the code-started-thread fixture)
    ADOPTING, MOD, _project, _start_before_record,
)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.scheduler import _matches, _target_names  # noqa: E402


def test_target_names_carry_the_module():
    class Svc:
        def _loop(self):
            pass

    t = threading.Thread(target=Svc()._loop)
    qn = Svc._loop.__qualname__
    assert _target_names(t) == [f"{Svc._loop.__module__}.{qn}", qn]


def test_target_names_carry_the_module_for_a_thread_subclass():
    class Worker(threading.Thread):
        def run(self):
            pass

    qn = f"{Worker.__qualname__}.run"
    assert _target_names(Worker()) == [f"{Worker.__module__}.{qn}", qn]


def test_matches_accepts_a_module_qualified_pattern():
    assert _matches("pkg.mod.Server._loop", ["pkg.mod.Server._loop", "Server._loop"], "acc_1", "acc")
    assert _matches("Server._loop", ["pkg.mod.Server._loop", "Server._loop"], "acc_1", "acc")
    assert not _matches("other.mod.Server._loop", ["pkg.mod.Server._loop", "Server._loop"], "acc_1", "acc")


def test_adopt_matches_a_module_qualified_target(tmp_path):
    root, h = _project(tmp_path, ADOPTING.replace('ADOPT = {{"ses": "Server._loop"}}', 'ADOPT = {{"ses": "{pkg}.mod.Server._loop"}}'),
                       "r128dotted")
    rep = reproduce(_start_before_record(), h, root=root, copies=1, subject="Tasks", runs=2)
    assert rep.error is None, rep.error
    assert rep.reproduced and rep.kind == "race", (rep.kind, rep.label)
    assert any("ses is the thread the code starts that matches 'r128dotted.mod.Server._loop'" in n
               for n in rep.notes)
    assert any(n.startswith("code-started thread: ses (Server._loop, started by acc at mod.py:")
               and n.endswith("adopted and scheduled") for n in rep.notes)


def test_adopt_with_a_wrong_module_adopts_nothing(tmp_path):
    root, h = _project(tmp_path, ADOPTING.replace('ADOPT = {{"ses": "Server._loop"}}', 'ADOPT = {{"ses": "wrong.mod.Server._loop"}}'),
                       "r128wrong")
    rep = reproduce(_start_before_record(), h, root=root, copies=1, subject="Tasks", runs=2)
    assert not any("adopted and scheduled" in n for n in rep.notes)
    assert rep.error is not None and "ADOPT" in rep.error, (rep.error, rep.notes)


def _printing_project(tmp_path, harness: str, pkg: str):
    root = tmp_path / "proj"
    (root / pkg).mkdir(parents=True)
    (root / pkg / "__init__.py").write_text("")
    (root / pkg / "mod.py").write_text(
        MOD.replace("    def accept(self):\n", "    def accept(self):\n        print(\"accepting\")\n"))
    (root / ".deixon").mkdir()
    h = root / ".deixon" / "harness_tasks.py"
    h.write_text(harness.replace("{{", "{").replace("}}", "}").replace("{pkg}", pkg))
    return root, h


def test_child_prints_land_in_the_notes_not_on_stderr(tmp_path, capsys):
    root, h = _printing_project(tmp_path, ADOPTING, "r128prints")
    rep = reproduce(_start_before_record(), h, root=root, copies=1, subject="Tasks", runs=2)
    assert rep.error is None, rep.error
    printed = [n for n in rep.notes if n.startswith("the code printed or logged during the replay: ")]
    assert len(printed) == 1 and "accepting" in printed[0], rep.notes
    assert capsys.readouterr().err == ""


def test_child_prints_relay_to_a_terminal_stderr(tmp_path, monkeypatch):
    import io

    class TTY(io.StringIO):
        def isatty(self):
            return True

    tty = TTY()
    monkeypatch.setattr(sys, "stderr", tty)
    root, h = _printing_project(tmp_path, ADOPTING, "r128tty")
    rep = reproduce(_start_before_record(), h, root=root, copies=1, subject="Tasks", runs=2)
    assert rep.error is None, rep.error
    assert "accepting" in tty.getvalue()


def test_harness_import_prints_are_noted(tmp_path):
    root, h = _project(tmp_path, 'print("importing harness")\n' + ADOPTING, "r128meta")
    rep = reproduce(_start_before_record(), h, root=root, copies=1, subject="Tasks", runs=2)
    assert rep.error is None, rep.error
    assert any(n.startswith("the harness's import printed or logged: ") and "importing harness" in n
               for n in rep.notes), rep.notes
