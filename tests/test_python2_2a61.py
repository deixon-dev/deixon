"""A false "Python 2" assumption on every confirmation of a project.

An event-loop module had a bare ``raise`` whose next line is ``events, file_changes = {}, []``. The
``raise X, msg`` pattern used ``\\s``, which crosses the newline, so the two lines read as ``raise events,
file_changes``; every switch verdict then assumed "the code targets an older runtime (Python 2 ...)" although
the census says ``python_target`` 3.x. The detector now reads one line at a time, counts Python-2-only syntax
only in a file Python 3 cannot parse, and agrees with the census's ``python_target``.

The package is written here and never imported.
"""

from types import SimpleNamespace

from deixon_engine.confirm import _python2_evidence
from deixon_engine.index.python import build_index
from deixon_engine.survey.census import python_target

# the shape of a kqueue poll loop: a bare raise followed by a tuple assignment
EVENTIO = '''"""Event loop shape: a kqueue poll. Never imported."""

import errno


class _kqueue:
    def __init__(self, control):
        self._kcontrol = control

    def poll(self, timeout):
        try:
            kevents = self._kcontrol(None, 1000, timeout)
        except Exception as exc:
            if getattr(exc, 'errno', None) == errno.EINTR:
                return
            raise
        events, file_changes = {}, []
        for k in kevents:
            events[k] = 1
        return events, file_changes
'''

EXCEPT_SPLIT = '''def g(x):
    try:
        return int(x)
    except ValueError:
        raise
    except_count, other = 1, 2
    print
    value = 3
    return except_count, other, value
'''


def _tree(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def test_a_bare_raise_before_a_tuple_assignment_is_not_python2(tmp_path):
    root = _tree(tmp_path / "k", {"kpkg/__init__.py": "", "kpkg/utils/__init__.py": "",
                                  "kpkg/utils/eventio.py": EVENTIO, "kpkg/other.py": EXCEPT_SPLIT})
    index = build_index(root)
    target, _ = python_target(index)
    assert target.startswith("3.x"), target
    assert _python2_evidence(SimpleNamespace(index=index)) is None


def test_real_python2_raise_is_still_evidence(tmp_path):
    # control: ``raise X, "msg"`` on one line, in a file Python 3 cannot parse, is still Python 2 evidence
    root = _tree(tmp_path / "o", {"opkg/__init__.py": "", "opkg/utils/eventio.py": EVENTIO,
                                  "opkg/old.py": 'def f(x):\n    if x:\n        raise ValueError, "bad"\n'})
    index = build_index(root)
    ev = _python2_evidence(SimpleNamespace(index=index))
    assert ev is not None and "raise X, msg at opkg/old.py:3" in ev and "eventio" not in ev, ev
    assert python_target(index)[0].startswith("2.x")


def test_confirm_agrees_with_a_census_that_says_3x(tmp_path):
    # a removed collections alias inside a function body: the regex sees it, the census (module-level uses
    # only) does not; confirm follows the census rather than asserting Python 2 against it
    root = _tree(tmp_path / "c", {"cpkg/__init__.py": "",
                                  "cpkg/m.py": "import collections\n\n\ndef f(x):\n"
                                               "    return isinstance(x, collections.Mapping)\n"})
    index = build_index(root)
    assert python_target(index)[0].startswith("3.x (no Python 2 evidence found)")
    assert _python2_evidence(SimpleNamespace(index=index)) is None
