"""F4 (progress and timeouts) and F5 (failure model): the temporal questions (deployment questions, step 3).

Without these questions liveness goes effectively unmodelled (few cfgs carry a ``PROPERTY``, few modules use
``WF_``), though many real claims rest on time and timeouts ("hangs forever only with ``timeout=None``") and on a
failure model (crash, kill, drop, silent peer). Each answer here is one model element the skeleton scaffolds (``skeleton/tla.py``):

**F4, per operation** (subject ``progress:<op>``, ``op`` a dotted function name, or its tail ``Pool.close``)::

    "Must `{op}` return once called (every queued job, waiter or request it serves eventually served): yes, yes
     within N seconds, or no?"

stored as ``{"expects_return": bool, "within_s": float | None}``. Yes: the skeleton puts the operation's action under
weak fairness (``Fairness == WF_vars(...)``, conjoined to ``Spec``) and writes a commented-out candidate liveness
property naming it (``CloseReturns == \\A t \\in 1..Threads : pc[t] = "Close" ~> pc[t] = "Done"``), with a
tick-bounded form when ``within_s`` is given. No: the placeholder says so, and no fairness is assumed for it.

**F5, per failure** (subject ``failure:<kind>``)::

    worker_kill      a worker thread or process dies at any point              -> WorkerCrash(w)
    conn_drop        a connection is dropped at any point                       -> ConnDrop
    partition        a peer goes silent (no TCP error: partition, stall)        -> PeerSilent
    peer_restart     the peer or broker restarts (state lost, reconnect)        -> PeerRestart
    process_restart  this process restarts with its persisted state             -> Restart
    hostile_peer     a peer breaks the protocol (malformed or hostile input)    -> HostilePeer
    sigterm          SIGTERM: drain (finish in-flight work, then exit) | kill (stop at any point) | no

stored as yes/no (``sigterm``: drain | kill | no). An enabled failure gets a placeholder action, ``FALSE`` and
``@not-checked`` like every other placeholder, with the template of its effect and of the tag citing the code that
observes it. A failure is never put under fairness.

With no answer, nothing is emitted: the skeleton keeps its bytes (the plan's unanswered default, WF on library-owned
actions, is the agent's to write and the verdict's label to state).
"""

from __future__ import annotations

import ast
import re

from ..layout import STATE

# kind -> (action name, params, what happens, the question's clause, template of the effect, template of the tag)
FAILURES: dict[str, tuple[str, str, str, str, str, str]] = {
    "worker_kill": ("WorkerCrash", "w", "a worker thread or process dies at any point",
                    "a worker thread or process crashes or is killed",
                    'the worker\'s pc to "dead"; what it held stays held, what it had taken is never finished',
                    "the code that notices the death (a Process's exitcode or is_alive, a pool's broken flag)"),
    "conn_drop": ("ConnDrop", "", "a connection is dropped at any point (an error on the next read or write)",
                  "a connection is dropped at any point",
                  "the connection's state to closed; a read or write in flight fails, buffered data is lost",
                  "the read or write that raises (socket.socket.recv, asyncio.StreamReader.read)"),
    "partition": ("PeerSilent", "", "a peer goes silent with no TCP error (a partition or a stalled peer)",
                  "a peer goes silent with no error (a network partition, a stalled peer)",
                  "no message arrives again; only a timeout or a keepalive can end a wait",
                  "the wait that would block (socket.socket.recv with no timeout, a Condition.wait)"),
    "peer_restart": ("PeerRestart", "", "the peer or broker restarts: its state is lost and connections reset",
                     "the peer or broker restarts (its state lost, connections reset)",
                     "the peer's volatile state to its initial value; every connection to it closed",
                     "the reconnect path (the client's connect or on_disconnect)"),
    "process_restart": ("Restart", "", "this process restarts, keeping only its persisted state",
                        "this process restarts and recovers from its persisted state",
                        "every volatile variable to its Init value; persisted variables unchanged",
                        "the recovery code (the journal replay, the startup load)"),
    "hostile_peer": ("HostilePeer", "", "a peer breaks the protocol (malformed, out-of-order or hostile input)",
                     "a peer breaks the protocol (malformed or hostile input)",
                     "any message the parser accepts arrives, in any order",
                     "the parser's entry (the protocol's data_received or handle_read)"),
    "sigterm": ("SigTerm", "", "the process gets SIGTERM", "the process gets SIGTERM: drain or kill",
                "drain: stop accepting work, finish in-flight work, then exit; kill: stop at any point",
                "the signal handler (signal.signal(SIGTERM, ...)) or the shutdown it calls"),
}
SIGTERM = ("drain", "kill", "no")

_WAITS = re.compile(r"^(a?close|stop|shutdown|join|wait|wait_for\w*|result|get|acquire|drain|flush|terminate|"
                    r"disconnect|wait_closed|serve_forever|run_until_complete)$")
