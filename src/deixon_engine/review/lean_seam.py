"""The Lean<->C ``@[extern]`` seam check: pair each ``standard``-backend extern row with the C
function of its symbol and check arity plus basic type families (objects vs scalar ints vs
floats vs void). Buckets: ok / mismatch / unpaired_lean / unpaired_c / dup_c / overloads /
unsupported_c / needs_human (non-C backends, adhoc/inline/opaque kinds, instance args,
callbacks, off-table types) / suspicious. ``gate`` fails on mismatch, unpaired_lean or dup_c.

The C parse is regex-grade (single-line signatures; varargs, function pointers, K&R and
multi-line signatures land in ``unsupported_c``, counted never silent). A tree-sitter grammar
is the follow-up, not v0.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..errors import Refusal

C_KEYWORDS = {"if", "while", "for", "switch", "return", "sizeof", "typedef"}
# last words that mark a statement, not a declaration (`return f(x);` is a call)
RET_KEYWORDS = C_KEYWORDS | {"case", "goto", "break", "continue", "else", "do"}
SIG = re.compile(
    r"^\s*(?:(?:static|inline|extern|const)\s+)*"
    r"(?P<ret>[\w\s\*\(\)]+?)\s+(?P<name>[A-Za-z_]\w*)\s*"
    r"\((?P<params>[^;{}]*)\)\s*(?:\{|;)"
)
CHECK_BACKENDS = {"all", "c"}

LEAN_OBJ = {"Nat", "Int", "String", "Array", "List", "ByteArray", "Substring",
            "Name", "Expr", "Syntax", "FileMap", "Task"}
LEAN_INT = {"UInt8", "UInt16", "UInt32", "UInt64", "USize", "Bool", "Char"}


def strip_comments(text: str) -> str:
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(" " * (j - i + 1))
            i = j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("\n" * text.count("\n", i, j))
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def split_top_commas(s: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for c in s:
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    parts.append("".join(cur))
    return parts


def norm_c_type(t: str) -> str:
    t = re.sub(r"\b(const|volatile|struct|enum|union)\b", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t.replace("* ", "*").replace(" *", "*")


def c_family(t: str) -> str:
    n = norm_c_type(t)
    if "lean_obj" in n or n in ("lean_object*", "lean_object *"):
        return "obj"
    if n == "void":
        return "void"
    if re.fullmatch(r"(unsigned\s+|signed\s+|long\s+|short\s+)*(int|char|long|short|size_t|"
                    r"u?int(8|16|32|64)_t|bool|_Bool)\*?", n) and "*" not in n:
        return "int"
    if n in ("float", "double"):
        return "float"
    return "other"


def lean_family(sx: str) -> str:
    sx = (sx or "").strip()
    if sx.startswith("PI("):
        return "callback"
    m = re.match(r"(?:APP\()*CONST\(([A-Za-z0-9_.]+)\)", sx)
    head = m.group(1).rsplit(".", 1)[-1] if m else ""
    if head in LEAN_OBJ:
        return "obj"
    if head in LEAN_INT:
        return "int"
    if head == "Float":
        return "float"
    if head in ("Unit", "Empty", "PUnit"):
        return "void"
    return "other"


def parse_c_file(path: str | Path) -> tuple[list[dict], list[dict], list[str]]:
    """(signatures, unsupported, suspicious) of one C file: every entry has file+line."""
    path = Path(path)
    text = strip_comments(path.read_text())
    sigs, unsupported, suspicious = [], [], []
    for ln, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.strip().startswith("#"):
            continue
        if re.match(r"^\s*[\w\s\*]+\s+[A-Za-z_]\w*\s*\([^;{}]*\)\s+[^=;{}]+;\s*\{", line):
            nm = re.search(r"([A-Za-z_]\w*)\s*\(", line)
            unsupported.append({"file": str(path), "line": ln, "name": nm.group(1) if nm else "?",
                                "reason": "K&R definition"})
            continue
        m = SIG.match(line)
        if not m:
            if re.search(r"\)\s*\{", line):
                suspicious.append(f"{path}:{ln}: probable multi-line/K&R definition")
            continue
        name = m.group("name")
        if name in C_KEYWORDS:
            continue
        ret_words = m.group("ret").split()
        if not ret_words:
            # a real header holds lines the single-line signature regex half-matches (a macro body, a
            # declaration whose prefix is only whitespace). Counted, never a crash: reaching the seam on
            # a real tree is what made this reachable at all.
            suspicious.append(f"{path}:{ln}: declaration with no readable return type")
            continue
        if ret_words[-1] in RET_KEYWORDS:
            continue
        raw_params = m.group("params").strip()
        if raw_params in ("", "void"):
            params: list[str] | None = []
        elif "..." in raw_params:
            unsupported.append({"file": str(path), "line": ln, "name": name,
                                "reason": "variadic"})
            continue
        else:
            params = []
            bad = None
            for p in split_top_commas(raw_params):
                p = p.strip()
                if "(*" in p or "*)" in p:
                    bad = "function pointer"
                    break
                words = p.split()
                if len(words) < 2:
                    bad = f"abstract/K&R parameter {p!r}"
                    break
                body, last = " ".join(words[:-1]), words[-1]
                star = last[: len(last) - len(last.lstrip("*"))]
                params.append((body + " " + star).strip())
            if bad:
                unsupported.append({"file": str(path), "line": ln, "name": name,
                                    "reason": bad})
                continue
        sigs.append({"file": str(path), "line": ln, "name": name,
                     "ret": m.group("ret").strip(),
                     "params": params,
                     "def": line[m.end() - 1] == "{",
                     "static": "static" in line[m.start():m.start("ret")].split()})
    return sigs, unsupported, suspicious


def collect_c(c_dirs: list[str | Path]) -> tuple[list[dict], list[dict], list[str]]:
    """Every C signature under the given dirs (``.c``/``.h``/``.cpp``/``.cc``), sorted for stable bytes."""
    sigs: list[dict] = []
    unsupported: list[dict] = []
    suspicious: list[str] = []
    for d in c_dirs:
        for f in sorted(Path(d).rglob("*")):
            if f.suffix in (".c", ".h", ".cpp", ".cc") and f.is_file():
                s, u, w = parse_c_file(f)
                sigs += s
                unsupported += u
                suspicious += w
    sigs.sort(key=lambda s: (s["name"], s["file"], s["line"]))
    unsupported.sort(key=lambda s: (s["file"], s["line"], s["name"]))
    return sigs, unsupported, sorted(suspicious)


def _conform(extern: dict, c: dict, needs_human: list[dict]) -> list[str]:
    """Mismatch reasons between one extern row and its C signature (empty: conforming)."""
    problems = []
    if len(c["params"]) != extern["lean_arity"]:
        problems.append(f"arity: lean {extern['lean_arity']} vs C {len(c['params'])}")
    for i, (lp, cp) in enumerate(zip(extern["lean_params"], c["params"])):
        lf, cf = lean_family(lp), c_family(cp)
        if lf in ("obj", "int", "float", "void") and cf in ("obj", "int", "float", "void"):
            if lf != cf:
                problems.append(f"param {i}: lean {lf} vs C {cf} ({cp})")
        else:
            needs_human.append({"decl": extern["decl"], "sym": extern.get("sym"),
                                "reason": f"param {i} not in the family table (lean {lf}, C {cf})"})
    lf, cf = lean_family(extern["lean_result"]), c_family(c["ret"])
    if lf in ("obj", "int", "float", "void") and cf in ("obj", "int", "float", "void"):
        if lf != cf:
            problems.append(f"return: lean {lf} vs C {cf} ({c['ret']})")
    else:
        needs_human.append({"decl": extern["decl"], "sym": extern.get("sym"),
                            "reason": f"return not in the family table (lean {lf}, C {cf})"})
    return problems


class SeamRefused(Refusal):
    """The seam check was refused: the facts cannot support it."""


def check(doc: dict, c_dirs: list[str | Path]) -> dict:
    """The seam report for an extractor document over C dirs (all buckets sorted, deterministic)."""
    from ..index.lean_text import is_weak_raw
    if not isinstance(doc, dict):
        raise SeamRefused("the seam check needs a facts document and got none — re-run with "
                          "facts present")
    if is_weak_raw(doc):
        raise SeamRefused("these facts were read as text (weak grade): the seam check needs "
                          "elaborated extern rows — have the tree's owner export them (option D "
                          "step 2) and re-run")
    trust = doc.get("lean_trust")
    if not isinstance(trust, dict) or not isinstance(trust.get("extern"), list):
        raise SeamRefused("the seam check needs a closed extern list (lean_trust.extern): this "
                          "document has none — have the tree's owner export elaborated facts "
                          "(option D step 2) and re-run")
    sigs, unsupported, suspicious = collect_c(c_dirs)
    by_sym: dict[str, list[dict]] = {}
    for s in sigs:
        by_sym.setdefault(s["name"], []).append(s)
    ok, mismatch, unpaired_lean, needs_human = [], [], [], []
    used: set[str] = set()
    for e in sorted(trust["extern"], key=lambda e: e["decl"]):
        decl, sym = e["decl"], e.get("sym")
        if e["kind"] != "standard" or e["backend"] not in CHECK_BACKENDS:
            needs_human.append({"decl": decl, "sym": sym,
                                "reason": f"{e['kind']}/{e['backend']} entry"})
            continue
        if e.get("has_instances"):
            needs_human.append({"decl": decl, "sym": sym,
                                "reason": "instance args (arity unchecked)"})
            continue
        if sym is None or sym not in by_sym:
            unpaired_lean.append({"decl": decl, "sym": sym})
            continue
        used.add(sym)
        defs = [s for s in by_sym[sym] if s["def"]] or by_sym[sym]
        c = defs[0]
        problems = _conform(e, c, needs_human)
        row = {"decl": decl, "sym": sym, "c": f"{c['file']}:{c['line']}"}
        if problems:
            mismatch.append(row | {"problems": problems})
        else:
            ok.append(row)
    # duplicates: same name, same arity and same parameter types, defined twice.
    # Overloads (different arity or types) are legal C++; `static` definitions
    # are per translation unit, the rest program-wide.
    dup_c = []
    over = []
    for s, xs in sorted(by_sym.items()):
        defs = [x for x in xs if x["def"]]
        if len(defs) < 2:
            continue
        groups: dict[tuple, list] = {}
        for x in defs:
            key = ((x["file"],) if x["static"] else ()) + (len(x["params"]),
                                                           tuple(norm_c_type(p) for p in x["params"]))
            groups.setdefault(key, []).append(x)
        for g in groups.values():
            if len(g) > 1:
                dup_c.append({"sym": s, "at": [f"{x['file']}:{x['line']}" for x in g]})
        sigs = {(len(x["params"]), tuple(norm_c_type(p) for p in x["params"])) for x in defs}
        if len(sigs) > 1:
            over.append(s)
    return {"ok": ok, "mismatch": mismatch, "unpaired_lean": unpaired_lean,
            "unpaired_c": sorted(s for s in by_sym if s not in used),
            "dup_c": dup_c, "overloads": over, "unsupported_c": unsupported,
            "needs_human": sorted(needs_human, key=lambda n: (n["decl"], n["reason"])),
            "suspicious": suspicious}


def gate(report: dict) -> list[str]:
    """Gate failures (empty: the seam holds): mismatch, unpaired_lean, dup_c."""
    out = [f"{m['decl']} ({m['sym']}) at {m['c']}: {'; '.join(m['problems'])}"
           for m in report["mismatch"]]
    out += [f"{u['decl']} ({u['sym']}): no C definition found" for u in report["unpaired_lean"]]
    out += [f"{d['sym']}: defined at {', '.join(d['at'])}" for d in report["dup_c"]]
    return out
