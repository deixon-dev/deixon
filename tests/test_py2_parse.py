"""Python 2 tolerant parsing (src/deixon_engine/index/py2.py): a file ``ast.parse`` rejects gets a line-preserving
rewrite and a second parse; the index records which files went through it and which rewrites applied, and resolves
Python 2's implicit relative imports."""

import ast
import sys
import textwrap
from pathlib import Path

import pytest

needs_pep758 = pytest.mark.skipif(sys.version_info[:2] < (3, 14),
                                  reason="PEP 758 except-comma parses only on 3.14+; below that the file "
                                         "takes the rewrite path instead")

from deixon_engine.index import py2
from deixon_engine.index.python import build_index

FIXTURE = Path(__file__).parent / "fixtures" / "py2pkg"


def _rw(src: str):
    src = textwrap.dedent(src)
    p = py2.parse(src)
    assert p is not None, "the rewrite did not parse"
    assert len(p.text.splitlines()) == len(src.splitlines())
    return p, p.text.splitlines()


@pytest.mark.parametrize("src, rewrite, line", [
    ("x = 123L\n", "long-suffix", "x = 123"),
    ("x = 0xffL\n", "long-suffix", "x = 0xff"),
    ("os.chmod(p, 0755)\n", "octal", "os.chmod(p, 0o755)"),
    ("if a <> b: pass\n", "ne-operator", "if a != b: pass"),
    ("s = `x`\n", "backticks", "s = repr(x)"),
    ("p = ur'\\d+'\n", "ur-prefix", "p = r'\\d+'"),
    ("exec code in ns\n", "exec-statement", "exec(code, ns)"),
    ("raise ValueError, 'bad'\n", "raise-comma", "raise ValueError('bad')"),
    ("raise E, m, tb\n", "raise-comma", "raise E(m).with_traceback(tb)"),
    ("print 'a', b\n", "print-statement", "print('a', b)"),
    ("print\n", "print-statement", "print()"),
    ("print x,\n", "print-statement", "print(x, end=' ')"),
    ("print >>f, x, y\n", "print-statement", "print( x, y, file=f)"),
    ("print >>f\n", "print-statement", "print(file=f)"),
    ("if x: print y\n", "print-statement", "if x: print(y)"),
])
def test_each_rewrite(src, rewrite, line):
    # ``rewrite`` directly: some of these lines parse under Python 3 with another meaning (``print >>f, x`` is a
    # tuple), so ``parse`` rewrites them only in a file that fails as a whole
    text, applied, _, _ = py2.rewrite(src)
    ast.parse(text)
    assert rewrite in applied
    assert text.splitlines()[0].rstrip() == line


def test_except_comma_keeps_a_tuple_of_types():
    p, lines = _rw("""\
        try:
            f()
        except (A, B), e:
            pass
        except C, e:
            print e
        """)
    assert lines[2] == "except (A, B) as e:" and lines[4] == "except C as e:"
    assert p.rewrites == ["except-comma", "print-statement"]


def test_lines_and_columns_are_kept():
    src = textwrap.dedent("""\
        def f(a, b):
            print a,   b
            if a <> b:
                return 1L
            return `a`
        """)
    p, lines = _rw(src)
    tree = p.tree
    call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "print")
    assert call.lineno == 2
    assert [a.col_offset for a in call.args] == [src.splitlines()[1].index("a,"), src.splitlines()[1].index("b")]
    cmp = next(n for n in ast.walk(tree) if isinstance(n, ast.Compare))
    assert (cmp.lineno, cmp.comparators[0].col_offset) == (3, src.splitlines()[2].index("b:"))
    ret = [n for n in ast.walk(tree) if isinstance(n, ast.Return)]
    assert sorted(r.lineno for r in ret) == [4, 5]


def test_a_statement_over_several_lines_closes_on_its_last_line():
    p, lines = _rw("""\
        print 'a', (1,
                    2)
        x = 1
        """)
    assert lines[0] == "print('a', (1," and lines[1].endswith("2))") and lines[2] == "x = 1"


def test_strings_and_comments_are_not_rewritten():
    p, lines = _rw("""\
        print "x <> 0755L `y`"  # print a, b <> 0644
        """)
    assert lines[0] == 'print("x <> 0755L `y`")  # print a, b <> 0644'
    assert p.rewrites == ["print-statement"]


