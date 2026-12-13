"""The facts a security slice must establish, read off the tree.

These are the profile's obligations answered from the code index and the concurrency facts — never from
the model, never from a claim. Each one is a separate answer with its evidence, so a refusal names the
fact that failed instead of a headline:

- ``peer-origin``: the fault site is reached from a public inbound entry over the project's own calls;
- ``async-transport``: the field's writer runs on a completion listener the publisher registers and does
  not wait for;
- ``publish-before-assign``: the state the reader's guard validates is written before that registration;
- ``null-sink``: the use at the fault line is unguarded — no null test of the field between the sink's
  entry and the use, and the answer names that use as ``file:line`` so a reader can go to it.

Java is the only language with this reader today: the obligations are about a listener registration and a
field use, and the Java facts are the only ones that model a lambda target as a function. A tree of
another language gets ``missing`` on every obligation rather than a guess.

Nothing here runs the code; the facts are the extractor's.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .profile import PROFILE_PEER_KEX_RACE, Profile


@dataclass(frozen=True)
class ObligationResult:
    id: str
    passed: bool
    evidence: str
    missing: str = ""


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1] if name else name


def _two(name: str) -> str:
    """The class and the member: ``AbstractSessionIoHandler.messageReceived``."""
    return ".".join(name.rsplit(".", 2)[-2:])


def _region(fn: str, functions: dict, depth: int = 4) -> set[str]:
    """The function and everything it reaches over resolved project calls (bounded)."""
    seen: set[str] = set()
    queue = [(fn, 0)]
    while queue:
        name, d = queue.pop()
        if name in seen or name not in functions:
            continue
        seen.add(name)
        if d >= depth:
            continue
        for c in functions[name].get("calls", []):
            for t in c.get("targets") or []:
                queue.append((t, d + 1))
    return seen


def _call_targets(functions: dict, fn: str) -> list[dict]:
    return list((functions.get(fn) or {}).get("calls", []))


def _lines(root: Path, rel: str) -> list[str]:
    try:
        return (Path(root) / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _field_written_at(functions: dict, fn: str, line: int) -> str | None:
    for a in (functions.get(fn) or {}).get("accesses", []):
        if a.get("rw") == "write" and a.get("line") == line and not a.get("construction"):
            return a.get("state")
    return None


def from_inputs(inputs, actors: dict, *, root: str | Path, sink_line: int | None = None,
                profile: Profile = PROFILE_PEER_KEX_RACE) -> list[ObligationResult]:
    """Answer every obligation of ``profile`` for one tree. ``inputs`` is what ``java_inputs`` returns."""
    root = Path(root)
    functions = getattr(inputs.facts, "functions", None) or {}
    entry, publisher = actors.get("entry"), actors.get("publisher")
    writer, sink = actors.get("writer"), actors.get("sink")
    out: list[ObligationResult] = []

    def add(oid: str, passed: bool, evidence: str, missing: str = "") -> None:
        out.append(ObligationResult(oid, passed, evidence, missing))

    # -- peer-origin: entry -> ... -> sink over resolved calls, entry public -------------------------
    chain: list[str] = []

    def walk(name: str, path: list[str]) -> list[str] | None:
        if name == sink:
            return path
        if len(path) > 6:
            return None
        for c in _call_targets(functions, name):
            for t in c.get("targets") or []:
                if t in path:
                    continue
                got = walk(t, path + [f"{t}:{c.get('line')}"])
                if got is not None:
                    return got
        return None

    if entry and sink and entry in functions and sink in functions:
        got = walk(entry, [f"{entry}:{functions[entry].get('line')}"])
        if got is None:
            add("peer-origin", False, f"{_short(entry)} reaches no call chain to {_short(sink)} within 6 calls",
                "no resolved call path from the inbound entry to the fault site")
        else:
            chain = got
            add("peer-origin", True,
                f"{_short(entry)} (inbound entry) reaches {_short(sink)} over resolved calls: "
                + " -> ".join(_short(x.rsplit(':', 1)[0]) + ":" + x.rsplit(':', 1)[1] for x in chain))
    else:
        add("peer-origin", False, "the entry or the sink function is not in the tree's facts",
            "actors.entry / actors.sink name no function of this tree")

    # -- async-transport: the writer is an addListener lambda target, and the publisher does not wait --
    listener = None
    calls = _call_targets(functions, publisher or "")
    for c in calls:
        text = (c.get("text") or "")
        if not any(m in text for m in ("addListener", "addCallback", "onComplete", "whenComplete",
                                       "addCompletionListener", "thenAccept", "thenRun")):
            continue
        # the callback is an argument on the same line: the writer is its target, or is reached from it
        for arg in calls:
            if arg.get("status") != "arg" or arg.get("line") != c.get("line"):
                continue
            for t in arg.get("targets") or []:
                if t == writer or (writer or "") in _region(t, functions):
                    listener = c
                    break
        if listener is not None:
            break
    if listener is None:
        add("async-transport", False,
            f"no registration of {_short(writer or '?')} as a completion listener in {_short(publisher or '?')}",
            "the writer is not reached as a listener callback, so the assignment may be inline and the window empty")
    else:
        blocking = (functions.get(publisher) or {}).get("blocking") or []
        after = [b for b in blocking if (b.get("line") if isinstance(b, dict) else 0) >= (listener.get("line") or 0)]
        add("async-transport", not after,
            f"{_short(publisher)} registers {_short(writer)} as a callback at line {listener.get('line')} "
            f"({(listener.get('text') or '')[:70]!r}) and returns without waiting"
            if not after else
            f"{_short(publisher)} registers the callback at line {listener.get('line')} but blocks after it "
            f"({len(after)} blocking call(s)): the listener may run before the registration returns",
            "" if not after else "the publisher waits, so the completion is not a later event")

    # -- publish-before-assign: a state read in the sink's region, written in the publisher's region ---
    publisher_lines = set()
    for f in _region(publisher or "", functions, depth=2):
        for a in (functions.get(f) or {}).get("accesses", []):
            if a.get("rw") == "write" and a.get("line") is not None:
                publisher_lines.add((a.get("state"), a.get("line"), f))
    listener_line = listener.get("line") if listener else None
    sink_reads = {a.get("state") for f in _region(sink or "", functions, depth=2)
                  for a in (functions.get(f) or {}).get("accesses", []) if a.get("rw") == "read"}
    state_hits = [(s, ln, f) for (s, ln, f) in publisher_lines
                  if s in sink_reads and (listener_line is None or ln <= listener_line)]
    if not state_hits:
        add("publish-before-assign", False,
            f"no state read by {_short(sink or '?')}'s region is written by {_short(publisher or '?')} "
            f"before the listener registration",
            "the precondition the reader validates is not published before the window opens")
    else:
        s, ln, f = sorted(state_hits, key=lambda h: h[1] or 0)[0]
        add("publish-before-assign", True,
            f"{s.rsplit('.', 1)[-1]} is written in {_short(f)} at line {ln}, before "
            f"{_short(publisher)} registers the listener at line {listener_line}, and {_short(sink)}'s "
            f"region reads it")

    # -- null-sink: the fault line's read, and no null test above it --------------------------------
    sink_fn = functions.get(sink or "") or {}
    reads = [a for a in sink_fn.get("accesses", []) if a.get("rw") == "read" and a.get("line") is not None]
    focal = next((a for a in reads if sink_line is not None and a.get("line") == sink_line), None)
    if focal is None and reads:
        focal = reads[-1]
    if focal is None:
        add("null-sink", False, f"{_short(sink or '?')} reads no field in the facts",
            "no guarded read to test")
    else:
        field = (focal.get("state") or "").rsplit(".", 1)[-1]
        start = sink_fn.get("line") or 1
        end = focal.get("line") or start
        # The use site as ``file:line``, the shape every other location in a manifest is written in (the sink pin,
        # the confirmation's ``at``): a line number alone cannot be checked against a tree, and this answer is the
        # one that says where the unguarded read is.
        site = f"{sink_fn.get('file') or '?'}:{end}"
        text = "\n".join(_lines(root, sink_fn.get("file") or "")[start - 1:end])
        tests = [t for t in (f"{field} == null", f"{field} != null", f"requireNonNull({field}",
                             f"Objects.requireNonNull({field}", f"{field} == null ?")
                 if t in text]
        add("null-sink", not tests,
            f"{_short(sink)} reads {field} at {site} with no null test of it between line {start} and the use"
            if not tests else
            f"{_short(sink)} tests {field} before the use ({', '.join(tests)}): the use is guarded",
            "" if not tests else "a null test precedes the use, so the fault is not the unguarded read")

    ab = abort_path(inputs, actors, profile=profile)
    add(ab.id, ab.passed, ab.evidence, ab.missing)
    return out


def abort_path(inputs, actors: dict, *, profile: Profile = PROFILE_PEER_KEX_RACE) -> ObligationResult:
    """Does the fault leave the handler and close the session? The facts, not the model, answer it."""
    functions = getattr(inputs.facts, "functions", None) or {}
    entry = actors.get("entry") or ""
    callers = [n for n, g in functions.items()
               if any(entry in (c.get("targets") or []) for c in g.get("calls", []))]
    hand = None
    for n in sorted(callers):
        for c in functions[n].get("calls", []):
            text = c.get("text") or ""
            if ("exceptionCaught" in text or "close(" in text
                    or re.search(r"\bnew \w*(?:Exception|Error)\b", text)):
                hand = (n, c.get("line"), text.strip()[:60])
                break
        if hand:
            break
    handler = None
    package = entry.rsplit(".", 1)[0].rsplit(".", 1)[-1]
    candidates = [n for n in functions if n.endswith(".exceptionCaught")]

    def _close_call(n: str):
        for f in _region(n, functions, depth=2):
            for c in functions[f].get("calls", []):
                if (c.get("method") == "close" or "close(" in (c.get("text") or "")
                        or c.get("method") == "closeNow"):
                    return (n, f, c.get("line"), (c.get("text") or "").strip()[:50])
        return None

    # a handler in the session's own package that closes directly, before one that only hands the close on
    hits = [(0 if package in n else 1, n, _close_call(n)) for n in candidates]
    hits = sorted([h for h in hits if h[2] is not None], key=lambda h: (h[0], h[1]))
    if hits:
        handler = hits[0][2]
    if hand and handler:
        return ObligationResult(
            "abort-path", True,
            f"{_two(hand[0])} hands the throwable from {_two(entry)} on at line {hand[1]} ({hand[2]!r}); "
            f"{_two(handler[0])} reaches close in {_two(handler[1])} at line {handler[2]} ({handler[3]!r})")
    missing = []
    if not hand:
        missing.append("no caller of the entry hands the throwable on (no wrapping exception, exceptionCaught or "
                       "close beside the call)")
    if not handler:
        missing.append("no exceptionCaught handler reaches close: the fault would be logged, not ended")
    return ObligationResult("abort-path", False, "; ".join(missing), "; ".join(missing))


def read(root: str | Path, actors: dict, *, sink_line: int | None = None,
         profile: Profile = PROFILE_PEER_KEX_RACE) -> list[ObligationResult]:
    """Answer the obligations for ``root`` (loads the tree's facts; Java only)."""
    from ..index.java import is_java_tree, java_inputs
    root = Path(root)
    if not is_java_tree(root):
        return [ObligationResult(o.id, False, "not a Java tree: this profile's facts are read from Java only",
                                 "the obligations need the Java facts (a lambda target is a function there)")
                for o in (*profile.obligations, profile.abort)]
    return from_inputs(java_inputs(root), actors, root=root, sink_line=sink_line, profile=profile)
