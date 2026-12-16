"""Lean as text (option D step 1): a weak reader that starts no toolchain.

Pure stdlib: walks ``.lean`` sources, splits top-level commands by
keyword-anchored lines, tracks namespaces, and spots declarations,
imports, trust markers, ref/task operator mentions and calls by name.
Output is a dxfacts_raw-shaped document with
``provenance: {"reader": "lean-text"}`` and open-world trust shapes
(``*_spotted`` — never closed counts, so no absence claim can be
misread from it).

Weak means, all disclosed in ``LEAN_TEXT_LIMITS`` (``facts.raw``):
names resolve by spelling only (shadowing conflates, generated code is
invisible); a ``.get``/``.set`` counts as a ref access only when its
receiver is bound to a ``Ref``-typed name in the header (or to
``mkRef``), so other ``.get`` calls are silent rather than spurious;
spawn targets resolve to the action head on the same line (closures
miss); joins are not rows; nested ``where`` definitions are missed;
string interpolation containing quotes may mis-split code spans;
same-name declarations across files shadow (last file wins), counted.
Rows are line-exact but unelaborated — the converse of elaborated
rows, which are semantically strong but declaration-granular.
"""

from __future__ import annotations

import re
from pathlib import Path

READER = "lean-text"

#: declaration keywords the command splitter anchors on (attributes and doc
#: comments above attach to the declaration; `instance`/`example` often
#: carry no name and are skipped as rows but still scanned for spots)
_DECL_KW = ("def", "theorem", "lemma", "example", "axiom", "inductive",
            "structure", "class", "abbrev", "opaque", "instance")
_DECL_RE = re.compile(
    r"^\s*(?:(?:private|protected|public|unsafe|partial|noncomputable)\s+)*"
    r"(def|theorem|lemma|example|axiom|inductive|structure|class|abbrev|opaque|instance)\b")
_ID = r"[^\W\d][\w'?!]*"   # Lean ident (unicode letters/marks/numbers, `_`; then those + `'`/`?`/`!`)
_DOTTED_RE = re.compile(rf"{_ID}(?:\.{_ID})*")
_SCOPE_RE = re.compile(r"^\s*(namespace|section|mutual|end)\b")
_IMPORT_RE = re.compile(r"^import\s+(\S+)")

#: operator spellings (same tables the elaborated reader matches, by suffix;
#: dot-notation receivers additionally gate on a Ref-typed binding, below)
_REF_READ = (".Ref.get", ".Ref.ptrEq")
_REF_WRITE = (".Ref.set", ".Ref.swap", ".Ref.take", ".Ref.put", ".Ref.modify",
              ".Ref.modifyGet", ".Ref.modifyUnsafe", ".Ref.modifyGetUnsafe")
_REF_TAILS = (".get", ".ptrEq", ".set", ".swap", ".take", ".put", ".modify",
              ".modifyGet", ".modifyUnsafe", ".modifyGetUnsafe")
_TASK_SPELLS = ("Task.spawn", "IO.asTask", "Base.asTask", "ST.asTask")
_MKREF_RE = re.compile(rf"\blet\s+({_ID})\s*←[^:\n]*mkRef\b")
_BINDER_RE = re.compile(rf"\(\s*({_ID}(?:\s+{_ID})*)\s*:\s*([^()]+?)\)")
# `{...}`/`[...]` binders (colon forms only: `[Monad m]` binds no value name).
# The colon must not open `:=`, or struct instances (`{ x := v }`) would bind
# field names; the paren form keeps matching `(x := v)` (named args are locals)
_BRACE_BINDER_RE = re.compile(rf"[\{{\[]\s*({_ID}(?:\s+{_ID})*)\s*:(?!=)\s*([^\n\}}\]]+?)[\}}\]]")
_VARIABLE_RE = re.compile(r"^\s*variable\b")


def _is_identch(c: str) -> bool:
    return c == "_" or c == "." or c in "?!" or c.isalnum()
_CHAR_RE = re.compile(r"'(?:\\.|[^'\\])'")