_PRIVATE_PARTS = {"test", "tests", "testing", "example", "examples", "doc", "docs", "demo", "demos", "benchmarks",
                  "benchmark", "conftest", "setup"}

#: node end-something verbs beyond the shared ``_WAITS`` (stream/socket/server shutdown idioms).
_WAITS_NODE = re.compile(r"^(end|destroy|quit|unref|removeAllListeners)$")


def progress_value(v) -> dict | None:
    """An F4 answer in its stored form, ``{"expects_return": bool | "unknown", "within_s": float | None}``, or None
    when ``v`` is not one: yes/no/unknown, or ``{expects_return: yes/no/unknown, within_s: N}`` (N > 0, only with
    yes: a bound with no or unknown is refused)."""
    from .answers import UNKNOWN, yes_no_unknown
    if isinstance(v, dict):
        if set(v) - {"expects_return", "within_s"} or "expects_return" not in v:
            return None
        er = yes_no_unknown(v["expects_return"])
        w = v.get("within_s")
        if er is None:
            return None
        if w is not None:
            if isinstance(w, bool):
                return None
            try:
                w = float(w)
            except (TypeError, ValueError):
                return None
            if not w > 0 or er is not True:
                return None
        return {"expects_return": er, "within_s": w}
    er = yes_no_unknown(v)
    return None if er is None else {"expects_return": er, "within_s": None}


def failure_value(kind: str, v):
    """An F5 answer in its stored form (bool or "unknown"; ``sigterm``: drain | kill | no | unknown), or None when
    ``v`` is not one."""
    from .answers import UNKNOWN, yes_no, yes_no_unknown
    if kind == "sigterm":
        if isinstance(v, bool):
            return None if v else "no"
        s = str(v).strip().lower()
        if s == UNKNOWN:
            return UNKNOWN
        return s if s in SIGTERM else ("no" if yes_no(s) is False else None)
    return yes_no_unknown(v)


def enabled(kind: str, answer) -> bool:
    from .answers import UNKNOWN
    return answer != UNKNOWN and answer not in (None, False, "no")


def matches(op: str, key: str) -> bool:
    """A progress key names this operation: the dotted name itself, or a tail of it (``Pool.close``)."""
    return op == key or op.endswith("." + key)


def progress_for(op: str, answers: dict[str, dict]) -> tuple[str, dict] | None:
    """(subject, record) of the F4 answer for ``op`` (the most specific key), or None."""
    hits = [(k, r) for k, r in answers.items() if k.startswith("progress:") and matches(op, k[len("progress:"):])]
    return max(hits, key=lambda kr: len(kr[0])) if hits else None


# -- questions -------------------------------------------------------------------------------------------------

def _not_test(dotted: str) -> bool:
    return not any(p.lower() in _PRIVATE_PARTS for p in dotted.split("."))


def progress_candidates(index, limit: int = 25) -> list[dict]:
    """The operations F4 asks about: public functions and methods of the project (no test/example part) that wait
    or end something by name (close, stop, shutdown, join, wait, result, get, acquire ...), or take a ``timeout``
    whose default is None (a caller may wait forever). Each with why and the plan's best guess."""
    out = []
    go = getattr(index, "language", "python") == "go"
    is_node = getattr(index, "language", "") == "node"
    exported = {m.name: set(m.exported) for m in index.modules.values()} if is_node else {}
    for q, s in sorted(index.symbols.items()):
        if s.kind not in ("function", "method") or not _not_test(q):
            continue
        short = q.rsplit(".", 1)[-1]
        if go and not short[:1].isupper():
            continue                       # unexported, not an operation callers use
        if is_node:
            # a method of an unexported class, or a module-level function the module does not
            # export, is not an operation callers use.
            parts, home = q.split("."), exported.get(s.module, set())
            if s.kind == "method":
                if len(parts) < 2 or parts[-2] not in home:
                    continue
            elif short not in home:
                continue
        if short.startswith("_") or any(p.startswith("_") and not p.startswith("__") for p in q.split(".")[:-1]):
            continue
        if "$" in q:
            continue                       # a Java lambda or anonymous class's method, not an operation
        why = []
        if _WAITS.match(short) or (is_node and _WAITS_NODE.match(short)):
            why.append(f"{short}: a call that waits for, or ends, work")
        elif go and _WAITS.match(short[:1].lower() + short[1:]):
            why.append(f"{short}: a call that waits for, or ends, work")    # Close, Shutdown, ...
        try:
            tree = index.source_ast(s.file)
        except SyntaxError:
            tree = None                     # Go and node files never parse as Python: no timeout-default
                                            # detection (contexts/durations and AbortSignal/options.timeout are the
                                            # Go and node idioms, unread in v0)
        node = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.lineno == s.start and n.name == short), None) if tree is not None else None
        if node is not None:
            a = node.args
            pos = a.posonlyargs + a.args
            defaults = dict(zip([x.arg for x in pos[len(pos) - len(a.defaults):]], a.defaults))
            defaults.update({x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None})
            t = defaults.get("timeout")
            if isinstance(t, ast.Constant) and t.value is None:
                why.append("timeout=None by default: a caller may wait with no timeout")
        if why:
            guess = ("yes (the library's own goroutines and timers serve it)" if go else
                     "yes (the main thread's event loop and timers serve it)" if is_node else
                     "yes (the library's own threads, loop and timers serve it)")
            out.append({"op": q, "subject": f"progress:{q}", "why": "; ".join(why), "file": f"{s.file}:{s.start}",
                        "best_guess": guess})
    # waits with timeout=None first: the 29 "hangs forever only with timeout=None" claims
    out.sort(key=lambda c: ("timeout=None" not in c["why"], c["op"]))
    return out[:limit]