def test_async_and_await_as_names_are_renamed_and_recorded():
    p, lines = _rw("""\
        def close(self, async=False):
            if async:
                self.await = 1
            return async
        """)
    assert lines[0] == "def close(self, async_=False):" and lines[2].strip() == "self.await_ = 1"
    assert p.renames == {"async": "async_", "await": "await_"} and "async-await-names" in p.rewrites


def test_no_rename_in_a_file_that_uses_async_def():
    text, applied, renames, _ = py2.rewrite("async def f():\n    await g()\nx = 1L\n")
    assert "async def f():" in text and renames == {}


def test_mixed_tabs_and_spaces_are_expanded_only_when_needed():
    src = "def f():\n        x = 1\n\treturn x\n"         # 8 spaces, then one tab: equal under Python 2
    with pytest.raises((TabError, SyntaxError)):
        ast.parse(src)
    p = py2.parse(src)
    assert p is not None and "tabs" in p.rewrites
    assert p.text.splitlines()[2] == "        return x"
    ok = py2.parse("def f():\n\tx = 1L\n\treturn x\n")   # consistent tabs: the other rewrite suffices
    assert ok is not None and "tabs" not in ok.rewrites


def test_tuple_parameters_become_one_name_unpacked_on_the_body_line():
    p, lines = _rw("""\
        def handler(chan, (addr, port)):
            use(addr, port)
        f = lambda (k, v): k
        """)
    assert "tuple-parameters" in p.rewrites
    fn = p.tree.body[0]
    name = fn.args.args[1].arg
    assert fn.args.args[0].arg == "chan" and name.startswith("_py2_args")
    assert lines[1].strip() == f"(addr, port) = {name}; use(addr, port)"
    assert isinstance(p.tree.body[1].value, ast.Lambda)


def test_text_that_does_not_lex_falls_back_to_line_rewrites():
    text, applied, _, lexer = py2.rewrite("x = 0755\ny = 'unterminated\nexcept E, e:\n")
    assert lexer == "lines"
    assert text.splitlines()[0] == "x = 0o755" and text.splitlines()[2] == "except E as e:"
    assert {"octal", "except-comma"} <= set(applied)


def test_python3_text_is_parsed_as_is():
    p = py2.parse("print('x')\n")
    assert p is not None and p.rewrites == [] and p.text == "print('x')\n"


# -- PEP 758: ``except X, e:`` parses under Python 3.14 as a tuple of types -------------------------------
PEP758_BINDING = textwrap.dedent("""\
    import socket
    def f(s):
        try:
            s.recv(1)
        except socket.error, e:
            return e.errno
    """)


@needs_pep758
def test_pep758_binding_form_is_rewritten_though_the_file_parses():
    ast.parse(PEP758_BINDING)                              # Python 3.14 accepts it, with ``e`` unbound
    p = py2.parse(PEP758_BINDING)
    assert p is not None and p.rewrites == ["except-comma"]
    assert p.text.splitlines()[4] == "    except socket.error as e:"
    assert p.text.count("\n") == PEP758_BINDING.count("\n")
    [h] = [n for n in ast.walk(p.tree) if isinstance(n, ast.ExceptHandler)]
    assert h.name == "e" and ast.unparse(h.type) == "socket.error"


@pytest.mark.parametrize("src", [
    "try:\n    f()\nexcept ValueError, KeyError:\n    pass\n",              # two types (not lower-case)
    "try:\n    f()\nexcept (ValueError, err):\n    log(err)\n",             # parenthesised: a real tuple
    "err = OSError\ntry:\n    f()\nexcept ValueError, err:\n    log(err)\n",  # the module defines ``err``
    "try:\n    f()\nexcept ValueError, e:\n    pass\n",                     # the body never uses ``e``
])
@needs_pep758
def test_pep758_a_legitimate_tuple_is_left_alone(src):
    p = py2.parse(src)
    assert p is not None and p.rewrites == [] and p.text == src
    assert py2.except_bindings(ast.parse(src), src) == []