def _strip_spans(text: str) -> list[str]:
    """Per-line code with comments/strings blanked (columns preserved).

    Handles nested ``/- -/`` blocks, ``--`` lines, ``"..."`` strings with
    escapes and ``#{...}`` interpolation (braces tracked, nesting
    recursive), and ``'x'`` char literals (an apostrophe after an ident
    char stays an ident char). Unterminated strings/blocks blank to EOF.
    """
    out: list[str] = []
    cur: list[str] = []
    i, n = 0, len(text)
    state, depth = "code", 0
    stack: list[tuple[str, int]] = []
    while i < n:
        c = text[i]
        if c == "\n":
            out.append("".join(cur))
            cur = []
            if state == "line":
                state, depth = stack.pop()
            i += 1
            continue
        if state == "line":
            cur.append(" ")
            i += 1
            continue
        if state == "block":
            two = text[i:i + 2]
            if two == "/-":
                depth += 1
                cur.extend([" ", " "])
                i += 2
                continue
            if two == "-/":
                cur.extend([" ", " "])
                i += 2
                if depth <= 1:
                    state, depth = stack.pop()
                else:
                    depth -= 1
                continue
            cur.append(" ")
            i += 1
            continue
        if state == "str":
            if c == "\\":
                if text[i + 1:i + 2] == "\n":  # line continuation: keep 1:1 lines
                    out.append("".join(cur))
                    cur = []
                    i += 2
                    continue
                cur.extend([" ", " "] if i + 1 < n else [" "])
                i += 2 if i + 1 < n else 1
                continue
            if text[i:i + 2] == "#{":
                stack.append((state, depth))
                state, depth = "code", 1
                cur.extend([" ", " "])
                i += 2
                continue
            if c == '"':
                state, depth = stack.pop()
                cur.append(" ")
                i += 1
                continue
            cur.append(" ")
            i += 1
            continue
        # state == "code"
        two = text[i:i + 2]
        if two == "--":
            stack.append((state, depth))
            state, depth = "line", 0
            cur.extend([" ", " "])
            i += 2
            continue
        if two == "/-":
            stack.append((state, depth))
            state, depth = "block", 1
            cur.extend([" ", " "])
            i += 2
            continue
        if c == '"':
            stack.append((state, depth))
            state, depth = "str", 0
            cur.append(" ")
            i += 1
            continue
        if c == "{" and stack and stack[-1][0] == "str":
            depth += 1
            cur.append(c)
            i += 1
            continue
        if c == "}" and stack and stack[-1][0] == "str":
            depth -= 1
            cur.append(c)
            i += 1
            if depth <= 0:
                state, depth = stack.pop()
            continue
        if c == "'":
            prev = cur[-1] if cur else "\n"
            if not _is_identch(prev):
                m = _CHAR_RE.match(text, i)
                if m:
                    cur.extend([" "] * len(m.group(0)))
                    i += len(m.group(0))
                    continue
        cur.append(c)
        i += 1
    out.append("".join(cur))
    return out


_BREAK_RE = re.compile(
    r"^\s*(?:namespace|section|mutual|end|import|attribute|open|export|variable|run_cmd|"
    r"syntax|macro|elab|notation|precedence|infix|prefix|postfix|#\w)")


def _strip_leading_attrs(line: str) -> tuple[str, list[str]]:
    """Strip leading ``@[...]`` groups (balanced, repeats allowed): returns
    (remainder, attribute texts). Decls hide behind same-line attributes
    (``@[extern "x"] opaque f``) too often to miss."""
    segs: list[str] = []
    i, n = 0, len(line)
    while True:
        j = i
        while j < n and line[j] in " \t":
            j += 1
        if j >= n or line[j] != "@":
            break
        k = j + 1
        while k < n and line[k] in " \t":
            k += 1
        if k >= n or line[k] != "[":
            break
        depth, k = 0, k
        while k < n:
            if line[k] == "[":
                depth += 1
            elif line[k] == "]":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        if k >= n:
            break
        segs.append(line[j:k + 1])
        i = k + 1
    return line[i:], segs

#: ``/-- ... -/`` doc blocks, shared by the structural track and the Lean requirements reader.
_LEAN_DOC = re.compile(r"/--(.*?)-/", re.S)