_GUESS = [
    ("worker_kill", re.compile(r"\b(multiprocessing|ProcessPoolExecutor|os\.fork|subprocess\.Popen)\b"),
     "starts processes"),
    ("hostile_peer", re.compile(r"\.listen\(|start_server\(|serve_forever\(|create_server\("),
     "listens for connections"),
    ("conn_drop", re.compile(r"\bsocket\.socket\(|\.connect\(|open_connection\(|create_connection\("),
     "holds connections"),
    ("partition", re.compile(r"\.recv\(|\.recv_into\(|\.readexactly\(|\.readline\("),
     "blocks on a peer's data"),
    ("sigterm", re.compile(r"\bSIGTERM\b"), "handles SIGTERM"),
    ("process_restart", re.compile(r"\b(sqlite3|shelve|journal|fsync)\b"), "persists state"),
]


#: Go failure signals, same shape as ``_GUESS`` (peer_restart has no signal in either language).
_GUESS_GO = [
    ("worker_kill", re.compile(r"\bos/exec\b|exec\.Command\("), "spawns processes"),
    ("hostile_peer", re.compile(r"net\.Listen\(|ListenAndServe\(|\.Serve\(|Accept\("), "listens for connections"),
    ("conn_drop", re.compile(r"net\.Dial|\.Dial\(|http\.Get\(|http\.Post\(|grpc\.Dial"), "holds connections"),
    ("partition", re.compile(r"\.Read\(|ReadString\(|ReadBytes\(|bufio\.|Scanner\("), "reads a peer's data"),
    ("sigterm", re.compile(r"\bSIGTERM\b|os/signal|signal\.Notify"), "handles signals"),
    ("process_restart", re.compile(r"os\.WriteFile|os\.Create|bolt\.|sqlite|WriteFile\("), "persists state"),
]


#: node failure signals, same shape as ``_GUESS`` (peer_restart has no signal in any language).
_GUESS_NODE = [
    ("worker_kill", re.compile(r"new Worker\(|\.terminate\(|worker_threads"), "runs worker threads"),
    ("hostile_peer", re.compile(r"net\.createServer|createServer\(|\.listen\("), "listens for connections"),
    ("conn_drop", re.compile(r"net\.createConnection|\.connect\(|new Socket\(|createConnection\("),
     "holds connections"),
    ("partition", re.compile(r"\.postMessage\(|parentPort|MessageChannel|BroadcastChannel"),
     "passes messages between threads"),
    ("sigterm", re.compile(r"SIGTERM|process\.on\(['\"]SIG"), "handles signals"),
    ("process_restart", re.compile(r"fs\.writeFile|writeFileSync|appendFile|createWriteStream"), "persists state"),
]


def failure_guesses(index) -> dict[str, dict]:
    """F5's best guess per failure from the code (process pools give crash, listening sockets a hostile
    peer, blocking waits a silent peer), each with the first file:line that suggests it; a failure nothing suggests
    is guessed no."""
    go = getattr(index, "language", "python") == "go"
    is_node = getattr(index, "language", "") == "node"
    guesses = _GUESS_GO if go else _GUESS_NODE if is_node else _GUESS
    found: dict[str, str] = {}
    if go or is_node:   # Go and node files come from the modules (no module symbols exist)
        rels = sorted({f for m in index.modules.values() for f in m.files})
    else:
        rels = sorted({s.file for s in index.symbols.values() if s.kind == "module" and _not_test(s.name)})
    for rel in rels:
        try:
            text = index.source_text(rel)
        except OSError:
            continue
        for kind, rx, _ in guesses:
            if kind in found:
                continue
            m = rx.search(text)
            if m:
                found[kind] = f"{rel}:{text.count(chr(10), 0, m.start()) + 1}"
    out = {}
    for kind in FAILURES:
        why = next((w for k, _, w in guesses if k == kind), "")
        if kind in found:
            out[kind] = {"best_guess": "drain" if kind == "sigterm" else "yes", "because": f"the code {why}",
                         "at": found[kind]}
        else:
            out[kind] = {"best_guess": "no", "because": "nothing in the code suggests it"}
    return out