@needs_pep758
def test_pep758_index_records_the_rewrite_and_reads_the_bound_name(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "net.py").write_text(PEP758_BINDING)
    (tmp_path / "pkg" / "two.py").write_text("def g():\n    try:\n        h()\n    except ValueError, KeyError:\n"
                                             "        pass\n")
    ix = build_index(tmp_path)
    assert ix.py2_files == {"pkg/net.py": {"rewrites": ["except-comma"], "renames": {}, "lexer": "tokens"}}
    assert "except socket.error as e:" in ix.source_text("pkg/net.py")
    [h] = [n for n in ast.walk(ix.source_ast("pkg/net.py")) if isinstance(n, ast.ExceptHandler)]
    assert h.name == "e"
    assert ix.source_text("pkg/two.py") == (tmp_path / "pkg" / "two.py").read_text()


# -- the index ----------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def index():
    return build_index(FIXTURE)


def test_index_holds_a_python2_files_symbols_and_records_the_rewrite(index):
    assert not index.of("unparsed-file")
    assert set(index.py2_files) == {"wire/link.py", "wire/session.py"}
    rec = index.py2_files["wire/link.py"]
    assert {"long-suffix", "octal", "except-comma", "print-statement", "backticks", "ne-operator",
            "raise-comma"} <= set(rec["rewrites"]) and rec["renames"] == {} and rec["lexer"] == "tokens"
    loop = index.symbols["wire.link.Link._loop"]
    src = (FIXTURE / "wire/link.py").read_text().splitlines()
    assert src[loop.start - 1].strip() == "def _loop(self):"
    assert "wire.session.Session._on_eof" in index.symbols and "wire.link.MASK" in index.symbols


def test_source_text_and_source_ast_give_what_the_index_parsed(index):
    text = index.source_text("wire/link.py")
    assert "0xffffffff\n" in text and text.count("\n") == (FIXTURE / "wire/link.py").read_text().count("\n")
    assert isinstance(index.source_ast("wire/link.py"), ast.Module)
    assert index.source_text("wire/codec.py") == (FIXTURE / "wire/codec.py").read_text()   # parsed as is


def test_members_and_lints_see_a_python2_file(index):
    assert "wire.link.Link.sessions" in index.members()


def test_implicit_relative_imports_resolve_to_the_sibling(index):
    assert index.external["wire"] == [] and not index.of("missing-import")
    assert index.import_target("session", "wire/link.py") == "wire.session"
    assert index.import_target("threading", "wire/link.py") == "threading"


def test_implicit_relative_imports_merge_bundles_across_packages(tmp_path):
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "__init__.py").write_text("")
    (tmp_path / "a" / "x.py").write_text("import y\nfrom b import z\n")
    (tmp_path / "a" / "y.py").write_text("import x\n")
    (tmp_path / "b" / "z.py").write_text("from a import x\n")
    ix = build_index(tmp_path)
    assert ix.imports == {"a": ["b"], "b": ["a"]}
    assert ix.external == {"a": [], "b": []}


def test_a_top_level_module_of_the_same_name_wins(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "util.py").write_text("")
    (tmp_path / "pkg" / "main.py").write_text("import util\n")
    (tmp_path / "util.py").write_text("")
    ix = build_index(tmp_path)
    assert ix.import_target("util", "pkg/main.py") == "util"
    assert ix.imports["pkg"] == ["util"]


def test_absolute_import_future_turns_it_off(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "util.py").write_text("")
    (tmp_path / "pkg" / "main.py").write_text("from __future__ import absolute_import\nimport util\n")
    ix = build_index(tmp_path)
    assert ix.import_target("util", "pkg/main.py") == "util"
    assert ix.external["pkg"] == ["util"]


def test_a_file_that_still_fails_stays_an_unparsed_file_site(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "ok.py").write_text("def f(async=True):\n    return async\n")
    (tmp_path / "pkg" / "bad.py").write_text("def g(:\n    print 'x'\n")
    ix = build_index(tmp_path)
    [s] = ix.of("unparsed-file")
    assert s.file == "pkg/bad.py" and "pkg/bad.py" not in ix.py2_files
    assert ix.py2_files["pkg/ok.py"]["renames"] == {"async": "async_"}
    assert "pkg.ok.f" in ix.symbols