def lean_doc_blocks(text: str) -> dict[int, dict]:
    """End line (1-based, the line holding ``-/``) -> ``{start, end, text}`` of every ``/--`` doc block.

    Attachment is strict: a declaration takes the block whose end line is the line immediately above
    its keyword or attribute block. The lookup key is that line (see ``lean_doc_at_decl`` and the
    ``atop`` value ``_scan_file`` records); there is no back-window guessing, so a doc block never
    bleeds onto an adjacent declaration.
    """
    blocks: dict[int, dict] = {}
    for m in _LEAN_DOC.finditer(text):
        start = text.count("\n", 0, m.start()) + 1
        end = text.count("\n", 0, m.end()) + 1
        blocks[end] = {"start": start, "end": end, "text": " ".join(m.group(1).split())}
    return blocks


def _attr_top_above(code: list[str], i: int) -> int:
    """0-based index of the contiguous attribute block immediately above line index ``i``, else ``i``.

    No blank or other command intervenes: a doc block ending above this index attaches to the
    declaration only when the doc reaches the keyword or its attribute block directly.
    """
    j, top, bal = i - 1, i, 0
    while j >= 0:
        s = code[j].strip()
        if not s:
            break
        if s.startswith("@") or bal > 0:
            top = j
            bal += s.count("[") - s.count("]")
            j -= 1
            continue
        break
    return top


def lean_doc_at_decl(text: str, keyword_line: int) -> dict | None:
    """The ``/--`` doc block attached strictly above the declaration keyword at 1-based ``keyword_line``."""
    code = _strip_spans(text)
    i = keyword_line - 1
    if i < 0 or i >= len(code):
        return None
    return lean_doc_blocks(text).get(_attr_top_above(code, i))


_KIND_OF = {"axiom": "axiom", "theorem": "theorem", "lemma": "theorem",
            "inductive": "inductive", "structure": "struct", "class": "struct"}
_FN_KIND = {"def", "abbrev", "opaque", "instance", "theorem", "lemma"}