def _source(by: str) -> str:
    return "elicitation" if "elicitation" in (by or "") else "answers file"


def mark_answered(candidates: list[dict], answered: dict[str, dict] | None) -> tuple[list[dict], list[dict]]:
    """(the candidates, each one an answer names marked ``answered``; the answered operations no candidate is).

    ``answered``: op (a dotted name or its tail, as the subject names it) -> ``{"answer", "by"}``. A candidate takes
    the most specific key naming it (``matches``); the mark holds the subject, the answer, its "answered by" label
    and its source (answers file or elicitation). An answered operation F4 would not ask about (not a wait or an end
    by name, no ``timeout=None`` default, or past the list's limit) is listed second, so the person sees every
    answer the skeleton reads."""
    answered = answered or {}
    if not answered:
        return candidates, []
    used: set[str] = set()
    out = []
    for c in candidates:
        keys = [k for k in answered if matches(c["op"], k)]
        if not keys:
            out.append(c)
            continue
        k = max(keys, key=len)
        used.update(keys)
        r = answered[k] if isinstance(answered[k], dict) else {"answer": answered[k]}
        out.append({**c, "answered": {"subject": f"progress:{k}", "answer": r.get("answer"), "by": r.get("by", ""),
                                      "source": _source(r.get("by", ""))}})
    rest = []
    for k in sorted(set(answered) - used):
        r = answered[k] if isinstance(answered[k], dict) else {"answer": answered[k]}
        rest.append({"op": k, "subject": f"progress:{k}", "answer": r.get("answer"), "by": r.get("by", ""),
                     "source": _source(r.get("by", "")),
                     "why": "answered, though F4 does not list it (not a wait or an end by name, no timeout=None "
                            "default, or past the list's limit); the skeleton reads it for this operation and its "
                            "overrides"})
    return out, rest


def f4_question(candidates: list[dict], answered: dict[str, dict] | None = None) -> dict:
    candidates, not_listed = mark_answered(candidates, answered)
    asked = [c for c in candidates if "answered" not in c]
    ops = ", ".join(f"`{c['op']}`" for c in asked[:12]) or (
        "(every listed operation is answered: name any other)" if candidates else
        "(none detected: name any operation)")
    done = [c["op"] for c in candidates if "answered" in c] + [r["op"] for r in not_listed]
    already = (f" Already answered (not asked again): {', '.join(f'`{o}`' for o in done)}.") if done else ""
    return {"id": "F4", "question": (
        f"Progress and timeouts: do callers wait with no timeout, and must these operations return once called "
        f"(every queued job, waiter and request they serve eventually served): {ops}? Answer per operation: yes, "
        f"yes within N seconds, or no.{already}"),
        "operations": candidates,
        "default": "yes for the library's own threads, loop and timers; no fairness assumed for callers or peers "
                   "(label: WF on library-owned actions (assumed))",
        "effect": "yes: weak fairness on the operation's action and a candidate liveness PROPERTY naming it; within "
                  "N s: a tick-bounded form; no: no fairness for it",
        "answer_with": "answer_question(root, 'progress:<op>') (or 'F4:<op>'), or progress: in "
                       f"{STATE}/answers.yaml",
        **({"answered": answered} if answered else {}),
        **({"answered_not_listed": not_listed} if not_listed else {})}


def f5_question(guesses: dict[str, dict], answered: dict[str, dict] | None = None) -> dict:
    return {"id": "F5", "question": (
        "Failure model: which must the code survive? " + "; ".join(
            f"{k}: {FAILURES[k][3]}" for k in FAILURES) + ". Answer each yes or no (sigterm: drain, kill or no)."),
        "failures": [{"kind": k, "subject": f"failure:{k}", "action": FAILURES[k][0], **guesses.get(k, {})}
                     for k in FAILURES],
        "default": "from the code: process pools give a crash, listening sockets a hostile peer, blocking waits a "
                   "silent peer (best_guess above)",
        "effect": "each failure answered yes gets a placeholder action (WorkerCrash, ConnDrop, PeerSilent, "
                  "PeerRestart, Restart, HostilePeer, SigTerm) for the agent to write",
        "answer_with": "answer_question(root, 'failure:<kind>') (or 'F5:<kind>'), or failure: in "
                       f"{STATE}/answers.yaml",
        **({"answered": answered} if answered else {})}
