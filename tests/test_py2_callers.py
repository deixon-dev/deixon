"""Callers that read Python source themselves take the Python 2 rewrite (index/py2.py): through the code index
(``CodeIndex.source_text`` / ``source_ast``) when one is at hand, else ``py2.parse`` where plain ``ast.parse``
fails. Each test uses a file Python 3 cannot parse as it is."""

import ast
import textwrap

from deixon_engine.datamodel.schema import read_schema
from deixon_engine.index.python import build_index
from deixon_engine.lints.tla import _cached_ctypes, is_ctypes_target
from deixon_engine.skeleton.tla import _Source, generate
from deixon_engine.survey import slices as S
from deixon_engine.trace.points import resolve_point

LINK = textwrap.dedent("""\
    import threading

    class Link(object):
        def __init__(self):
            self._lock = threading.Lock()
            self.state = "idle"
            self.sent = []

        def send(self, msg):
            \"\"\"Sends must be serialised by the lock.\"\"\"
            # print the message when debugging
            print "sending", msg
            with self._lock:
                if self.state == "idle":
                    self.state = "busy"
                self.sent.append(msg)
            return 0L

        def close(self):
            print "closing"
            self.state = "closed"
    """)


def _pkg(tmp_path, files: dict[str, str]):
    (tmp_path / "wire").mkdir()
    (tmp_path / "wire" / "__init__.py").write_text("")
    for name, text in files.items():
        (tmp_path / "wire" / name).write_text(text)
    return build_index(tmp_path)


def test_skeleton_reads_a_python2_file_through_the_index(tmp_path):
    ix = _pkg(tmp_path, {"link.py": LINK})
    assert "wire/link.py" in ix.py2_files and not ix.of("unparsed-file")
    src = _Source(ix)
    node = src.node("wire.link.Link.send")
    assert isinstance(node, ast.FunctionDef) and node.name == "send"
    sk = generate(ix, ("wire",), functions=["wire.link.Link.send"])
    assert sk.skipped == []
    assert "wire.link.Link.send" in sk.text
    # the guarded transition ``if self.state == "idle": self.state = "busy"`` is found in the py2 file
    sk_all = generate(ix, ("wire",))
    assert '"idle"' in sk_all.text and '"busy"' in sk_all.text


def test_resolve_point_within_a_definition_of_a_python2_file(tmp_path):
    (tmp_path / "link.py").write_text(LINK)
    line = resolve_point(tmp_path, "link.py", 'print "', within="Link.close")
    assert LINK.splitlines()[line - 1].strip() == 'print "closing"'
    line = resolve_point(tmp_path, "link.py", 'print "', within="link.Link.send")
    assert LINK.splitlines()[line - 1].strip() == 'print "sending", msg'


def test_slices_function_ranges_and_docstrings_of_a_python2_file(tmp_path):
    ranges, parsed = S._function_ranges_parsed(LINK)
    assert parsed
    assert S._hunk_functions(ranges, 12, 1) == {"Link.send"}
    ix = _pkg(tmp_path, {"link.py": LINK})
    docs, comments = S._Sources(ix)._file("wire/link.py")
    assert any("serialised by the lock" in d for d in docs.values())
    assert 11 in comments


def test_schema_reads_a_create_table_in_a_python2_file(tmp_path):
    ix = _pkg(tmp_path, {"db.py": 'SQL = "CREATE TABLE jobs (id INTEGER PRIMARY KEY, state TEXT)"\nprint SQL\n'})
    assert "wire/db.py" in ix.py2_files
    assert "jobs" in read_schema(ix).tables


def test_ctypes_lint_reads_a_python2_module(tmp_path):
    ix = _pkg(tmp_path, {"native.py": "import ctypes\nlib = ctypes.CDLL('libz.so')\ncrc = lib.crc32\nprint 'loaded'\n"})
    assert "wire/native.py" in ix.py2_files
    assert is_ctypes_target(ix, "wire.native.crc")
    # the lint's own reading of the module source (not only the index's), through the rewrite
    assert any(g.endswith("crc") for g in _cached_ctypes(ix, "wire.native"))