def _scan_file(rel: str, text: str) -> dict:
    """Commands, scopes and spots of one file: decls with spans/names, imports, trust spots.

    A decl command runs from its keyword line to the line before the next
    command start (decl keyword, scope directive, import, attribute
    command, `#...`), minus trailing blank lines and the next decl's
    attached attributes. Namespace qualification ports the extractor's
    rules (namespace pushes parts, section/mutual push nothing, `end`
    pops per dotted part, `_root_` escapes).
    """
    code = _strip_spans(text)
    lines = text.split("\n")
    n = len(code)
    imports = sorted({m.group(1) for ln in code if (m := _IMPORT_RE.match(ln))})
    # command starts: (line index, kind, payload)
    starts: list[tuple[int, str, str]] = []
    same_line_attrs: dict[int, list[str]] = {}
    for i, ln in enumerate(code):
        if not ln.strip():
            continue
        if _ANTIQ_RE.search(ln):
            continue  # macro/syntax template line, never a real command
        stripped, attrsegs = _strip_leading_attrs(ln)
        if attrsegs:
            same_line_attrs[i] = attrsegs
        m = _DECL_RE.match(stripped)
        if m:
            kw = m.group(1)
            rest = stripped[m.end(1):]
            nm = _DOTTED_RE.match(rest.lstrip())
            name = nm.group(0) if nm else ""
            if kw == "example":
                name = ""  # anonymous by grammar
            elif not nm and kw == "instance":
                name = ""  # `instance : T` / `instance [...]`
            starts.append((i, kw, name))
            continue
        m = _SCOPE_RE.match(ln)
        if m:
            starts.append((i, "@" + m.group(1), ln))
            continue
        m = re.match(r"^\s*(attribute|export)\b", ln)
        if m:
            starts.append((i, "@" + m.group(1), ln))
            continue
        if _BREAK_RE.match(ln):
            starts.append((i, "@other", ""))
    # attribute blocks attach downward: first @-line (or bracket-continued)
    # above each decl keyword, contiguously
    attr_top: dict[int, int] = {}
    for idx, (i, kind, _) in enumerate(starts):
        if kind.startswith("@"):
            continue
        lo = starts[idx - 1][0] + 1 if idx > 0 else 0
        j, top, bal = i - 1, i, 0
        while j >= lo:
            s = code[j].strip()
            if not s:
                j -= 1
                continue
            if s.startswith("@") or bal > 0:
                top = j
                bal += s.count("[") - s.count("]")
                j -= 1
                continue
            break
        attr_top[idx] = top
    # spans + scopes in one ordered pass
    decls: list[dict] = []
    attr_cmds: list[dict] = []
    exports: list[dict] = []
    scopes: list[list[str]] = []
    for pos, (i, kind, payload) in enumerate(starts):
        if kind == "@namespace":
            for idn in _DOTTED_RE.findall(payload)[1:]:  # skip the keyword itself
                for part in idn.split("."):
                    scopes.append([part])
            continue
        if kind == "@attribute":
            m = re.search(r"\[[^\]]*?\bextern\s+\"([^\"]+)\"", lines[i])
            if m:
                tgts = _DOTTED_RE.findall(lines[i][m.end():])
                if tgts:
                    attr_cmds.append({"line": i + 1, "sym": m.group(1), "targets": tgts,
                                      "scopes": [list(s) for s in scopes]})
            continue
        if kind == "@export":
            line = code[i]
            parts = _DOTTED_RE.findall(line)[1:]
            if len(parts) >= 2:
                ns, names = parts[0], parts[1:]
                exports.append({"ns": ns, "names": names})
            continue
        if kind in ("@section", "@mutual"):
            scopes.append([])
            continue
        if kind == "@end":
            parts = [p for idn in _DOTTED_RE.findall(payload)[1:] for p in idn.split(".")]
            for _ in range(max(1, len(parts))):
                if scopes:
                    scopes.pop()
            continue
        if kind.startswith("@"):
            continue
        kw, name = kind, payload
        if not name:
            decls.append({"anonymous": True, "kind": kw, "start": i + 1, "end": i + 1,
                          "attrs": [], "prefix": "", "idx": pos})
            continue
        if name.startswith("_root_."):
            qual = [name[7:]]
        else:
            qual = [p for scope in scopes for p in scope] + [name]
        q = ".".join(qual)
        top = attr_top[pos]
        attrs = [lines[j] for j in range(top, i) if lines[j].strip()]
        stripped, _ = _strip_leading_attrs(code[i])
        m = _DECL_RE.match(stripped)
        prefix = stripped[:m.start(1)] if m else ""
        # end: next command's attach-top (or EOF), minus trailing blank code
        nxt = starts[pos + 1][0] if pos + 1 < len(starts) else n
        if pos + 1 < len(starts) and (pos + 1) in attr_top:
            nxt = min(nxt, attr_top[pos + 1])
        end = nxt - 1
        while end > i and not code[end].strip():
            end -= 1
        decls.append({"q": q, "kind": kw, "start": i + 1, "end": end + 1,
                      "attrs": attrs, "prefix": prefix, "idx": pos, "atop": top})
    # `variable` Ref binders apply file-wide (section scoping and include/omit
    # are not tracked: over-approximation, in the propose direction). They are
    # refs only, never locals: a name in scope may hide a call only where that
    # is certain, and a file-wide variable is not certain anywhere. A variable
    # command runs to the next command start, so continuations are scanned too.
    var_refs: set[str] = set()
    for si, (i, kind, _) in enumerate(starts):
        if kind != "@other" or not _VARIABLE_RE.match(code[i]):
            continue
        end = starts[si + 1][0] if si + 1 < len(starts) else n
        for ln in code[i:end]:
            for rx in (_BINDER_RE, _BRACE_BINDER_RE):
                for m in rx.finditer(ln):
                    if "Ref" in m.group(2):
                        var_refs.update(m.group(1).split())
    return {"rel": rel, "imports": imports, "decls": decls, "code": code, "lines": lines,
            "attr_cmds": attr_cmds, "exports": exports, "var_refs": sorted(var_refs)}


_EXTERN_RE = re.compile(r"@\[[^\]]*?\bextern\s+\"([^\"]+)\"")
_WORD_RE = re.compile(r"\w+", re.UNICODE)
_SORRY_WORDS = ("sorry", "admit")
# `$` glued to an ident start, paren or bracket is an antiquotation (macro
# template); `$` with space after it is application (`id $ sorry`) and reads
# normally — uncertain shapes read and over-report, never skip
_ANTIQ_RE = re.compile(r"\$([^\W\d]|[(\[])")


def _comment_only_stripped(text: str) -> list[str]:
    """Per-line code with comments blanked but strings scanned (the
    metaprogram's ``stripLine`` rule, ported exactly so native-decide
    counts agree across readers)."""
    out, depth = [], 0
    for line in text.split("\n"):
        buf, i = [], 0
        while i < len(line):
            two = line[i:i + 2]
            if depth == 0 and two == "--":
                break
            if two == "/-":
                depth += 1
                i += 2
                continue
            if two == "-/" and depth > 0:
                depth -= 1
                i += 2
                continue
            if depth == 0:
                buf.append(line[i])
            i += 1
        out.append("".join(buf))
    return out


def _native_lines(text: str) -> list[int]:
    """1-based lines mentioning ``native_decide`` (whole word, comments off)."""
    return [no for no, ln in enumerate(_comment_only_stripped(text), 1)
            if "native_decide" in _WORD_RE.findall(ln)]


def _enclosing(named: list[dict], line: int) -> dict | None:
    """The named decl whose span holds ``line`` (spans never nest here)."""
    for d in named:
        if d["start"] <= line <= d["end"]:
            return d
    return None


def _ref_names(code: list[str], d: dict) -> set[str]:
    """Names bound to ``Ref``-typed values: header binders whose type
    mentions ``Ref`` (substring), plus same-line ``let x <- ...mkRef``."""
    names: set[str] = set()
    hdr_end = d["start"]
    for ln in range(d["start"], d["end"] + 1):
        hdr_end = ln
        if ":=" in code[ln - 1]:
            break
    for ln in range(d["start"], hdr_end + 1):
        for m in _BINDER_RE.finditer(code[ln - 1]):
            if "Ref" in m.group(2):
                names.update(m.group(1).split())
        for m in _BRACE_BINDER_RE.finditer(code[ln - 1]):
            if "Ref" in m.group(2):
                names.update(m.group(1).split())
    for ln in range(d["start"], d["end"] + 1):
        m = _MKREF_RE.search(code[ln - 1])
        if m:
            names.add(m.group(1))
    return names


def _local_names(code: list[str], d: dict) -> set[str]:
    """Bound names excluded from call candidacy (header binders plus
    ``let``/``fun`` names; match-arm and where-bound names may still
    mis-resolve)."""
    out: set[str] = set()
    for ln in range(d["start"], d["end"] + 1):
        for m in _BINDER_RE.finditer(code[ln - 1]):
            out.update(m.group(1).split())
        # brace binders stay out: a name in scope may hide a call only
        # where that is certain, and `{...}`/`[...]` shapes are not certain
        # (cf. _ref_names, where they are only refs, never suppressions)
        for m in re.finditer(rf"\b(?:let|fun)\s+({_ID})", code[ln - 1]):
            out.add(m.group(1))
    return out


def _is_op(ident: str) -> str | None:
    """'read'/'write' when a dotted ident is a ref-operator spelling, else None."""
    for s in _REF_READ:
        if ident.endswith(s):
            return "read"
    for s in _REF_WRITE:
        if ident.endswith(s):
            return "write"
    return None


def _is_task(ident: str) -> bool:
    return ident.endswith("Task.spawn") or ident.endswith(".asTask") or ident == "asTask"


def _action_idents(line: str, at: int) -> list[str]:
    """The spawn's action head: the first ident inside the balanced paren
    group after the token, or the bare ident glued to it by whitespace
    (`fun`/`do` heads resolve to nothing, so closures stay untargeted).
    Multi-line actions miss (the reader is line-scoped)."""
    j = at
    while j < len(line) and line[j] in " \t":
        j += 1
    if j < len(line) and line[j] == "(":
        depth, k = 0, j
        while k < len(line):
            if line[k] == "(":
                depth += 1
            elif line[k] == ")":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        if k >= len(line) or line[k] != ")":
            return []  # unbalanced on this line: a multi-line action
        h = j + 1
        while h < len(line) and line[h] in " \t":
            h += 1
        head = _DOTTED_RE.match(line, h)
        return [head.group(0)] if head and head.start() == h else []
    m = _DOTTED_RE.match(line, j)
    return [m.group(0)] if m and m.start() == j else []


_READ_TAILS = (".get", ".ptrEq")
_WRITE_TAILS = (".set", ".swap", ".take", ".put", ".modify", ".modifyGet",
                ".modifyUnsafe", ".modifyGetUnsafe")

_FN_OF = {"def": "method", "abbrev": "method", "opaque": "method", "instance": "method",
          "theorem": "theorem", "lemma": "theorem", "axiom": "axiom"}


def _digest(lines: list[str]) -> str:
    import hashlib
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def _mod_of_rel(rel: str) -> str:
    return rel[:-len(".lean")].replace("/", ".") if rel.endswith(".lean") else rel


def _dir_of_rel(rel: str) -> str:
    return "/".join(rel.split("/")[:-1])


def is_weak_raw(raw: dict) -> bool:
    """True when a raw doc was read as text (weak grade, never confirmable).

    The provenance mark says so, or the weak shape does (trust grade or
    ``*_spotted`` lists): a stripped mark refuses too, not just a present one.
    """
    if not isinstance(raw, dict):
        return False
    if (raw.get("provenance") or {}).get("reader") == READER:
        return True
    trust = raw.get("lean_trust")
    if not isinstance(trust, dict):
        return False
    return trust.get("grade") in ("weak", READER) or any(
        k.endswith("_spotted") for k in trust)


def is_weak_facts(facts) -> bool:
    """True when built facts carry a weak provenance (mark or shape-attested; survives the dxfacts
    codec via ``_derived``)."""
    derived = getattr(facts, "_derived", None) or {}
    return (derived.get("provenance") or {}).get("reader") == READER


def emit_tree(sources: dict[str, str]) -> dict:
    """A dxfacts_raw-shaped document (grade ``lean-text``) for ``{rel: text}``. Pure: no IO."""
    scans = {rel: _scan_file(rel, text) for rel, text in sorted(sources.items())}
    table: dict[str, list[str]] = {}
    declared: set[str] = set()
    for sc in scans.values():
        for d in sc["decls"]:
            if not d.get("anonymous"):
                table.setdefault(d["q"].rsplit(".", 1)[-1], []).append(d["q"])
                declared.add(d["q"])
    for sc in scans.values():  # `export NS (a b)`: bare `a` also resolves to `NS.a`
        for e in sc["exports"]:
            for a in e["names"]:
                full = f"{e['ns']}.{a.rsplit('.', 1)[-1]}"
                if full in declared:
                    table.setdefault(a.rsplit(".", 1)[-1], []).append(full)
    for v in table.values():
        v[:] = sorted(set(v))
    word_shadowed = "sorry" in table or "admit" in table
    fns: list[dict] = []
    classes: list[dict] = []
    starts: list[dict] = []
    stats = {"files": len(scans), "decls": 0, "anonymous_skipped": 0,
             "weak_untargeted_starts": 0, "weak_receiverless_ops": 0,
             "sorry_word_shadowed": word_shadowed}
    sorry: list[dict] = []
    axioms: list[dict] = []
    unsafe: list[str] = []
    partial: list[str] = []
    native: list[dict] = []
    extern: list[dict] = []
    call_edges: dict[str, set[str]] = {}
    for rel, sc in sorted(scans.items()):
        code = sc["code"]
        named = [d for d in sc["decls"] if not d.get("anonymous")]
        stats["anonymous_skipped"] += sum(1 for d in sc["decls"] if d.get("anonymous"))
        for ac in sc["attr_cmds"]:
            for t in ac["targets"]:
                q = t[7:] if t.startswith("_root_.") else t if "." in t else ".".join(
                    [p for scope in ac["scopes"] for p in scope] + [t])
                extern.append({"decl": q, "sym": ac["sym"], "file": rel, "line": ac["line"]})
        for ln in _native_lines("\n".join(sc["lines"])):
            enc = _enclosing(named, ln)
            native.append({"file": rel, "line": ln, "decl": enc["q"] if enc else None})
        if not word_shadowed:
            sorry_words = set(_SORRY_WORDS)
            for ln0, ln in enumerate(code, 1):
                if set(_WORD_RE.findall(ln)) & sorry_words:
                    # skipped template lines never attribute: a sorry in macro
                    # template text is spotted, never hung on a declaration
                    enc = None if _ANTIQ_RE.search(ln) else _enclosing(named, ln0)
                    sorry.append({"file": rel, "line": ln0, "decl": enc["q"] if enc else None})
        for d in named:
            stats["decls"] += 1
            kind, q = d["kind"], d["q"]
            words = set(re.findall(r"\w+", d["prefix"], re.UNICODE))
            if kind in ("inductive", "structure", "class"):
                classes.append({"name": q, "file": rel, "module": _mod_of_rel(rel),
                                "kind": _KIND_OF[kind], "start": d["start"], "end": d["end"],
                                "public": "private" not in words, "abstract": False,
                                "bases": [], "lib_ancestors": [],
                                "digest": _digest(sc["lines"][d["start"] - 1:d["end"]]),
                                "fields": [], "ctors": []})
                continue
            if kind == "axiom":
                axioms.append({"decl": q, "file": rel, "line": d["start"]})
            if "unsafe" in words:
                unsafe.append(q)
            if "partial" in words:
                partial.append(q)
            for ln in range(d["atop"], d["start"]):
                raw_ln, code_ln = sc["lines"][ln], code[ln]
                got = None
                for m in _EXTERN_RE.finditer(raw_ln):
                    if code_ln[m.start():m.start() + 2] != "  ":
                        got = m.group(1)   # `[@` sits in code, not in a comment
                        break
                if got is not None:
                    extern.append({"decl": q, "sym": got, "file": rel, "line": d["start"]})
                    break
            refs = _ref_names(code, d) | set(sc["var_refs"])
            locals_ = _local_names(code, d)
            targets: dict[str, int] = {}
            accesses: list[dict] = []
            for ln in range(d["start"], d["end"] + 1):
                idents = _DOTTED_RE.findall(code[ln - 1])
                spans = [(m.group(0), m.start()) for m in _DOTTED_RE.finditer(code[ln - 1])]
                for pos_i, (ident, at) in enumerate(spans):
                    if _is_task(ident):
                        if ident == q or ident == q.rsplit(".", 1)[-1]:
                            continue  # the operator's own name, not a use
                        tgts = sorted({t for x in _action_idents(code[ln - 1], at + len(ident))
                                       if x.split(".", 1)[0] not in locals_
                                       for t in table.get(x.rsplit(".", 1)[-1], [])})
                        starts.append({"kind": "thread", "targets": tgts, "function": q,
                                       "file": rel, "line": ln, "text": ident,
                                       "api": "task", "workers": None, "executor": ""})
                        if not tgts:
                            stats["weak_untargeted_starts"] += 1
                        continue
                    rw = _is_op(ident)
                    recv = None
                    if rw is not None:
                        rest = [x for x, _ in spans[pos_i + 1:]]
                        recv = rest[0].split(".", 1)[0] if rest else None
                        if recv is None:
                            stats["weak_receiverless_ops"] += 1
                            continue
                    elif "." in ident:
                        head, tail = ident.rsplit(".", 1)[0].split(".", 1)[0], "." + ident.rsplit(".", 1)[1]
                        if head in refs and tail in _READ_TAILS + _WRITE_TAILS:
                            rw = "read" if tail in _READ_TAILS else "write"
                            recv = ident[:-len(tail)] or head  # tails carry their dot
                    if rw is not None and recv is not None:
                        accesses.append({"state": f"VAR({recv})", "rw": rw, "line": ln,
                                         "via": "attribute", "held": [], "construction": False,
                                         "sync": False, "volatile": False, "final": False,
                                         "static": False, "recv": "?", "value": "?",
                                         "op": ident})
                        continue
                    head = ident.split(".", 1)[0]
                    if head in locals_:
                        continue
                    if ln == d["start"] and ident == q.rsplit(".", 1)[-1]:
                        continue  # the header names the decl; it is not a call
                    for t in table.get(ident.rsplit(".", 1)[-1], []):
                        targets.setdefault(t, ln)
            call_edges[q] = set(targets)
            calls = [{"status": "proj", "targets": [t], "held": [], "line": ln, "text": t}
                     for t, ln in sorted(targets.items(), key=lambda kv: (kv[1], kv[0]))]
            fns.append({"q": q, "class": "", "file": rel, "module": _mod_of_rel(rel),
                        "kind": _FN_OF.get(kind, "method"), "start": d["start"], "end": d["end"],
                        "public": "private" not in words, "static": False,
                        "synchronized": False, "safety": "unsafe" if "unsafe" in words else "",
                        "digest": _digest(sc["lines"][d["start"] - 1:d["end"]]),
                        "calls": calls, "accesses": accesses, "acquires": [],
                        "refs": sorted(targets), "type": ""})
    # transitive trust users over name-resolved calls (visited-guarded BFS)
    callers: dict[str, set[str]] = {}
    for q, ts in call_edges.items():
        for t in ts:
            callers.setdefault(t, set()).add(q)

    def _users(seeds: set[str]) -> set[str]:
        known, work = set(seeds), sorted(seeds)
        while work:
            for u in sorted(callers.get(work.pop(), ())):
                if u not in known:
                    known.add(u)
                    work.append(u)
        return known - seeds

    sorry_seeds = {s["decl"] for s in sorry if s["decl"]}
    sorry_trans = sorted(_users(sorry_seeds))
    ax_users: dict[str, list[str]] = {}
    for a in axioms:
        for u in sorted(_users({a["decl"]})):
            ax_users.setdefault(u, []).append(a["decl"])
    fns.sort(key=lambda f: f["q"])
    classes.sort(key=lambda c: c["name"])
    starts.sort(key=lambda s: (s["file"], s["line"], s["function"], s["text"]))
    seen_q: set[str] = set()
    for f in fns:
        if f["q"] in seen_q:
            stats["shadowed_rows"] = stats.get("shadowed_rows", 0) + 1
        seen_q.add(f["q"])
    seen_extern: dict[tuple[str, str], dict] = {}
    for e in extern:
        seen_extern.setdefault((e["decl"], e["sym"]), e)
    trust = {"grade": "weak",
             "sorry_spotted": sorted(sorry, key=lambda r: (r["file"], r["line"])),
             "sorry_trans_spotted": sorry_trans,
             "axioms_spotted": sorted(axioms, key=lambda r: (r["file"], r["line"])),
             "axiom_users_spotted": [{"decl": u, "axioms": sorted(ax)}
                                     for u, ax in sorted(ax_users.items())],
             "unsafe_spotted": sorted(unsafe), "partial_spotted": sorted(partial),
             "native_spotted": sorted(native, key=lambda r: (r["file"], r["line"])),
             "extern_spotted": sorted(seen_extern.values(), key=lambda r: (r["decl"], r["sym"]))}
    limits = ["text-weak: names resolve by spelling (shadowing conflates, generated code invisible)",
              "text-weak: ref identity is the receiver-name spelling; joins are not rows; `variable` Ref binders apply file-wide; Ref types with parentheses are missed in `(...)` binders only",
              "text-weak: trust lists spot words (never absence); sorry outside named declarations is unattributed, no transitive users",
              "text-weak: nested where-definitions are missed; lines with antiquotations (`$x`, `$(...)`) are skipped as macro templates; string interpolation with quotes may mis-split spans",
              "text-weak: same-name declarations across files shadow (last file wins); shadowed rows counted",
              "text-weak: spawn targets resolve to the action head on the same line (closures miss)",
              "text-weak: calls/accesses/spawns come from named declaration spans only; anonymous blocks, metacommands and `#...` lines contribute trust spots, not edges"]
    return {"dxfacts_raw": 3, "language": "lean",
            "provenance": {"reader": READER},
            "files": [{"path": rel, "package": _dir_of_rel(rel), "error": None}
                      for rel in sorted(scans)],
            "classes": classes, "functions": fns, "starts": starts,
            "imports": {rel: sc["imports"] for rel, sc in sorted(scans.items())},
            "lean_trust": trust, "stats": stats, "limits": limits}
