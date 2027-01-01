"""The facts a security slice must establish, read off the tree.

These are the profile's obligations answered from the code index and the concurrency facts — never from
the model, never from a claim. Each one is a separate answer with its evidence, so a refusal names the
fact that failed instead of a headline:

- ``peer-origin``: the fault site is reached from the manifest-pinned entry over calls the extractor resolved to code inside the project's own tree;
- ``async-transport``: the field's writer runs on a completion listener the publisher registers, and nothing
  the publisher does once that registration is on record is a call the facts record as a wait, or work on a state
  beside it;
- ``publish-before-assign``: a state the path to the fault site reads before the use is written on a line before
  that registration, by a call the publisher makes before it, and it is not the field the fault line reads:
  the assignment to that field is the window itself;
- ``null-sink``: the use at the fault line is unguarded — no null test of the field between the sink's
  entry and the use, and the answer names that use as ``file:line`` so a reader can go to it.

**A line is compared inside one function, or not at all.** The facts carry a line per access and per call, and a
line means nothing across functions: the function holding a write can be declared above the registration and run
after it. So a write the publisher reaches through a callee is placed at the line of the *publisher's own call*
that reaches it, never at the callee's own line, and a path that runs through the registration — the listener the
registration installs, and everything it calls — is not a path the publisher takes before the registration. A
caller's read of the state is tested against the line of its own call toward the sink, for the same reason.

**What the registration installs is its own call row and the argument it carries, never the function the argument
names.** That is what decides the method-reference case: with ``addListener(this::writer)`` the writer *is* the
registration's target, and a publisher that also calls it on a line of its own before the registration has published
there — no differently from one that registers a lambda. The write happens on the publisher's thread, before the
window opens; which of the two forms installs the listener changes only what runs *after* the registration, never
what the publisher itself did before it. So both forms get one answer, and the refusal sentence "every one of those
writes is after the registration" is built from the writes the registration installs *and* from the calls the
publisher makes on its own lines after the registration — never from a call the publisher made before it.

**A body handed to another call is not counted as a write the publisher makes, and the facts place it only where
they prove it runs.** ``execute(() -> { ... })``, a submission, a callback task, a second listener registered before
the real one, ``opt.ifPresent(x -> ...)``: the argument is a body some other call runs, and counting it as before the
registration passed the executor, which is a fail-open this obligation must not take — the argument body is no more the
publisher's own call than the registration's is. So the publisher's region is its own call rows and the project
functions those calls name, and an argument body is in neither, wherever it is handed over. What the facts say about
such a body is not one thing. ``ConcurrencyFacts.handoffs`` records a body handed to a recognised executor, a thread
or ``runAsync``, with the api and the executor it was handed to, and that body **is** deferred: it runs in another
context, after the call returns. An ``ext`` carrier with an argument row and no hand-off entry (``opt.ifPresent``,
``kexFuture.execute(..)`` on a plain ``Object``) is the class these facts do not place at all. A body handed to a
**project** carrier the INLINE rule proves runs its argument on the spot is the exception it places: the carrier is in
the tree, its own body holds the invocation of the parameter, and the row the argument was passed as is the site's
true binding or nothing — so the body runs at the carrier call's line, and its region enters the publisher's there, at
every depth the walk meets it. The cost is a refusal on a helper that really does run its argument inline before the
registration — ``opt.ifPresent(x -> kexState.compareAndSet(..))`` publishes before the window and is refused with it —
and the way to publish there is a statement in a call the publisher makes, which the facts do see. So the refusal for
such a tree names the body it did not count, and says which of the two it is looking at: one the facts record as a
deferred hand-off, or one they record no hand-off for and so cannot place. It sits beside the "nothing is published"
claim as the write that claim excludes, so a reader of the refusal sees what the check left out, and why. A placed
body is named the other way: the sentence that counts it names the placement — carrier, line and body, one clause per
placed body on the path.

**A write the facts place on the registration's own line is not a publication before it.** The facts carry a line
per access and per call, and no column: a statement written on the registration's line may sit either side of the
registration, and nothing here records which. Reads on that line are counted as after it — the fail-closed side —
and writes are counted the same way. Counting them before would pass a publisher that registers first and publishes
after, on a line whose text the facts cannot order; a write the facts cannot place before the window is not a fact
that places it there, so it refuses and says so.

Two of these can only be answered where the facts can decide the question, and both refuse when they cannot:

* ``async-transport`` reads what the publisher does at or after the registration: its blocking calls, the calls it
  makes into callees the tree records as blocking, its calls, and its state accesses — the registration's own read of
  the receiver aside, since that access *is* the registration. **The Java extractor records no
  blocking fact at all** (``facts/raw``: ``blocking`` and ``blocks_via`` are empty for every Java tree), so an empty
  set there means "nothing was recorded", never "nothing waits". A publisher that calls anything after the
  registration therefore cannot be shown not to wait, and the obligation refuses with that sentence rather than
  passing on the silence; so does a publisher that works on a state at or after the registration, which is what a
  spin wait looks like in the facts, and a read written on the registration's own line counts as after it: the
  registration is one statement among others there, and a spin after it on that line is the same spin as one written
  below it. The pass is returned only for a publisher that does nothing the facts record after
  the registration at all, or on a tree whose extractor does name blocking calls and names none of the publisher's
  own. Teaching the Java extractor to name blocking calls (``await``, ``join``, ``get`` on a future, ``sleep``, a
  latch) is the way to make the wider question decidable; it is a change to the extractor and its jar, and is not
  made here. What the completion branch reads is *when* the listener runs against a completion the publisher
  records: an already-complete future runs the listener inside the registration, so a registration on a carrier
  the publisher completed on an earlier line — or on the registration's own line, where no order is read — is
  refused with that completion named.
  A loop after the registration that neither calls nor touches a state leaves nothing in the facts at all, and is not
  refused: these answers are the facts' own, and a fact nothing records cannot be read either way.
* ``publish-before-assign`` requires a write the publisher makes on a line before the registration, of a state the
  path to the fault site reads before the use, and it excludes the field the fault line reads. Without the
  exclusion a writer method that merely sits above the registration in the file "published" the very field whose
  assignment the window is, so a tree with no state publication passed. A write on the registration's own line is
  not before it: the facts record no order within a line, so it is counted closed and the refusal names it — a
  writer that publishes after the registration on that line is the fail-open the open reading took.

Java is the only language with this reader today: the obligations are about a listener registration and a
field use, and the Java facts are the only ones that model a lambda target as a function. A tree of
another language gets ``missing`` on every obligation rather than a guess.

Nothing here runs the code; the facts are the extractor's.
"""
from __future__ import annotations

import re
from bisect import bisect_left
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


def _region(fn: str, functions: dict, depth: int = 4, *, bound: list) -> set[str]:
    """The function and everything it reaches over resolved project calls (bounded).

    Each function is kept at the shallowest depth any path reaches it, and walked again when a later path reaches
    it shallower (``_region_calls``'s own re-entry rule), so what lies within the bound does not depend on which
    call row the stack pops first: a function first met at the bound by a long path is still walked from the short
    one. Each function is walked at most once per depth, so the walk ends.

    The walk records each function it stops at, where it stops (``stopped``), so its cut is never recomputed by a
    reader. ``bound`` is required, and keyword-only: every caller passes the list it names its cut from, so no
    reader of this set can leave the bound unsaid by leaving the argument out. It receives every call those functions
    make to a function the walk did not reach, as (caller, call line, callee, handed over?, ()): the calls past the
    bound, an argument row marked as handed over by the row itself, since this walk follows argument rows as calls.
    They are read once the walk is done, since a function stopped at the bound by a long path is walked after all when
    a short one reaches it, and then it cuts nothing.
    """
    shallowest: dict[str, int] = {}
    stopped: list[str] = []
    queue = [(fn, 0)]
    while queue:
        name, d = queue.pop()
        if name not in functions:
            continue
        if name in shallowest and shallowest[name] <= d:
            continue
        shallowest[name] = d
        if d >= depth:
            stopped.append(name)        # the cut, recorded where the walk makes it
            continue
        for c in functions[name].get("calls", []):
            for t in c.get("targets") or []:
                queue.append((t, d + 1))
    bound.extend((n, c.get("line"), t, c.get("status") == "arg", ()) for n in stopped
                 for c in functions[n].get("calls", []) if c.get("targets")
                 for t in c["targets"] if t in functions and t not in shallowest)
    return set(shallowest)


def _region_calls(fn: str, functions: dict, depth: int = 2,
                  through_registration: dict | None = None, placed: dict | None = None,
                  registration_bodies: frozenset | set = frozenset(), bound: list | None = None
                  ) -> tuple[dict[str, tuple[int, str]], dict[str, tuple]]:
    """Each function the region reaches: the line of ``fn``'s **own** call that reaches it, and that call's target.

    A write inside a callee happens when the publisher *calls* the callee, not where the callee is declared, so the
    line that decides "before the registration" is the publisher's call line and never the callee's. The target is
    carried beside it so a sentence built from this can say which line it is: the callee itself when the call is
    direct, and the intermediate function when the write is two calls deep — there the line is the publisher's call to
    that intermediate, and naming it as a call to the writer would be false.

    ``through_registration`` names the registration's own call row. Its argument is part of it, and neither is a call
    ``fn`` makes: those bodies run when the future completes, not when the registration returns. Only that row is
    skipped, never the function its argument names — a publisher that calls the writer on a line of its own before
    the registration does publish those writes before the window, whatever form of listener it installs.

    **Every** argument body is skipped, wherever it is handed over, not only the registration's: ``execute(() -> {
    ... })``, a submission, a second listener registered before the real one. A body handed to a call is not counted
    as a call ``fn`` makes, and a publication written only there is refused; counting it is what passed the executor,
    the fail-open. That refuses an inline helper too. The facts place half of these: ``handoffs`` records a body
    handed to a recognised executor, a thread or ``runAsync`` as deferred, and no fact says one runs on the spot, so a
    carrier with no hand-off entry is the class these facts do not place. Nothing is dropped silently either way: a
    skipped body that may write a state is named by ``_handed_bodies``, once per handing, and the refusal says which
    of the two it is.

    A placed body is the exception: ``placed`` maps (function, argument line, body) to the carrier the facts place
    it at, and such a body enters the region at its carrier call's line — through the publisher's own call line when
    the carrier sits in a callee, the ``top`` attribution above. Each placed body contributes its own depth-2 region
    as a unit: the walk into it restarts the budget rather than spending this walk's remainder, so a body placed
    inside a placed body is reached whatever depth the outer one was met at. The walk returns the placement path
    beside the lines, one (body, carrier, line) entry per placed body on it, so a sentence built from it can name
    every placement it counted. A body the registration installs stays excluded first, placed or not.

    The registration row is skipped even where the registration is a project function of the tree: its body is the
    installation, and what that body writes happens *at* the registration, not before it. So the body is out of
    ``fn``'s region and a publisher whose own registrar writes the state before installing the listener is refused
    — fail-closed, and the price of not reading the registration's own row as work done before it. That row's
    writes land on the registration's own line, which is not counted as before the registration either, so
    skipping it changes which refusal is printed and never the verdict; the fixture ``PROJECT_REGISTRAR`` pins the
    sentence, since no verdict can distinguish it.

    The walk records each entry it stops at, where it stops (``stopped``: the function, the line it was reached at,
    its placement path), so the calls past the bound are the walk's own record and not a second reading of its
    result. ``bound``, when given, receives them as (caller, call line, callee, handed over?, placement path): each
    call a stopped function makes that the walk's own rule would have followed — its callee new, or reached only at a
    later publisher line than the earliest line in ``at`` (the ``reached < at[t][0]`` dating rule above) — and that
    the bound alone stopped. They are read once the walk is done, from the entries that are still each function's
    own: an entry the walk later re-entered at an earlier line was walked again from there. That filter is
    load-bearing: without it the cut changes on about 2% of random table-orders, and it keeps a stale entry's
    placement path from standing in for the fresh one's. Whether a reach is *walked* is decided apart from ``at``, by
    ``fresh``: a reach is walked when no reach on record is at an earlier or equal line **and** a shallower or equal
    depth, so a later, shallower reach (a placed restart) is walked where a later, deeper one is not, and the earliest
    line that dates a write is never moved later. The publisher's own rows are read at depth 0, so a publisher a cycle
    brings back to the bound adds none. An argument body is a call the walk follows only as the walk does —
    placed, and not the registration's own — and it is marked as handed over, by its row, not by its callee: a plain
    call to a function some other row hands over is a plain call.
    """
    at: dict[str, tuple[int, str]] = {}
    paths: dict[str, tuple] = {}
    stopped: list[tuple] = []
    if fn not in functions:
        return at, paths
    start = functions[fn].get("line") or 0
    at[fn] = (start, fn)
    paths[fn] = ()
    queue = [(fn, start, fn, 0, ())]
    walked: dict[str, list[tuple[int, int]]] = {fn: [(start, 0)]}

    def fresh(t: str, line: int, d: int) -> bool:
        if any(seen_line <= line and seen_d <= d for seen_line, seen_d in walked.get(t, ())):
            return False
        walked.setdefault(t, []).append((line, d))
        return True

    while queue:
        name, top, hop, d, path = queue.pop()
        if d >= depth:
            stopped.append((name, top, path))       # the cut, recorded where the walk makes it
            continue
        for c in functions[name].get("calls", []):
            # the registration row itself: not a call the publisher makes
            if c is through_registration:
                continue
            if c.get("status") == "arg":
                # a body handed over: followed only when the facts place it at its own carrier — as its own
                # depth-2 unit, never on this walk's remaining budget — and never the registration's own body
                for t in c.get("targets") or []:
                    if t in registration_bodies or t not in functions:
                        continue
                    hit = (placed or {}).get((name, c.get("line"), t))
                    if hit is None:
                        continue
                    reached = (hit["carrier_line"] or 0) if name == fn else top
                    hop2, path2 = hit["carrier"], path + ((t, hit["carrier"], hit["carrier_line"]),)
                    if t not in at or reached < at[t][0]:
                        at[t] = (reached, hop2)
                        paths[t] = path2
                    if fresh(t, reached, 0):
                        queue.append((t, reached, hop2, 0, path2))
                continue
            reached = (c.get("line") or 0) if name == fn else top
            for t in c.get("targets") or []:
                if t not in functions:
                    continue
                if t not in at or reached < at[t][0]:
                    at[t] = (reached, t if name == fn else hop)
                    paths[t] = path
                if fresh(t, reached, d + 1):
                    queue.append((t, reached, t if name == fn else hop, d + 1, path))
    if bound is not None:
        bound.extend((name, c.get("line"), t, c.get("status") == "arg", path)
                     for name, top, path in stopped if name != fn and at[name][0] == top
                     for c in functions[name].get("calls", []) if c is not through_registration and c.get("targets")
                     for t in c["targets"]
                     if t in functions
                     and (c.get("status") != "arg" or (t not in registration_bodies and placed is not None
                                                       and (name, c.get("line"), t) in placed))
                     and (t not in at or at[name][0] < at[t][0]))
    return at, paths


def _past_the_bound(cut: list, read: frozenset | set = frozenset()) -> list[tuple]:
    """A walk's recorded cut, as the sentence lists it: once per call, line ``None`` read at 0, sorted.

    Each row is (caller, call line, callee, handed over?, placement path), as the walk recorded it where it stopped.
    One call is listed once, however many rows record it, and what it says does not depend on their order: it is
    marked as handed over when any of its rows hands the callee over (a plain call and a handing of one callee on one
    line), and where two stopped entries record it with different placement paths the least is kept.
    ``read`` names functions another walk of the same reading did read: a call into one of them leaves out nothing
    that reading counts, so it is not listed. The reader side passes the functions its walks reached; the verdict
    walk passes nothing, since its own record already holds only calls its rule would have followed.
    """
    def line(n: int | None) -> int:
        return n if n is not None else 0          # the walk's own default for a row with no line

    def place(path: tuple) -> tuple:
        return tuple((b, c, line(cl)) for b, c, cl in path)

    rows: dict[tuple, tuple] = {}
    for f, ln, t, arg, path in cut:
        if t in read:
            continue
        k = (f, line(ln), t)
        was = rows.get(k)
        if was is None:
            rows[k] = (arg, path)
        else:                           # one call, however many rows: handed over if any row hands it over, and
            rows[k] = (was[0] or arg, min(was[1], path, key=place))     # the least path, in any row order
    return sorted((f, ln, t, arg, path) for (f, ln, t), (arg, path) in rows.items())


def _cut_list(cut: list[tuple]) -> str:
    """Each call past a bound, named: a body handed over by its argument row, any other call as the call it is."""
    shown = "; ".join((f"{_placed_body_name(t)}, handed over by {_short(f)} at line {ln}" if arg else
                       f"{_short(f)}'s call to {_short(t)} at line {ln}")
                      + "".join(f", inside {_placed_body_name(b)} placed at {_two(c)} line {cl}"
                                for b, c, cl in path)
                      for f, ln, t, arg, path in cut[:6])
    more = f" and {len(cut) - 6} more" if len(cut) > 6 else ""
    return f"{shown}{more}"


def _bound_clause(publisher: str | None, cut: list[tuple]) -> str:
    """The region's depth bound, and each call past it, named: a write there is neither counted nor ruled out."""
    return (f"these facts are read only two calls below {_short(publisher)}, and two below each body they place, so a "
            f"write past that bound is neither counted nor ruled out; the calls past it are {_cut_list(cut)}")


def _undecided_clause(writer: str | None, undecided: list[tuple[int, dict, list]]) -> str:
    """The registrations whose body the listener walk read to its bound without reaching the writer, named with the
    calls past that bound: whether one of them installs the writer is neither counted nor ruled out."""
    regs = " and ".join(f"line {ln} ({(c.get('text') or '')[:70]!r})" for ln, c, _cut in undecided)
    which = "the registration at" if len(undecided) == 1 else "the registrations at"
    cut = _past_the_bound([row for _ln, _c, rows in undecided for row in rows])
    return (f"{which} {regs} {'installs a body' if len(undecided) == 1 else 'install bodies'} these facts read only "
            f"four calls deep, without reaching {_short(writer or '?')} there, so whether "
            f"{'it installs' if len(undecided) == 1 else 'one of them installs'} {_short(writer or '?')} is neither "
            f"counted nor ruled out; the calls past that bound are {_cut_list(cut)}")


def _writes_inside(bodies: list[str], functions: dict, depth: int = 2, *, bound: list) -> set[str]:
    """The states written inside these bodies, read at the bound the registration's own callback is read with.

    A field's construction is not one of them: an initialiser or a constructor's assignment is the field's starting
    value, and it publishes nothing, which is the same filter the publisher's own region gets. ``bound`` is
    required, and receives each body region's own cut (``_region``'s record), so a body read to its bound and found
    to write nothing is told apart from one whose whole region was read.
    """
    return {a.get("state") for body in bodies if body in functions
            for f in _region(body, functions, depth=depth, bound=bound)
            for a in (functions.get(f) or {}).get("accesses", [])
            if a.get("rw") == "write" and a.get("state") and a.get("via") != "construction"}


def _handed_bodies(fn: str, functions: dict, through_registration: dict | None = None,
                   depth: int = 2, root: str | Path | None = None, handoffs=None,
                   registration_bodies: frozenset | set = frozenset(), placed: dict | None = None,
                   region=None, registration_args: tuple = ()) -> list[dict]:
    """Each handing of a body ``_region_calls`` skipped: the call that was handed it, its line, the function it is
    made in, the states the body writes, and its placing.

    ``_region_calls`` drops every argument row, because a body handed to a call is not a call the publisher makes;
    the drop is not silent in the refusal, which is what this is for. One entry per **handing**, not per body: a body
    handed to two calls is two entries, since either call may be the one that runs it before the registration. Each
    is read with ``_writes_inside``: the states inside it, and the call it was handed to — the call's own text and
    line, or, for a body ``handoffs`` records, the api and the executor it was handed to. A body the verdict walk
    counts — placed at its own carrier, and not the registration's own — is not dropped and is not named here.

    Two sources, and the difference between them is the whole of ``deferred``:

    * ``handoffs(name)`` names a body handed to a recognised executor, a thread or ``runAsync``, with its api, kind
      and executor. Those bodies are **deferred**: the fact says they run in another context after the call returns.
      The extractor puts no call row in the publisher's table for them, so this is the only place they are recorded.
    * an argument row of the call table with no hand-off entry is a body nothing here places: it may run on the spot
      (``opt.ifPresent``) or later. ``deferred`` is False for it, and the refusal says so in those words rather than
      claiming a distinction the facts do not make.

    The functions read are the verdict walk's own region (``region``, its ``at``; walked here only where no caller
    passes it), every one of them, so which handings are named does not depend on which call row a walk pops first.
    A body's own place is the call's, and the call is paired with its own argument row by source span
    (``_pairs_with_their_call``), never by line number alone. The registration's own argument rows (``registration_args``, the rows
    the registration scan pairs with it, and the row whose innermost call is the registration) are the callback that
    registration installs, whatever carrier they were passed through, and they are not here: the refusal names that
    callback as what it installs. That is a row, not a body: the same body handed to another call is that call's.
    The identity half of that check fires before the pairing is consulted, so the listener's own row skips as the
    callback it installs even where the pairing finds it no call.

    An argument row the pairing finds no call for is named, not dropped: its line is the row's own, and ``took``
    says no call these facts pair with it. A handing is left out only where the facts say it holds no write: its
    body is no function of this tree, or the body's whole region was read (``_writes_inside`` cut nothing) and
    writes no state. A body read to its bound and found to write nothing there is named, with the calls past that
    bound (``deep``). Nothing collected here changes
    a verdict — it is read only to write the sentence. The entries are returned sorted — the publisher's own first, then each function's,
    and in each the hand-offs before the argument rows, as the old walk gave them — so no row order moves them.
    """
    out: list[dict] = []
    if fn not in functions:
        return out
    if region is None:
        region, _ = _region_calls(fn, functions, depth=depth, through_registration=through_registration,
                                  placed=placed, registration_bodies=registration_bodies)
    for name in region:
        entry = functions.get(name) or {}
        calls = list(entry.get("calls", []))
        callee = "" if name == fn else name
        recorded: set[tuple] = set()
        for h in (handoffs(name) if handoffs else []):
            bodies = [t for t in h.get("targets") or [] if t in functions]
            deep: list = []
            states = _writes_inside(bodies, functions, bound=deep)
            if not states and not deep:
                continue        # no body of this tree, or each body's whole region read and no write in it
            recorded.update((h.get("line") or 0, t) for t in bodies)
            api = h.get("api") or ""
            executor = _short(h.get("executor") or "")
            took = f"{api or 'an api these facts name'}" + (f" on {executor}" if executor else "") + \
                   f" at line {h.get('line') or 0}" + (f" in {_short(callee)}" if callee else "")
            out.append({"deferred": True, "line": h.get("line") or 0, "callee": callee, "took": took,
                        "states": states, "deep": _past_the_bound(deep), "unpaired": False})
        owners = {id(arg): owner for arg, owner in _pairs_with_their_call(root, entry.get("file") or "", calls)}
        for arg in calls:
            if arg.get("status") != "arg":
                continue
            if name == fn and any(arg is r for r in registration_args):
                continue        # the registration's own row: the callback it installs, named as that
            owner = owners.get(id(arg))
            if owner is None:
                line = arg.get("line") or 0
            else:
                if name == fn and owner is through_registration:
                    continue        # the registration's own row: the callback it installs, named as that
                line = owner.get("line") or 0
            bodies = [t for t in arg.get("targets") or [] if t in functions
                      and not ((name, arg.get("line"), t) in (placed or {}) and t not in registration_bodies)
                      and (arg.get("line") or 0, t) not in recorded]
            deep = []
            states = _writes_inside(bodies, functions, bound=deep)
            if not states and not deep:
                continue        # counted by the verdict walk, recorded above, or holding no write the facts can see
            if owner is None:
                # no call the pairing finds for it: named with the no-pair placing, not dropped
                if line:
                    took = f"no call these facts pair with its argument row at line {line}"
                else:
                    took = "no call these facts pair with its argument row at no line these facts record"
                out.append({"deferred": False, "line": line, "callee": callee, "states": states,
                            "deep": _past_the_bound(deep),
                            "took": took + (f" in {_short(callee)}" if callee else ""), "unpaired": True})
                continue
            took = f"{_call_text(owner.get('text') or '')} at line {line}"
            out.append({"deferred": False, "line": line, "callee": callee, "states": states,
                        "deep": _past_the_bound(deep), "took": took + (f" in {_short(callee)}" if callee else ""),
                        "unpaired": False})
    return sorted(out, key=lambda h: (h["callee"] != "", h["callee"], not h["deferred"], h["line"], h["took"],
                                      sorted(h["states"]), h["deep"]))


def _handed_clause(handed: list[dict], listener_line: int | None = None) -> str:
    """What a refusal adds about the bodies it did not count: each named, and placed as far as these facts go.

    The clause is appended to a sentence whose subject is that nothing is published before the registration, and that
    holds only of the writes the facts place. A body handed to another call is one of those they left out, so it is
    named rather than left out of a "nothing" the facts did not decide — and named with the placing that applies:
    one ``handoffs`` records as a hand-off is deferred by that fact, one with no hand-off entry is placed by nothing
    here. A carrier the publisher calls after the registration is not told it may run before the registration: the
    call is at a line after it, so nothing the body writes is a write before the window. A body read to its bound
    with no write found there is named too, with the calls past the bound: a write there is not ruled out. A publisher
    row past the listener's line that the pairing finds no call for keeps the after leg with the no-pair placing: the
    row's own line places it after the window opens, and for any other unpaired row which call took it is not said here.
    """
    out = []
    for h in handed:
        states = ", ".join(_short(s) for s in sorted(h["states"]))
        after = (listener_line is not None and not h.get("callee")
                 and (h.get("line") or 0) > listener_line)
        if h.get("deferred"):
            placed = ("these facts record the hand-off, so the body is deferred — it runs in another context after "
                      "the call returns, not on the spot in the publisher's own body")
        elif h.get("unpaired"):
            if after:
                placed = (f"these facts pair that argument row with no call, and the row is at line {h.get('line')}, "
                          f"after the registration at line {listener_line}, so nothing the body writes is a write "
                          f"before the window")
            else:
                placed = ("these facts pair that argument row with no call, so nothing here says which call it was "
                          "handed to, or whether that body runs on the spot, before the registration, or in whatever "
                          "runs it later")
        elif after:
            placed = (f"these facts record no hand-off for that call, and the call is at line {h.get('line')}, after "
                      f"the registration at line {listener_line}, so nothing the body writes is a write before the "
                      f"window")
        else:
            placed = ("these facts record no hand-off for that call, so nothing here says whether that body runs on "
                      "the spot, before the registration, or in whatever runs it later")
        if h["states"]:
            out.append(f"the write of a body handed to {h['took']}: it writes {states}, and {placed}")
        else:               # read to its bound and no write found there: named, with what lies past the bound
            out.append(f"any write of a body handed to {h['took']}: it writes no state within two calls of it, and "
                       f"these facts read it no further (past that bound: {_cut_list(h['deep'])}), and {placed}")
    return "nothing here places " + "; ".join(out)


#: The place the extractor stamps into a body's own name: ``...$lambda@12:31``, line and column in the source.
_AT = re.compile(r"@(\d+):(\d+)$")

#: The call text a refusal quotes is cut here, so a sentence stays a sentence.
_CALL_TEXT = 50


def _call_text(text: str, limit: int = _CALL_TEXT) -> str:
    """A call's text as the refusal quotes it: cut at a token boundary, and marked when it is cut.

    A reader cannot tell a 50-character truncation from a call that ends there, and a cut mid-expression reads as one
    (``'opt.ifPresent(x -> kexState.compareAndSet(\"DONE\", '``). Stopping at a token says the same thing in fewer
    characters, and the sentence says the text was cut so nobody takes the quote for the call's whole text.
    """
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return repr(text)
    for i in range(limit, 0, -1):
        if text[i - 1] in " ,()=>.":
            return f"{text[:i].rstrip()!r} (the call's text cut at {limit} characters)"
    return f"{text[:limit]!r} (the call's text cut at {limit} characters)"


def _collapsed(lines: list[str]) -> tuple[str, list[tuple[int, int]]]:
    """A file's text with its whitespace dropped, and where each character that is left sits.

    The extractor's call text is the call as the parser prints it — the same tokens, whitespace normalised — so it is
    the file's own text of that call with the whitespace taken out. That is what lets a call row be found in the source
    it came from, and so lets an argument row be tied to the call that took it rather than to a line number.
    """
    chars: list[str] = []
    places: list[tuple[int, int]] = []
    for ln, text in enumerate(lines, 1):
        for col, ch in enumerate(text, 1):
            if not ch.isspace():
                chars.append(ch)
                places.append((ln, col))
    return "".join(chars), places


def _arg_place(arg: dict) -> tuple[int, int] | None:
    """Where a body passed as an argument sits in the source, from the extractor's own name for it."""
    for t in arg.get("targets") or []:
        m = _AT.search(t or "")
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def _call_spans(root: str | Path | None, file: str,
                calls: list[dict]) -> tuple[dict[int, tuple[int, int] | None], str, list[tuple[int, int]]]:
    """The source span of each non-argument call row of one function's table, and the file it was found in.

    A call row's ``text`` is that call as the parser prints it — the same tokens, whitespace normalised — so it is
    the file's own text of that call with the whitespace taken out (``_collapsed``). Each non-argument row's span is
    the run of that normalised text in the collapsed file, searched from the row's own line; an argument row carries
    no span, because an argument is not a call the publisher makes. The returned ``places`` list is how an argument's
    own place (``_arg_place``) is turned into a position inside one of these spans.

    Two byte-identical carriers on one line share a span: the search takes the first occurrence at or after each
    call's line, so the later one reuses the earlier one's. That is a pre-existing ``_pairs_with_their_call`` limit,
    inherited here and accepted rather than pinned — today's same-line rule is strictly wider.
    """
    lines = _lines(Path(root) if root else Path("."), file) if file else []
    blob, places = _collapsed(lines) if lines else ("", [])
    spans: dict[int, tuple[int, int] | None] = {}
    for i, c in enumerate(calls):
        if c.get("status") == "arg":
            continue
        norm = "".join((c.get("text") or "").split())
        span = None
        if norm and blob:
            found = blob.find(norm, bisect_left(places, (c.get("line") or 0, 0)))
            if found >= 0:
                span = (found, found + len(norm))
        spans[i] = span
    return spans, blob, places


def _pairs_with_their_call(root: str | Path | None, file: str,
                           calls: list[dict]) -> list[tuple[dict, dict]]:
    """Each argument row of one function's table with the call row it was handed to.

    A line number is not the pairing: two calls share a line (``noop(); future.addListener(..)``) and a call and its
    argument often do not (``opt.ifPresent(\\n x -> ...)``, a chained ``.ifPresent``). What pairs them is the source:
    the extractor stamps an argument's own place into the name it gives the body (``$lambda@12:31``), and a call row's
    ``text`` is that call as the parser prints it, so the call a body was handed to is the call whose span of source
    holds the body's place — the innermost one where calls nest, since ``addListener(wrap(f -> ...))`` hands the body
    to ``wrap`` and not to the registration.

    Two rows carry no place in their name — a method reference (``this::writer``), an anonymous class — and for those,
    and for a call whose printed text cannot be found in the file (a comment inside it is not in the printed form),
    the table's own order decides: the extractor writes an argument's rows before the call that took it, so the next
    call row after it is its own. This pairing names the call a handed body was given to — it never decides a verdict.
    The registration scan decides ``listener`` with its own reader, ``_registration_pairs``, which reuses the same
    spans but pairs by containment (any nesting depth), so a callback passed through ``wrap`` is still the
    registration's own.
    """
    spans, blob, places = _call_spans(root, file, calls)
    out: list[tuple[dict, dict]] = []
    for i, arg in enumerate(calls):
        if arg.get("status") != "arg":
            continue
        owner: dict | None = None
        place = _arg_place(arg)
        if place is not None and blob:
            at = bisect_left(places, place)
            best = None
            for j, span in spans.items():
                if span and span[0] <= at < span[1] and (best is None or span[0] > spans[best][0]):
                    best = j
            owner = calls[best] if best is not None else None
        if owner is None:
            owner = next((c for c in calls[i + 1:] if c.get("status") != "arg"), None)
        if owner is not None:
            out.append((arg, owner))
    return out


def _registration_pairs(root: str | Path | None, file: str, calls: list[dict]) -> set[tuple[int, int]]:
    """The ``(carrier index, argument index)`` pairs a registration scan counts as one registration.

    A carrier registers an argument when the argument's place lies inside the carrier's span — **containment at any
    nesting depth**, unlike ``_pairs_with_their_call``'s innermost pairing. That is what keeps
    ``addListener(wrap(f -> ...))`` registering: the lambda's place is inside ``wrap``'s span and inside
    ``addListener``'s, and the registration is the verb carrier that holds it, whatever inner carrier it was handed
    through.

    Where no place or no usable span is available — a method reference, an anonymous class, a comment inside the call
    text, a span cut short by the 120-character text cap, or unreadable source — the table's own order decides, as it
    already does for ``_pairs_with_their_call``: an argument's next non-argument row is its owner. A hand-written
    table that reverses the extractor's order (carrier before its argument, both on one line, as the synthetic
    ``from_inputs`` fixtures do) is read by the same-line leg instead: a preceding non-argument row on the argument's
    own line is its owner there. That owner pairs the argument with a carrier either directly (it *is* the carrier)
    or, where the owner is itself an inner carrier, when the owner's span is contained in the carrier's
    (``addListener(wrap(this::writer))``). The residual this fallback still cannot place is a place-less argument
    whose true carrier is emitted as a non-call row: table order can then fall through to a later unrelated call. No
    reachable case of that is known at HEAD.
    """
    spans, blob, places = _call_spans(root, file, calls)
    # The emission-order fallback: an argument's next non-argument row is its owner. A hand-written table that
    # reverses that order (carrier before its argument, both on one line — the synthetic ``from_inputs`` fixtures)
    # is read by the same-line leg: a preceding non-argument row on the argument's own line is its owner there.
    after: dict[int, int | None] = {}
    before: dict[int, int | None] = {}
    nxt: int | None = None
    for i in range(len(calls) - 1, -1, -1):
        if calls[i].get("status") != "arg":
            nxt = i
        after[i] = nxt
    prev: int | None = None
    for i in range(len(calls)):
        if calls[i].get("status") != "arg":
            prev = i
        before[i] = prev
    pairs: set[tuple[int, int]] = set()
    for ci, c in enumerate(calls):
        if c.get("status") == "arg":
            continue
        c_span = spans.get(ci)
        for ai, arg in enumerate(calls):
            if arg.get("status") != "arg":
                continue
            place = _arg_place(arg)
            if place is not None and blob and c_span is not None:
                at = bisect_left(places, place)
                if c_span[0] <= at < c_span[1]:
                    pairs.add((ci, ai))
                    continue
            oi = after[ai]
            if (oi is None or calls[oi].get("line") != arg.get("line")) and before[ai] is not None \
                    and calls[before[ai]].get("line") == arg.get("line"):
                oi = before[ai]
            if oi is None:
                continue
            if oi == ci:
                pairs.add((ci, ai))
                continue
            o_span = spans.get(oi)
            if o_span is not None and c_span is not None and c_span[0] <= o_span[0] and o_span[1] <= c_span[1]:
                pairs.add((ci, ai))
    return pairs


def _a_project_handle(functions: dict, c: dict) -> bool:
    """Is this call the project's own method named ``handle``, rather than a completion registration?"""
    return c.get("status") == "proj" and any(t in functions and _short(t) == "handle"
                                             for t in c.get("targets") or [])


def _shares_its_line(c: dict, calls: list[dict]) -> bool:
    """Does another call row share this registration's own line?"""
    line = c.get("line")
    return any(o is not c and o.get("status") != "arg" and o.get("line") == line for o in calls)


def _name_char(ch: str) -> bool:
    """Is this one character of a Java name — a letter, a digit, ``_`` or ``$``?"""
    return bool(ch) and (ch.isalnum() or ch in "_$")


def _registration_arg_key(arg: dict) -> str:
    """The text that places a place-less argument: a method reference as written, or the ``new T(`` of a class."""
    text = "".join((arg.get("text") or "").split())
    if "::" in text:
        return text
    if text.startswith("new") and "(" in text:
        return text[:text.find("(") + 1]
    return ""


def _the_one_place(key: str, blob: str, at: int) -> tuple[bool, int]:
    """Whether ``key`` names exactly one whole name in ``blob`` from ``at`` on, and where that one is.

    A run of the key that continues into a longer name on either side — ``this::log`` inside ``this::logAll``, or
    ``Foo::bar`` as the end of ``XFoo::bar`` — is not a place of its own, so a key that runs into a longer name is
    not held where it does.
    """
    found = -1
    count = 0
    pos = blob.find(key, at)
    while pos >= 0:
        before = blob[pos - 1] if pos > 0 else ""
        after = blob[pos + len(key):pos + len(key) + 1]
        if not _name_char(before) and not _name_char(after):
            count += 1
            found = pos
        pos = blob.find(key, pos + len(key))
    return count == 1, found


def _held_by_span(root: str | Path | None, file: str, calls: list[dict], c: dict, arg: dict) -> bool:
    """Is ``arg`` the registration ``c``'s own argument, by the source?

    A lambda is held by the place the extractor stamped into its name; a method reference by its own text, and an
    anonymous class by the ``new T(`` that opens it, each as one whole name on the whole lines from the
    registration's first to the last of its span together with the argument's own line, and never inside another
    call row's span that the registration's span holds.
    """
    spans, blob, places = _call_spans(root, file, calls)
    ci = calls.index(c)
    c_span = spans.get(ci)
    if c_span is None:
        return False
    inner = [s for j, s in spans.items() if j != ci and s is not None
             and c_span[0] <= s[0] and s[1] <= c_span[1]]
    place = _arg_place(arg)
    if place is not None and blob:
        at = bisect_left(places, place)
        return c_span[0] <= at < c_span[1] and not any(s[0] <= at < s[1] for s in inner)
    key = _registration_arg_key(arg)
    if not key or not blob or not places:
        return False
    if not arg.get("line"):
        return False
    reg_line = c.get("line") or arg.get("line") or 0
    arg_line = arg.get("line") or 0
    lo_line = min(reg_line, places[c_span[0]][0], arg_line)
    hi_line = max(places[c_span[1] - 1][0], arg_line)
    start = bisect_left(places, (lo_line, 0))
    end = bisect_left(places, (hi_line + 1, 0))
    one, at = _the_one_place(key, blob, start)
    if not one or at >= end:
        return False
    return c_span[0] <= at < c_span[1] and not any(s[0] <= at < s[1] for s in inner)


def _unpaired_clause(writer: str | None, not_known: list[tuple[int, dict, str]]) -> str:
    """The registrations whose callback these facts cannot name, each with why: whether one of them installs the
    writer is neither counted nor ruled out."""
    parts = []
    for ln, c, kind in not_known:
        text = (c.get("text") or "")[:70]
        if kind == "row order":
            parts.append(f"the registration at line {ln} ({text!r}) shares its line with another call, and these "
                         f"facts pair its argument by row order alone, so its callback is not known")
        else:
            parts.append(f"the registration at line {ln} ({text!r}) is paired with no argument these facts record, "
                         f"so its callback is not read")
    regs = " and ".join(parts)
    return (f"{regs}, and whether {'it installs' if len(not_known) == 1 else 'one of them installs'} "
            f"{_short(writer or '?')} is neither counted nor ruled out")


def _call_targets(functions: dict, fn: str) -> list[dict]:
    return list((functions.get(fn) or {}).get("calls", []))


def _lines(root: Path, rel: str) -> list[str]:
    try:
        return (Path(root) / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _placed_body_name(body: str) -> str:
    """A placed body as the sentence names it: a lambda by its line, a named body by its name."""
    m = _AT.search(body or "")
    if m:
        return f"the body at line {m.group(1)}"
    return f"the body {_short(body)}"


def _write_place(publisher: str, f: str, line: int, hop: str, subject: str, path: tuple = ()) -> str:
    """Where a write's line sits in the publisher, as a clause: its own line, or the call that reaches it.

    ``hop`` is the function the publisher's call at ``line`` names: the write's own function when the call is direct,
    and one step short of it when the write is two calls deep. Naming that line as a call to the writer would be false
    there, so the sentence names the call the line belongs to. ``subject`` is what the clause reads as the caller: the
    publisher's name in a pass sentence, and "it" where the sentence already names the publisher.

    ``path`` is the placement path the walk reached the write by — one (body, carrier, line) entry per placed body
    on it — and each entry is named as its own clause, the third placing word beside deferred and unplaced: carrier,
    line and body, so every placement a sentence counts stays attributable.
    """
    if f == publisher:
        base = f" at line {line}"
    elif hop in ("", f):
        base = f", which {subject} calls at line {line}"
    else:
        base = f", which {subject} reaches through {_short(hop)} at line {line}"
    return base + "".join(f", with {_placed_body_name(b)} placed at {_two(c)} line {ln}"
                          for b, c, ln in path)


def _registration_receiver(text: str) -> str:
    """The state the registration reads as its own receiver, from the call's text: ``kexFuture`` in the fixtures.

    The registration's access to its receiver is the registration itself, so it is not work the publisher does beside
    it. A static registration has no receiver, and this names one no access carries.
    """
    callee = (text or "").split("(", 1)[0].strip()
    return callee.rsplit(".", 1)[0].rsplit(".", 1)[-1] if "." in callee else ""


def _registration_read(accesses: list[dict], registration: int, receiver: str, shadowed: bool = False) -> int:
    """The index of the registration's own read of its receiver among ``accesses``, or -1 for none.

    One row, and only one: the registration reads its receiver once, and any other access to that receiver on the
    same line is work beside it — ``addListener(..); while (receiver == null) {}`` is one line of Java, two read rows
    of the receiver, and only the first is the registration. A static registration has no receiver, and then no row
    is the registration's.

    The row is there because the receiver is a field: the extractor emits an access row for a field and for nothing
    else, so a registration called on a local that shares the field's short name leaves **no** row of the field on
    that line. ``shadowed`` says the publisher declares such a local at or before the registration
    (``_shadowed_receiver``), and then the first read of that name on the line is the spin beside the registration
    rather than the registration, and no row is its own.
    """
    if not receiver or shadowed:
        return -1
    for i, a in enumerate(accesses):
        if (a.get("line") == registration and a.get("rw") == "read"
                and _short(a.get("state") or "") == receiver):
            return i
    return -1


#: R-02 subscribe: ``subscribe(`` boundary-matched — ``unsubscribe(`` has no boundary before ``subscribe``,
#: and ``subscribeOn(`` fails the paren — beside the scheduler twin that must stand before it in the same text.
_SUBSCRIBE_CALL = re.compile(r"\bsubscribe\s*\(")
_SCHEDULER_TWIN = re.compile(r"\b(subscribeOn|publishOn|observeOn)\s*\(")

#: R-02 Guava: the five statics, each boundary-matched with its ``Futures.`` receiver — the Async twins listed
#: outright, since the boundary on the base verb cannot catch them (the ``handle``/``handleAsync`` precedent).
_FUTURES_STATIC = re.compile(r"\bFutures\.(transformAsync|transform|catchingAsync|catching|addCallback)\s*\(")

#: R-02 complete-before: the completion family, which shares one inline mechanism.
_COMPLETION_CALL = re.compile(
    r"\b(complete|completeExceptionally|completeAsync|obtrudeValue|obtrudeException|cancel)\s*\(")

#: R-02 Guava: where each verb's signature puts the callback (0-based), and the arities it takes — the transform
#: group takes the future, the callback and an optional executor, the catching group the future, the exception
#: class, the callback and an optional executor.
_GUAVA_CALLBACK_AT = {"transform": 1, "transformAsync": 1, "addCallback": 1, "catching": 2, "catchingAsync": 2}
_GUAVA_ARITY = {"transform": (2, 3), "transformAsync": (2, 3), "addCallback": (2, 3),
                "catching": (3, 4), "catchingAsync": (3, 4)}


def _subscribe_match(text: str) -> bool:
    """Does this carrier read as a scheduler-chained ``subscribe`` (R-02)?

    The verb boundary-matched, with a scheduler twin standing strictly before it in the same text — the chain
    twin, which is what makes the shape deferral evidence. A bare ``subscribe`` has no twin, ``unsubscribe(``
    has no boundary, and a twin in a separate statement is not in this text at all.
    """
    verb = _SUBSCRIBE_CALL.search(text or "")
    if verb is None:
        return False
    twin = _SCHEDULER_TWIN.search(text or "")
    return twin is not None and twin.start() < verb.start()


def _split_top_level(text: str, open_paren: int) -> list[str] | None:
    """The top-level argument segments of the call whose parens open at ``open_paren`` — or None, failing closed.

    A comma nested in parens, brackets or braces does not split, and neither does one in a string or char
    literal; a text that will not parse — an unbalanced closer, or the end of the text before the call closes
    (a 120-cap cut mid-call) — is not a shape this reader registers. What follows the closing paren is not read.
    """
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote = ""
    i = open_paren
    n = len(text or "")
    while i < n:
        ch = text[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(text[i + 1])
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in "([{":
            depth += 1
            if depth > 1:
                buf.append(ch)
        elif ch in ")]}":
            if depth == 0:
                return None
            if depth == 1 and ch == ")":
                parts.append("".join(buf))
                return [p.strip() for p in parts]
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 1:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    return None


def _segment_root(segment: str) -> str | None:
    """The state a subject segment reads — or None when it names none.

    A lambda or a method reference is skipped: it names a body, not a state. Otherwise the root is the base of
    the segment's leading access path — ``f`` in ``f`` and in ``this.f``, ``factory`` in ``factory.pool`` — the
    name whose read row the registration owns. A segment that opens with no name reads nothing here.
    """
    if "->" in (segment or "") or "::" in (segment or ""):
        return None
    match = re.match(r"\s*(?:this\.)?([A-Za-z_$][\w$]*)", segment or "")
    return match.group(1) if match else None


def _guava_gate(text: str) -> tuple[str, list[str]] | None:
    """The ``Futures.`` static this carrier is, with its argument segments — or None (R-02).

    The receiver boundary-matched, the text parsed into top-level segments, the arity fitting the verb, and the
    first segment holding a lambda or method reference sitting at the verb's callback position. Anything else —
    a project twin, a wrong arity, a callback anywhere else, a text that will not parse — is not a registration.
    """
    found = _FUTURES_STATIC.search(text or "")
    if found is None:
        return None
    verb = found.group(1)
    segments = _split_top_level(text or "", found.end() - 1)
    if segments is None:
        return None
    low, high = _GUAVA_ARITY[verb]
    if not low <= len(segments) <= high:
        return None
    first = next((i for i, s in enumerate(segments) if "->" in s or "::" in s), None)
    if first != _GUAVA_CALLBACK_AT[verb]:
        return None
    return verb, segments


def _carrier_span_lines(spans: dict, places: list, idx: int | None, registration: int) -> set[int]:
    """The lines the carrier's source span covers — or the registration line where no span resolves.

    The fallback is the registration line alone: a row the span cannot place is read where the carrier begins,
    and nowhere else.
    """
    span = spans.get(idx) if idx is not None else None
    if span is None or not places or span[1] <= span[0]:
        return {registration}
    return set(range(places[span[0]][0], places[span[1] - 1][0] + 1))


def _chain_prefix_rows(root: str | Path | None, publisher_file: str, calls: list[dict],
                       listener_idx: int | None, listener_text: str, registration: int) -> list[int]:
    """The carrier's chain-prefix rows: the inner links its text extends (R-02 subscribe).

    A prefix row is a non-argument row on the carrier's span lines whose text the carrier's extends link by link
    (``mono.subscribeOn(sched)`` under ``mono.subscribeOn(sched).subscribe(..)``) and whose span the carrier's
    holds where both resolve — so a twin discarded in a separate statement on the same line is not one. Only a
    scheduler-chained subscribe has prefix rows; every other listener has none.
    """
    if listener_idx is None or not _subscribe_match(listener_text or ""):
        return []
    spans, _blob, places = _call_spans(root, publisher_file, calls)
    lines = _carrier_span_lines(spans, places, listener_idx, registration)
    carrier_span = spans.get(listener_idx)
    out = []
    for i, other in enumerate(calls):
        if i == listener_idx or other.get("status") == "arg":
            continue
        prefix = other.get("text") or ""
        if not prefix or not (listener_text or "").startswith(prefix + "."):
            continue
        if (other.get("line") or 0) not in lines:
            continue
        span = spans.get(i)
        if carrier_span is not None and span is not None and not (
                carrier_span[0] <= span[0] and span[1] <= carrier_span[1]):
            continue
        out.append(i)
    return out


def _subject_drop(root: str | Path | None, publisher_file: str, calls: list[dict], listener_idx: int | None,
                  listener_text: str, registration: int, accesses: list[dict], receiver: str,
                  shadowed: bool) -> set[int]:
    """The rows of ``accesses`` that are an R-02 registration's own subject reads.

    A subscribe chain owns the identifiers inside its prefix parens; a ``Futures.`` static owns its segment-0
    root (the future) and its last-segment root (the executor) — lambda and method-reference segments owning
    nothing, so a two-argument call's callback excludes no row. Per root the first read row on the carrier's
    span lines is the registration's, first-only mirroring ``_registration_read``, and the receiver's own row
    stays its own: where a root names the receiver, that row is not dropped twice. Instance verbs drop nothing.
    """
    spans, _blob, places = _call_spans(root, publisher_file, calls)
    lines = _carrier_span_lines(spans, places, listener_idx, registration)
    roots: list[str] = []
    if _subscribe_match(listener_text or ""):
        for i in _chain_prefix_rows(root, publisher_file, calls, listener_idx, listener_text or "",
                                    registration):
            prefix = calls[i].get("text") or ""
            segments = _split_top_level(prefix, prefix.find("(")) if "(" in prefix else None
            for segment in segments or []:
                name = _segment_root(segment)
                if name:
                    roots.append(name)
    else:
        gate = _guava_gate(listener_text or "")
        if gate is not None:
            for segment in (gate[1][0], gate[1][-1]):
                name = _segment_root(segment)
                if name:
                    roots.append(name)
    if not roots:
        return set()
    own = _registration_read(accesses, registration, receiver, shadowed=shadowed)
    drop = set()
    for name in roots:
        for i, access in enumerate(accesses):
            if (i != own and (access.get("line") or 0) in lines and access.get("rw") == "read"
                    and _short(access.get("state") or "") == name):
                drop.add(i)
                break
    return drop


def _completion_before(calls: list[dict], listener_text: str,
                       registration: int) -> tuple[int, str | None, str, bool] | None:
    """The completion row that voids the registration — or None (R-02 complete-before).

    A call of the completion family on the registration's own carrier — the instance or chain receiver, or the
    segment-0 root of a ``Futures.`` static — on an earlier line or the registration's own. The earliest line
    voids where several complete; a completion after the registration is not one (it stays a call after it).
    Returns the completion's line, the carrier, its text, and whether it completes asynchronously.
    """
    gate = _guava_gate(listener_text or "")
    carrier = _segment_root(gate[1][0]) if gate is not None else _registration_receiver(listener_text or "")
    best = None
    for idx, c in enumerate(calls):
        if c.get("status") == "arg":
            continue
        found = _COMPLETION_CALL.search(c.get("text") or "")
        if found is None or (c.get("line") or 0) > registration:
            continue
        if _registration_receiver(c.get("text") or "") != carrier:
            continue
        key = ((c.get("line") or 0), idx)
        if best is None or key < best[0]:
            best = (key, ((c.get("line") or 0), carrier, c.get("text") or "",
                          found.group(1) == "completeAsync"))
    return best[1] if best else None


#: A local, a parameter, or a field written in Java: an optional ``final`` or ``var``, then a capitalised or generic
#: type, a primitive, or ``var`` itself, then the name and then the token that closes a declarator. It cannot tell a
#: local from a field, which is why its caller bounds the lines it reads (`_shadowed_receiver`).
_DECLARATION = re.compile(
    r"\b(?:(?:final|var)\s+)?(?:[A-Z][\w$.]*(?:<[^;=(){}]*>)?(?:\[\])?"
    r"|var|boolean|byte|char|short|int|long|float|double)\s+([A-Za-z_$][\w$]*)\s*(?=[=;,:)])")

#: A lambda parameter, written with no type: ``kexFuture -> { ... }`` shadows a field of that name inside the lambda.
_LAMBDA_PARAM = re.compile(r"\b([A-Za-z_$][\w$]*)\s*->")

#: The receiver written as a field of this object: ``this.kexFuture`` is the field whatever a local is called.
def _receiver_is_this(text: str, receiver: str) -> bool:
    """Is the registration's receiver written ``this.<receiver>`` — the field, that no local can shadow?

    ``this.kexFuture.addListener(..)`` and ``KexSession.this.kexFuture.addListener(..)`` name the field; the local
    beside them has the same name and nothing to do with the read row on that line.
    """
    parts = (text or "").split("(", 1)[0].strip().split(".")
    return len(parts) >= 3 and parts[-2] == receiver and parts[-3] == "this"


def _code_only(lines: list[str], start: int, end: int) -> list[str]:
    """Those lines as code: a comment, a string or a char literal is blanked, so only a written declaration is read.

    A line that reads ``// Object kexFuture = null;`` declares nothing, and neither does ``String s = "Object
    kexFuture;";`` — reading either as a declaration stopped the registration's own read from being excluded and
    refused a tree that passes. Blanking keeps one output line per input line, so every reader finds each line at
    its own number. The Java **text block** (three double quotes opening and closing) is not read as one string:
    this knows the single-character quote only, so a declaration written inside a text block is not blanked and can
    be read as code — over-strict, refusing a tree that passes, and the direction stated in ``_shadowed_receiver``.
    """
    out: list[str] = []
    block = False
    for i in range(start, end + 1):
        text = lines[i - 1] if 0 < i <= len(lines) else ""
        kept: list[str] = []
        j, quote = 0, ""
        while j < len(text):
            ch = text[j]
            if block:
                if text.startswith("*/", j):
                    block = False
                    j += 2
                else:
                    j += 1
                continue
            if quote:
                if ch == "\\":
                    j += 2
                    continue
                if ch == quote:
                    quote = ""
                j += 1
                continue
            if text.startswith("//", j):
                break
            if text.startswith("/*", j):
                block = True
                j += 2
                continue
            if ch in "\"'":
                quote = ch
                j += 1
                continue
            kept.append(ch)
            j += 1
        out.append("".join(kept))
    return out


def _shadowed_receiver(root: Path, publisher_fn: dict, receiver: str, registration: int,
                       registration_text: str = "") -> bool | None:
    """Does the publisher declare a local or a parameter of the receiver's own name at or before the registration?

    The facts carry a state per access and no receiver: an access row is emitted for a field access and for nothing
    else, so ``Object kexFuture = new Object(); kexFuture.addListener(..)`` leaves no row of the field behind while
    ``this.kexFuture`` beside it does. Nothing in the table says which of the two a read row on the registration's
    line belongs to, and the declaration is in the source rather than in the facts, so this reads the publisher's own
    lines: a local of that name at or before the registration shadows the field, and then no row on that line is the
    registration's own read of it.

    Only the publisher's block is read — the lines from the function's first line to the registration's — and every
    line in it counts at whatever indent it sits at, since a local declared in an enclosing block is in scope at a
    nested registration: a method-level local shadows the field for the whole method body (JLS §6.3/§14.4).
    A receiver written as a field of this object (``this.kexFuture.addListener(..)``) is not shadowed by anything,
    whatever a local is called, and
    neither is one on a line whose only declaration is a comment or a string (``_code_only``): reading either as a
    shadow stopped the exclusion where the row really was the registration and refused a tree that passes.

    The shapes it still does not read, and the direction each errs in: a declaration split over lines (``Object`` and
    then ``kexFuture`` on the next) is not matched, and neither is a type whose simple name starts lowercase
    (``mytype kexFuture``), since a type name here is a capitalised one, a primitive or ``var`` — both leave the tree
    unshadowed, which is the fail-open direction. A **multi-declarator** is the same direction: in
    ``Object a = x, kexFuture = y;`` only the first name follows its type, so ``kexFuture`` is not read as a shadow and
    the tree stays unshadowed. A **parenthesised lambda parameter** is the same direction again: ``_LAMBDA_PARAM``
    matches a bare name before ``->``, so ``(kexFuture) -> ...`` is not matched and its shadow is not read. A same-name
    local declared in a block that closed before the registration reads as a shadow at any indent and refuses
    the tree: fail-closed, which is the direction this reading is allowed to err in. A Java
    **text block** (three double quotes opening and closing) is not blanked by ``_code_only`` — that reader knows only
    the single-character quote — so a declaration written inside one is read as code and can shadow the receiver, the
    over-strict direction: a tree that passes is refused rather than a shadow missed.
    """
    if not receiver:
        return False
    if _receiver_is_this(registration_text, receiver):
        return False                    # ``this.kexFuture.addListener``: the receiver is the field, not a local
    lines = _lines(root, publisher_fn.get("file") or "")
    if not lines or not 0 < registration <= len(lines):
        return None
    start = max(1, min(publisher_fn.get("line") or 1, registration))
    code = _code_only(lines, start, registration)
    for i, text in enumerate(code, start):
        for m in _DECLARATION.finditer(text):
            if m.group(1) == receiver:
                return True
        for m in _LAMBDA_PARAM.finditer(text):
            if m.group(1) == receiver:
                return True
    return False


def _after_the_registration(access: dict, registration: int) -> bool:
    """Is this access work the publisher does at or after the registration, rather than before it?

    An access written on the registration's own line counts: the registration is one statement among others there, and
    a spin after it on that line is the same spin as one written below it. ``_registration_read`` names the one access
    that is not work beside it — the registration's own read of its receiver — and the caller leaves that single row
    out; a second read of the same state on that line, or a write of it, is work and counts.
    """
    return (access.get("line") or 0) >= registration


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

    # -- peer-origin: pinned entry -> ... -> sink over resolved calls inside this tree ---------------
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
                "no resolved call path from the pinned entry to the fault site")
        else:
            chain = got
            add("peer-origin", True,
                f"{_short(entry)} (pinned entry) reaches {_short(sink)} over resolved calls: "
                + " -> ".join(_short(x.rsplit(':', 1)[0]) + ":" + x.rsplit(':', 1)[1] for x in chain))
    else:
        add("peer-origin", False, "the entry or the sink function is not in the tree's facts",
            "actors.entry / actors.sink name no function of this tree")

    # -- async-transport: the writer is a completion-listener lambda target, and the publisher makes no call
    #    after the registration that can make it wait ------------------------------------------------
    listener = None
    listener_bodies: list[str] = []
    registration_args: tuple = ()
    listener_idx: int | None = None
    calls = _call_targets(functions, publisher or "")
    publisher_file = (functions.get(publisher) or {}).get("file") or ""
    paired = _registration_pairs(root, publisher_file, calls)
    verb_call = False
    # Every registration is read, and the one taken is the earliest by line that installs the writer — the row order
    # the table lists them in decides nothing. A registration whose body is read to the bound without reaching the
    # writer is undecided: its callback may install the writer past the bound, and when it comes before the one
    # taken, it may open the window first, so the obligations that date the window refuse and name it.
    undecided: list[tuple[int, dict, list]] = []
    not_known: list[tuple[int, dict, str]] = []
    for ci, c in enumerate(calls):
        text = (c.get("text") or "")
        # The registration table: the seven historic verbs plus the JDK completion-stage family. The long
        # distinctive verbs match by substring, as before; under that rule each Async twin is covered by its
        # base verb — except ``handle``, which alone is boundary-matched (bare ``"handle"`` would catch the
        # sink's own ``handleKexMessage``), so its twin ``handleAsync`` is listed outright. R-02 reads two
        # shapes beside them: a ``subscribe`` chained with a scheduler twin in the carrier's own text, and
        # the ``Futures.`` statics with the callback at its argument position. A ``Futures.``-receiver static
        # registers only through that gate — it never falls back to the substring rule.
        if _FUTURES_STATIC.search(text) is not None:
            if _guava_gate(text) is None:
                continue
        elif not (any(m in text for m in ("addListener", "addCallback", "onComplete", "whenComplete",
                                          "addCompletionListener", "thenAccept", "thenRun",
                                          "thenApply", "thenCombine", "thenCompose",
                                          "exceptionally", "exceptionallyCompose", "handleAsync"))
                  or re.search(r"\bhandle\s*\(", text)):
            if not _subscribe_match(text):
                continue
        verb_call = True
        # the callback is an argument paired with the carrier by source span, not by line: the writer is its
        # target, or is reached from it
        found = None
        cut_here: list = []
        for ai, arg in enumerate(calls):
            if arg.get("status") != "arg" or (ci, ai) not in paired:
                continue
            for t in arg.get("targets") or []:
                if t == writer or (writer or "") in _region(t, functions, bound=cut_here):
                    # every body the registration installs: what runs when the future completes, and so not what
                    # the publisher did before the window opened
                    found = [body for body in arg.get("targets") or [] if body in functions]
                    break
        if found is None:
            if cut_here:
                undecided.append((c.get("line") or 0, c, cut_here))
            elif not _a_project_handle(functions, c):
                args = [calls[ai] for (cj, ai) in sorted(paired) if cj == ci
                        and calls[ai].get("status") == "arg"]
                if not args:
                    not_known.append((c.get("line") or 0, c, "no argument"))
                elif _shares_its_line(c, calls) and not any(
                        _held_by_span(root, publisher_file, calls, c, arg) for arg in args):
                    not_known.append((c.get("line") or 0, c, "row order"))
        elif listener is None or (c.get("line") or 0) < (listener.get("line") or 0):
            listener = c
            listener_idx = ci
            listener_bodies = found
            # the registration's own argument rows, by row: the same body handed to another call is not one
            registration_args = tuple(calls[aj] for cj, aj in sorted(paired) if cj == ci)
    opened = listener.get("line") or 0 if listener is not None else None
    earlier = sorted((u for u in undecided if opened is None or u[0] < opened), key=lambda u: u[0])
    undecided_clause = (_undecided_clause(writer, earlier) if earlier else "")
    unpaired = sorted((u for u in not_known if opened is None or u[0] < opened), key=lambda u: u[0])
    unpaired_clause = (_unpaired_clause(writer, unpaired) if unpaired else "")
    if listener is None:
        if verb_call:
            missing = (f"no completion-listener call in {_short(publisher or '?')} is paired with an argument "
                       f"that reaches {_short(writer or '?')} as its callback")
        else:
            missing = (f"no call in {_short(publisher or '?')} registers {_short(writer or '?')} as a completion "
                       f"listener")
        if undecided_clause:
            missing = f"{missing} within four calls of the body it installs; and {undecided_clause}"
        add("async-transport", False,
            f"no registration of {_short(writer or '?')} as a completion listener in {_short(publisher or '?')}",
            missing)
    else:
        registration = listener.get("line") or 0
        # What the registering function does once the registration is on record: a call on a later line, or a
        # second call on the registration's own line. The registration's own rows — the carrier and the argument
        # rows paired with it — are the registration itself, not work done after it, wherever the argument's line
        # falls: a split registration's argument sits a line below the carrier's begin.
        registration_arg_ids = {id(calls[ai]) for (ci, ai) in paired if ci == listener_idx}
        # R-02: a subscribe chain's prefix rows are the registration's subject expression — the registration
        # itself, not calls after it — so they are out beside the carrier and its argument rows. A call nested
        # inside a prefix's parens is not a prefix row, and still refuses.
        prefix_ids = {id(calls[i]) for i in _chain_prefix_rows(root, publisher_file, calls, listener_idx,
                                                              listener.get("text") or "", registration)}
        after_calls = [c for c in calls
                       if c is not listener
                       and id(c) not in registration_arg_ids
                       and id(c) not in prefix_ids
                       and ((c.get("line") or 0) > registration
                            or (c.get("line") == registration and c.get("status") != "arg"))]
        publisher_fn = functions.get(publisher) or {}
        # A wait the facts name, at or after the registration: the publisher's own blocking call, or a call into a
        # callee the tree records as blocking. Both rows carry a line *in the publisher*, so neither is a line read
        # across functions. A per-callee ``blocking_transitive`` list is not read here: its lines are the callee's,
        # and comparing those with the registration line is the cross-function comparison this module refuses;
        # ``blocks_via`` is the same fact with the line the publisher's call has.
        waited = [b for b in list(publisher_fn.get("blocking") or []) + list(publisher_fn.get("blocks_via") or [])
                  if (b.get("line") if isinstance(b, dict) else 0) >= registration]
        # Work in the publisher's own body at or after the registration that is not a call: a spin on a field is a
        # read of it, and the facts cannot say whether that work waits. It is not evidence of not waiting, so it
        # refuses. An access on the registration's own line counts as after it, the registration's own read of its
        # receiver aside; that read is the registration, and it is one row — a spin on the receiver written on the
        # same line is the second read of it, and counts. The row is the registration's only where the receiver is
        # the field: called on a local of the field's own short name it leaves no row, and then the first read of
        # that name on the line is the spin beside it (``_shadowed_receiver``).
        receiver = _registration_receiver(listener.get("text") or "")
        accesses = publisher_fn.get("accesses") or []
        # Moved above the shadow check from beside the branches below: the unreadable-source refusal names it,
        # and a second definition would add an int-slice twin site. The nearest-``if`` guard is the same here.
        where = f"line {registration} ({(listener.get('text') or '')[:70]!r})"
        # Read once for the two readers below: None means the publisher's source cannot be read (or the
        # registration falls outside it), and then no read on the line can be told from the registration's own —
        # refuse, naming the file (the null-sink P1 mirror). Past the check the local is a bool, as before.
        shadowed = _shadowed_receiver(root, publisher_fn, receiver, registration,
                                      listener.get("text") or "")
        if shadowed is None:
            add("async-transport", False,
                f"{_short(publisher)} registers {_short(writer)} as a callback at {where}: "
                f"the source of {publisher_file or '?'} cannot be read, "
                "so the registration's own read cannot be told from work beside it",
                f"the source of {publisher_file or '?'} cannot be read, so whether the publisher waits "
                "after the registration cannot be decided from this tree's facts")
        else:
            # R-02: a subscribe chain's prefix arguments and a ``Futures.`` static's subject arguments are the
            # registration's own reads, not work beside it. Their rows leave the table here — the registration's
            # own read of its receiver aside, which the lines below still exclude by index — so the own-read and
            # after-access readings below are untouched, and instance verbs filter nothing.
            if _subscribe_match(listener.get("text") or "") or _guava_gate(listener.get("text") or "") is not None:
                drop = _subject_drop(root, publisher_file, calls, listener_idx, listener.get("text") or "",
                                     registration, accesses, receiver, shadowed)
                accesses = [a for i, a in enumerate(accesses) if i not in drop]
            own_read = _registration_read(accesses, registration, receiver, shadowed=shadowed)
            after_accesses = [a for i, a in enumerate(accesses)
                              if i != own_read and _after_the_registration(a, registration)]
            # Whether a call can wait is a fact only where the tree's extractor names blocking calls at all. The Java
            # extractor names none (`facts/raw.py`: ``blocking`` and ``blocks_via`` are always empty for Java), so on a
            # Java tree this set is empty *because nothing was recorded*, not because nothing waits. Reading that
            # emptiness as "the publisher never waits" is how this obligation passed on a publisher that awaited a
            # future straight after registering a listener: a fact-set that cannot decide the question was counted as
            # a fact that decided it. A call after the registration on such a tree is now a refusal.
            named_blocking = sum(1 for f in functions.values()
                                 for b in list((f or {}).get("blocking") or []) + list((f or {}).get("blocks_via") or []))
            blocking_recorded = named_blocking > 0
            # R-02 complete-before: a completion of the registration's carrier on an earlier line — or on the
            # registration's own line, where no order is read — voids the window, so the completion branch speaks
            # instead of every branch that assumes a live one. An earlier-undecided registration that predates the
            # completion keeps the undecided sentence: it may open a live window first. The clause is blanked for
            # the branch below and restored after it, so publish-before-assign reads the clause it always read.
            completion = _completion_before(calls, listener.get("text") or "", registration)
            kept_undecided = undecided_clause
            if completion is not None and not any(u[0] < completion[0] for u in earlier):
                undecided_clause = ""
            if undecided_clause:
                add("async-transport", False,
                    f"{_short(publisher)} registers {_short(writer)} as a callback at {where}, and an earlier registration "
                    f"may install it: {undecided_clause}",
                    f"a registration before line {registration} may be the one that installs {_short(writer)}, so which "
                    f"registration opens the window is not decided by these facts: {undecided_clause}")
            elif completion is not None:
                cline, carrier, ctext, casync = completion
                if cline == registration:
                    add("async-transport", False,
                        f"{_short(publisher)} registers {_short(writer)} as a callback at {where} but the carrier "
                        f"{carrier} is completed on the registration's own line {registration} ({ctext[:70]!r}), so "
                        f"the callback may run inside the registration",
                        "the carrier is completed on the registration's own line, "
                        "so the completion may not be a later event")
                elif casync:
                    add("async-transport", False,
                        f"{_short(publisher)} registers {_short(writer)} as a callback at {where} but the carrier "
                        f"{carrier} is completed asynchronously at line {cline} ({ctext[:70]!r}) and may already be "
                        f"completed, so the callback may run inside the registration",
                        "the carrier may complete before the registration, so the completion may not be a later event")
                else:
                    add("async-transport", False,
                        f"{_short(publisher)} registers {_short(writer)} as a callback at {where} but the carrier "
                        f"{carrier} was already completed at line {cline} ({ctext[:70]!r}), so the callback runs "
                        f"inside the registration",
                        "the carrier completes before the registration, so the completion is not a later event")
            elif waited:
                add("async-transport", False,
                    f"{_short(publisher)} registers the callback at {where} but blocks after it "
                    f"({len(waited)} blocking call(s)): the listener may run before the registration returns",
                    "the publisher waits, so the completion is not a later event")
            elif after_calls and not blocking_recorded:
                made = ", ".join(f"{(c.get('text') or '').strip()[:40]!r} at line {c.get('line')}"
                                 for c in after_calls[:3])
                more = f" and {len(after_calls) - 3} more" if len(after_calls) > 3 else ""
                add("async-transport", False,
                    f"{_short(publisher)} registers {_short(writer)} as a callback at {where} and then calls "
                    f"{made}{more}",
                    "the extractor records no blocking facts, so whether the publisher waits after the registration "
                    "cannot be decided from this tree's facts")
            elif after_accesses:
                touched = ", ".join(f"{_short(a.get('state') or '?')} ({a.get('rw')}) at line {a.get('line')}"
                                    for a in after_accesses[:3])
                more = f" and {len(after_accesses) - 3} more" if len(after_accesses) > 3 else ""
                add("async-transport", False,
                    f"{_short(publisher)} registers {_short(writer)} as a callback at {where} and then works on "
                    f"{touched}{more}: work after the registration that is not a call",
                    "a loop or a wait that is not a call is recorded as a state access, and the facts cannot say "
                    "whether it waits: refusing rather than passing on work they cannot classify")
            elif after_calls:
                tail = (f"and the {len(after_calls)} call(s) it makes after it are none of them among the "
                        f"{named_blocking} blocking call(s) this tree records")
                add("async-transport", True,
                    f"{_short(publisher)} registers {_short(writer)} as a callback at {where} {tail}, so nothing it "
                    f"does once the registration is on record is recorded as waiting")
            else:
                add("async-transport", True,
                    f"{_short(publisher)} registers {_short(writer)} as a callback at {where} and makes no call and "
                    f"touches no state at or after it, so nothing it does once the registration is on record is recorded "
                    f"as waiting")
            undecided_clause = kept_undecided

    # -- publish-before-assign: a state the peer's path validates, written before the registration ---------
    # The fault line's read is read once, here, because two obligations are about it: the field this line uses is
    # what an assignment may not stand in for as a "publication" below, and what ``null-sink`` tests for a guard.
    # It is the read at the pinned line or none: a read on another line never stands in for it, because the stand-in
    # would become the evidence and ``raced`` with no word that it is one. A miss, or no pin, refuses both obligations
    # with one reason, naming the pin and the lines the facts do record reads at, so the pin can be moved.
    sink_fn = functions.get(sink or "") or {}
    reads = [a for a in sink_fn.get("accesses", []) if a.get("rw") == "read" and a.get("line") is not None]
    focal = next((a for a in reads if sink_line is not None and a.get("line") == sink_line), None)
    if focal is not None:
        no_focal = ""
    elif not reads:
        no_focal = f"{_short(sink or '?')} reads no field in the facts"
    else:
        read_lines = sorted({a["line"] for a in reads})
        shown = ", ".join(str(n) for n in read_lines[:6])
        more = f" and {len(read_lines) - 6} more" if len(read_lines) > 6 else ""
        if sink_line is not None:
            where = (f"the pinned fault line {sink_fn.get('file') or '?'}:{sink_line} is not a line where the facts "
                     f"record a read by {_short(sink or '?')}: they record")
        else:
            where = f"no fault line is pinned for {_short(sink or '?')}: the facts record"
        no_focal = f"{where} its reads at line(s) {shown}{more}, and none is taken in its place"
    fault = focal.get("line") if focal else None
    raced = focal.get("state") if focal else None
    listener_line = listener.get("line") if listener else None
    # The callers on the peer's own path to the sink, the sink itself apart: a guard that runs there is a guard of
    # this path, even when it sits in a function above the sink's own body.
    chain_functions = {hop.rsplit(":", 1)[0] for hop in chain}
    chain_functions.discard(sink or "")
    # Each hop after the first names the line, *in the hop before it*, of the call that steps toward the sink
    # (``peer-origin`` appends ``target:call line`` as it walks). A caller's read is only before the use if it is
    # before that call: a read after the call returns is a read after the sink has already run.
    toward_sink: dict[str, int] = {}
    for here, nxt in zip(chain, chain[1:]):
        try:
            toward_sink.setdefault(here.rsplit(":", 1)[0], int(nxt.rsplit(":", 1)[1]))
        except (IndexError, ValueError):
            continue

    # the calls the reader side's own walk stops at, recorded by ``_region`` where it stops: a refusal that found no
    # read names them, since a read past them is neither counted nor ruled out
    reader_cut: list = []
    reader_read: set = set()

    def reads_before_the_use(state: str) -> str:
        """Where the path to the fault site reads ``state`` before the use, or ``""`` when it reads it nowhere.

        Three places count, each of them *before* the step toward the use that follows it: the sink's own body above
        the fault line; a function the sink's body calls at or above that line with the functions that call reaches —
        that function, and two calls below it, three functions in all, the bound ``_region(depth=2)`` holds, and a
        fourth is not reached (the guard it runs first, and the guards those run); and a caller on the peer's path to
        the sink, reading it before that caller's own call toward the sink. A state that no function of this path
        reads before its step is not the precondition the reader validates — which is what the obligation says, and
        what the check asks for instead of any read anywhere in the sink's region, after the use included, or in a
        caller after the call it makes.

        A caller whose call line toward the sink is not in the facts is not decided: a read it makes is not a read
        *before* that call, and is not counted. That is the fail-closed side, and a table whose step is ``None`` is
        the fixture ``STEP_NOT_KNOWN`` that pins it.
        """
        for a in sink_fn.get("accesses", []):
            if (a.get("rw") == "read" and a.get("state") == state and a.get("line") is not None
                    and (fault is None or a["line"] < fault)):
                return sink or ""
        for c in sink_fn.get("calls", []):
            if fault is not None and (c.get("line") or 0) > fault:
                continue
            for t in c.get("targets") or []:
                region = _region(t, functions, depth=2, bound=reader_cut)
                reader_read.update(region)
                for f in region:
                    if any(a.get("rw") == "read" and a.get("state") == state
                           for a in (functions.get(f) or {}).get("accesses", [])):
                        return f
        for f in sorted(chain_functions):
            step = toward_sink.get(f)
            if step is None:                  # no known call line: the read's place against the use is not decided
                continue
            if any(a.get("rw") == "read" and a.get("state") == state and a.get("line") is not None
                   and a["line"] < step
                   for a in (functions.get(f) or {}).get("accesses", [])):
                return f
        return ""

    # A path through the registration is not a path before it: the listener the registration installs runs when the
    # future completes, so a write reached only through it is a write made after the window opened. Excluding the
    # registration's own call row and the argument it installs is what stops a writer declared above the registration
    # from "publishing" by being declared there. Every other argument body is excluded the same way, and for the same
    # reason: an executor runs the body it is handed after the registration returned. The writer itself is never
    # excluded: a publisher that also calls it on a line of its own before the registration does publish those writes
    # before the window, and that path keeps its own call line — in either registration form, a lambda or a method
    # reference.
    through = frozenset(listener_bodies if listener_line is not None else ())
    placed_rows = ((getattr(getattr(inputs, "facts", None), "_derived", None) or {}).get("placed_bodies", []))
    placed = {(p.get("function"), p.get("line"), p.get("body")): p for p in placed_rows}
    walked_cut: list = []
    reached, placed_path = _region_calls(publisher or "", functions, depth=2, through_registration=listener,
                                         placed=placed, registration_bodies=through, bound=walked_cut)
    # The bodies that region left out, named by the refusal rather than dropped in silence: one handed to a
    # recognised executor is deferred by the hand-off fact, one handed to a carrier with no hand-off entry may run on
    # the spot, and then the write it holds is a publication before the registration the check does not count.
    # Reading them here changes no verdict; it is what lets the sentence say which write it left out, and which of the
    # two it is looking at. A body the facts place is neither: it is counted, and the sentence names the placement.
    cut = _past_the_bound(walked_cut)
    handed = _handed_bodies(publisher or "", functions, through_registration=listener, root=root,
                            handoffs=getattr(getattr(inputs, "facts", None), "handoffs", None),
                            registration_bodies=through, placed=placed, region=reached,
                            registration_args=registration_args if listener_line is not None else ())
    # A write is the extractor's own, so it is a write only where it is not the field's construction: ``via`` is how
    # both the Java and the Python tables mark an initialiser or a constructor's assignment. An initialiser publishes
    # nothing; it sets the field's starting value.
    writes = [(a.get("state"), a["line"] if f == publisher else called_at, hop, f)
              for f, (called_at, hop) in reached.items()
              for a in (functions.get(f) or {}).get("accesses", [])
              if a.get("rw") == "write" and a.get("line") is not None
              and a.get("via") != "construction"]
    if listener_line is None:
        none_found = (f"{_short(publisher or '?')} has no completion-listener registration of {_short(writer or '?')}, "
                      f"so there is no registration for a publication to precede")
        add("publish-before-assign", False,
            f"{none_found}; and {undecided_clause}" if undecided_clause else none_found,
            f"no completion-listener registration for a publication to precede that installs the writer within four "
            f"calls of its body; and "
            f"{undecided_clause}" if undecided_clause else
            "no completion-listener registration for a publication to precede")
    elif focal is None:
        # Without the fault line's read the field whose assignment is the window is not known, so the ``s != raced``
        # exclusion below would exclude nothing and that assignment would count as a publication: refuse instead.
        refusal = (f"{no_focal}, so the field the fault line reads is not known, and no write can be counted as "
                   f"published before the window")
        add("publish-before-assign", False, refusal, refusal)
    else:
        # A publication is the publisher's own write, on a line *before* the registration, of a state that is not the
        # field the fault line reads: the assignment to that field is the window itself, and a writer method that
        # merely sits above the registration in the file published nothing before it. A write on the registration's
        # own line is not one of these: the facts carry no column, so they do not record which side of the
        # registration it runs on, and the reading that counts it as before passes a publisher that registers first
        # and publishes after (the fail-closed choice, and the refusal says so by name).
        published = [(s, ln, hop, f) for (s, ln, hop, f) in writes
                     if s and s != raced and ln < listener_line]
        readers = [(s, ln, hop, f, r) for (s, ln, hop, f) in published if (r := reads_before_the_use(s))]
        blocking = [u[0] for u in earlier] + [u[0] for u in unpaired]
        first_blocking = min(blocking) if blocking else None
        if readers and first_blocking is not None and \
                (sorted(readers, key=lambda h: h[1] or 0)[0][1] or 0) >= first_blocking:
            # the earliest publication is not before a registration that may open the window first: fail closed
            s, ln, hop, f, r = sorted(readers, key=lambda h: h[1] or 0)[0]
            place = _write_place(publisher or "", f, ln, hop, _short(publisher or ""), placed_path.get(f, ()))
            clauses = " ".join(x for x in (undecided_clause, unpaired_clause) if x)
            missing = (f"{_short(s)} is written in {_short(f)}{place}, before the listener registration at line "
                       f"{listener_line} but not before the registration at line {first_blocking}, which may install "
                       f"{_short(writer)} first: {clauses}")
            add("publish-before-assign", False, missing, missing)
        elif readers:
            s, ln, hop, f, r = sorted(readers, key=lambda h: h[1] or 0)[0]
            place = _write_place(publisher or "", f, ln, hop, _short(publisher or ""), placed_path.get(f, ()))
            add("publish-before-assign", True,
                f"{_short(s)} is written in {_short(f)}{place}, before the listener registration at line "
                f"{listener_line}, and {_short(r)} on the path to {_short(sink)} reads it before it reaches the fault "
                f"line")
        else:
            before = [(s, ln) for (s, ln, _hop, _f) in writes if ln < listener_line]
            # What the region writes that is not before the registration: a path the publisher takes after it, a
            # write the facts record on the registration's own line with no order against it, and the bodies the
            # registration installs. All three are named in the refusal, because "no publication" and "a publication
            # that runs after the window opened" are different mistakes.
            after: dict[str, set[str]] = {}
            beside: dict[str, set[str]] = {}
            for (s, ln, hop, f) in writes:
                if not s or ln < listener_line:
                    continue
                place = f"in {_short(f)}{_write_place(publisher or '', f, ln, hop, 'it', placed_path.get(f, ()))}"
                if ln == listener_line:
                    beside.setdefault(s, set()).add(
                        place + ", on the registration's own line, where the facts record no order against the "
                        "registration")
                else:
                    after.setdefault(s, set()).add(place)
            callback_cut: list = []
            for body in sorted(through):
                for f in _region(body, functions, depth=2, bound=callback_cut):
                    for a in (functions.get(f) or {}).get("accesses", []):
                        if a.get("rw") == "write" and a.get("state") and a.get("via") != "construction":
                            after.setdefault(a["state"], set()).add(
                                f"in {_short(f)}, the callback its registration at line {listener_line} installs")

            def listing(places: dict[str, set[str]]) -> str:
                return "; ".join(f"writes {_short(s)} {' or '.join(sorted(where))}"
                                 for s, where in sorted(places.items()))

            window = f", and {_short(raced)} is the field the fault line reads, so its assignment is the window itself"
            everything: dict[str, set[str]] = {}
            for places in (after, beside):
                for s, where in places.items():
                    everything.setdefault(s, set()).update(where)
            # With a cut, every "nothing" below is said of the writes within the bound, which is all the walk read
            nothing = (f"nothing these facts place within two calls of {_short(publisher)} is published" if cut else
                       "nothing is published")
            read_to = ", read two calls deep," if cut else ""
            # "the one state" and "the only state" claim the raced field is all that is written before the registration,
            # so they speak only when no other state is (``published``); otherwise ``elif published`` names those
            if raced and not published and any(s == raced for (s, _ln) in before) and cut:
                missing = (f"the one state written before the registration within two calls of {_short(publisher)} is "
                           f"{_short(raced)}, the field the fault line reads: the assignment is the window itself, "
                           f"not a state published before it")
            elif raced and not published and any(s == raced for (s, _ln) in before):
                missing = (f"the only state {_short(publisher)}'s region writes before the registration is "
                           f"{_short(raced)}, the field the fault line reads: the assignment is the window itself, "
                           f"not a state published before it")
            elif published:
                names = ", ".join(sorted({_short(s) for (s, _ln, _hop, _f) in published}))
                missing = (f"{names} is written before the registration, but nothing on the path to "
                           f"{_short(sink)} reads it before the fault line: the guard does not validate it")
                # a call into a function another of these walks read leaves out nothing: that function was read
                listed = _past_the_bound(reader_cut, reader_read)
                if listed:
                    missing = (f"{missing}; and the calls {_short(sink)} makes before the fault line are read only two "
                               f"calls deep, so a read past that bound is neither counted nor ruled out; the calls "
                               f"past it are {_cut_list(listed)}")
            elif after and not beside and not [s for s in after if s != raced] and cut:
                missing = (f"nothing these facts place within two calls of {_short(publisher)} is published before the "
                           f"registration at line {listener_line}: the one write placed there is {_short(raced)}, "
                           f"{' or '.join(sorted(after[raced]))}, and {_short(raced)} is the field the fault "
                           f"line reads, so its assignment is the window itself")
            elif after and not beside and not [s for s in after if s != raced]:
                # the only write the region makes is the field the fault line reads, and it makes it after the
                # registration — the listener's own assignment, which is the window
                missing = (f"nothing is published before the registration at line {listener_line}: the only write "
                           f"these facts place is {_short(raced)}, {' or '.join(sorted(after.get(raced) or []))}, and "
                           f"{_short(raced)} is the field the fault line reads, so its assignment is the window "
                           f"itself")
            elif beside and not after:
                missing = (f"{_short(publisher)} {listing(everything)}{window if raced in everything else ''}: a write "
                           f"on the registration's own line is not one these facts can place before it — they carry a "
                           f"line per access and no order within one — so {nothing} before the window opens")
            elif after and not beside:
                missing = (f"{_short(publisher)} {listing(after)}{window if raced in after else ''}: every one of "
                           f"those writes is after the registration at line {listener_line}, so {nothing} before the "
                           f"window opens")
            elif after or beside:
                missing = (f"{_short(publisher)} {listing(everything)}{window if raced in everything else ''}: the "
                           f"writes there are after the registration at line {listener_line} or on its own line, "
                           f"where the facts record no order against it, so {nothing} before the window opens")
            else:
                missing = (f"{_short(publisher)}'s region{read_to} writes no state these facts place before the "
                           f"listener registration, so {nothing} for the reader's guard to validate")
            # The bodies the region left out, named rather than dropped: an inline carrier runs its argument on the
            # spot, before the registration, and then a write there *is* a publication the check does not count. The
            # sentence says which body it left out, and which of the two placings the facts give it — deferred, where
            # ``handoffs`` records the hand-off, and unplaced where it records none — so it never claims a "nothing"
            # the facts did not decide, and never claims a distinction they do not make.
            if handed:
                missing = f"{missing}; and {_handed_clause(handed, listener_line)}"
            if cut:
                missing = f"{missing}; and {_bound_clause(publisher, cut)}"
            # the bodies the registration installs, read two calls deep for the writes listed after it: a write there
            # past that bound is not listed, and the sentence says so rather than reading as the whole list
            callback_listed = _past_the_bound(callback_cut)
            if callback_listed:
                missing = (f"{missing}; and the bodies the registration at line {listener_line} installs are read only "
                           f"two calls deep for the writes listed after it, so a write past that bound is neither "
                           f"listed nor ruled out; the calls past it are {_cut_list(callback_listed)}")
            add("publish-before-assign", False, missing, missing)

    # -- null-sink: the fault line's read, and no null test above it --------------------------------
    if focal is None and reads:
        add("null-sink", False, f"{no_focal}, so no guard scan ran",
            f"{no_focal}: no read at the fault line to test for a guard")
    elif focal is None:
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
        # An unreadable sink file refuses, mirroring _no_swallow: joining [] scans as "" and would pass
        # byte-identical to a verified unguarded read. The test is the whole file, not the slice, so a
        # readable file takes the path below unchanged; only a missing (or empty) one refuses.
        lines = _lines(root, sink_fn.get("file") or "")
        if not lines:
            sink_file = sink_fn.get("file") or "?"
            add("null-sink", False,
                f"{_short(sink)} reads {field} at {site}: the source of {sink_file} cannot be read, "
                "so no guard scan ran",
                f"the source of {sink_file} cannot be read, so the unguarded read cannot be established")
        else:
            text = "\n".join(lines[start - 1:end])
            tests = [t for t in (f"{field} == null", f"{field} != null", f"requireNonNull({field}",
                                 f"Objects.requireNonNull({field}", f"{field} == null ?")
                     if t in text]
            add("null-sink", not tests,
                f"{_short(sink)} reads {field} at {site} with no null test of it between line {start} and the use"
                if not tests else
                f"{_short(sink)} tests {field} before the use ({', '.join(tests)}): the use is guarded",
                "" if not tests else "a null test precedes the use, so the fault is not the unguarded read")

    ab = abort_path(inputs, actors, profile=profile, root=root)
    add(ab.id, ab.passed, ab.evidence, ab.missing)
    return out


def _close_calls(n: str, functions: dict, *, bound: list) -> list[tuple]:
    """Every close call the handler can reach: in its own body and in what its region reaches, in one order.

    The list is built from the region **sorted**, so nothing downstream of it can inherit the set's iteration
    order — which is what made this fact's witness move (see :func:`_close_call`). ``bound`` is required and
    receives the region's cut, so a refusal that found no close names the calls past the bound.
    """
    out: list[tuple] = []
    for f in sorted(_region(n, functions, depth=2, bound=bound)):
        for c in functions[f].get("calls", []):
            if (c.get("method") == "close" or _CLOSE.search(c.get("text") or "")
                    or c.get("method") == "closeNow"):
                out.append((n, f, c.get("line"), (c.get("text") or "").strip()[:50]))
    return out


def _close_order(call: tuple, functions: dict) -> tuple:
    """The order the candidates are read in: the smaller ``file:line`` first, with the call's text last.

    The file, not the function's name, because the witness is a place a reader looks up; ``file`` then ``line``
    is a total order over distinct places, so the choice is the same on every run and every interpreter. The
    text is the tie-break for two calls recorded at one line (``a.close(); b.close();``), so not even that can
    be decided by whichever the extractor happened to list first.
    """
    _n, f, line, text = call
    return (str((functions.get(f) or {}).get("file") or ""), line if isinstance(line, int) else -1, text)


def _close_call(n: str, functions: dict, *, bound: list):
    """The one close call the abort fact cites for the handler ``n``: a stable choice among the candidates.

    **The finding this answers.** The candidate read was ``for f in _region(...)`` — and ``_region`` returns a
    set. A real tree offers several candidates: the session's own ``close(true)`` inside ``exceptionCaught``,
    and the ``close`` overrides that call resolves to, each of whose bodies makes a close call of its own. So
    the first candidate reached was whichever Python's hash order met first, and the fact's evidence named a
    different site on different runs — the handler's own close on one, an unrelated forwarder's override on the
    next — while the fact itself stayed true. A witness that moves is not evidence: a reader cannot check a
    claim whose location is decided by the interpreter's seed, and a record that prints one site while its own
    README names another has said nothing.

    Two rules pin the choice, and only the choice: the handler's **own** close call when the facts hold one,
    because that is the session's own close path and the fact is about it; otherwise the smallest
    ``file:line`` after a stable sort (:func:`_close_order`). Whether the handler reaches a close at all is
    untouched, so the fact's pass/fail — and the gate's — is exactly what it was.
    """
    calls = _close_calls(n, functions, bound=bound)
    if not calls:
        return None
    own = [c for c in calls if c[1] == n]
    return sorted(own or calls, key=lambda c: _close_order(c, functions))[0]


_CATCH = re.compile(r"\bcatch\b")
_THROW = re.compile(r"\bthrow\b")
_CLOSE = re.compile(r"\bclose(?:Now)?\s*\(")


def _function_end(code: list[str], start: int) -> int | None:
    """The last line of the function starting at ``start``: the ``}`` matching its opening brace.

    ``code`` is the file's ``_code_only`` lines, so a brace in a comment, a string or a char literal cannot
    open or close anything here. The opening brace is the first ``{`` at or after ``start``; the end is where
    the depth it opens returns to zero. None when there is no opening brace or the depth never returns — a
    region the reader cannot bound is not one it can clear.
    """
    depth = 0
    opened = False
    for no in range(start, len(code) + 1):
        for ch in code[no - 1]:
            if ch == "{":
                depth += 1
                opened = True
            elif ch == "}":
                depth -= 1
                if opened and depth == 0:
                    return no
                if depth < 0:
                    return None
    return None


def _block_end(code: list[str], line: int, col: int, last: int) -> int | None:
    """The line of the ``}`` closing the block whose ``{`` comes first at or after ``(line, col)``.

    The search stops at ``last``: a block that does not close inside the function is not bounded, and None
    is the refusal. ``col`` is a column of ``line``, so a ``} catch`` opener on the catch's own line is
    behind the start and never read as this block's close.
    """
    depth = 0
    opened = False
    for no in range(line, last + 1):
        text = code[no - 1] if 0 < no <= len(code) else ""
        for i, ch in enumerate(text):
            if no == line and i < col:
                continue
            if ch == "{":
                depth += 1
                opened = True
            elif ch == "}":
                depth -= 1
                if opened and depth == 0:
                    return no
                if depth < 0:
                    return None
    return None


def _catch_blocks(code: list[str], first: int, last: int) -> list[tuple[int, int]] | None:
    """Every ``catch`` block from ``first`` to ``last``: ``(catch line, block end)`` in line order.

    None when a catch's block cannot be bounded, or when one line holds more than one ``catch``: the reader
    cannot attribute a shared line's ``throw`` to either block, so the region refuses rather than guesses.
    (``catch`` is a reserved word in Java, so a match here is a clause and never a method called ``catch``.)
    """
    blocks = []
    for no in range(first, last + 1):
        if no < 1 or no > len(code):
            return None
        matches = list(_CATCH.finditer(code[no - 1]))
        if len(matches) > 1:
            return None
        for m in matches:
            end = _block_end(code, no, m.end(), last)
            if end is None:
                return None
            blocks.append((no, end))
    return blocks


def _catch_end(code: list[str], start: int, end: int, blocks: list[tuple[int, int]]) -> tuple[str, int] | None:
    """How the catch at ``start`` ends: ``("throw"|"close", line)``, or None when it swallows.

    A block nested strictly inside another catch's is blanked first: a rethrow inside an inner catch is that
    catch's, not this one's, and counting it here would clear a block that only logs. ``close`` beside
    ``throw`` because a catch that closes the session ends the fault as the fact's question asks.
    """
    inner = [(s, e) for (s, e) in blocks if s > start and e <= end]
    for no in range(start, end + 1):
        if any(s <= no <= e for (s, e) in inner):
            continue
        text = code[no - 1] if 0 < no <= len(code) else ""
        if _THROW.search(text):
            return ("throw", no)
        if _CLOSE.search(text):
            return ("close", no)
    return None


def _no_swallow(root: Path | None, functions: dict, fn: str, call_line: int | None) -> tuple[str, str, int]:
    """The no-swallow reading of ``fn``'s region, from the call at ``call_line`` to the function's end.

    Returns ``(verdict, text, catch count)``. ``"clean"`` carries the evidence — the catch count and the
    rethrow lines, or "no catch in region". ``"swallow"`` names the catch line that neither rethrows nor
    closes. ``"ambiguous"`` names what the reader could not bound: no source, no function end, a call outside
    the function's own lines, or a catch whose block does not close. Both non-clean verdicts refuse downstream;
    only the reason differs.

    The approximation, stated: a ``throw`` on only one branch of a catch block still counts, a catch inside a
    lambda or an inner class in the region must rethrow or close like any other, and a ``close(`` the region
    declares rather than calls would count — narrow source-text patterns over a short region, following the
    null-sink precedent, with the extractor-rows follow-up the named fallback rather than silent pattern growth.
    """
    file = functions[fn].get("file") or ""
    lines = _lines(root, file) if root is not None else []
    if not lines:
        return ("ambiguous", f"the source of {file or fn} cannot be read", 0)
    code = _code_only(lines, 1, len(lines))
    start = functions[fn].get("line") or 1
    end = _function_end(code, start)
    if end is None:
        return ("ambiguous", f"the end of {_two(fn)} cannot be bounded past line {start}", 0)
    if not isinstance(call_line, int) or call_line < start or call_line > end:
        return ("ambiguous", f"the call at line {call_line} is outside {_two(fn)}'s lines {start}-{end}", 0)
    blocks = _catch_blocks(code, call_line, end)
    if blocks is None:
        return ("ambiguous", f"a catch in {_two(fn)} has no block the reader can bound", 0)
    if not blocks:
        return ("clean", "no catch in region", 0)
    hits = [_catch_end(code, s, e, blocks) for (s, e) in blocks]
    if not all(h is not None for h in hits):
        bad = next(s for (s, _e), h in zip(blocks, hits) if h is None)
        return ("swallow", f"the catch at line {bad} neither rethrows nor closes", len(blocks))
    labels = [f"{'rethrow' if kind == 'throw' else 'close'} at line {line}" for kind, line in hits]
    noun = "catch" if len(blocks) == 1 else "catches"
    return ("clean", f"{len(blocks)} {noun} ({'; '.join(labels)})", len(blocks))


def _call_line(functions: dict, caller: str, target: str) -> int | None:
    """The first line of ``caller`` that calls ``target``: the region a throwable crosses starts there."""
    lines = [c.get("line") for c in functions[caller].get("calls", [])
             if target in (c.get("targets") or []) and isinstance(c.get("line"), int)]
    return min(lines) if lines else None


def _callers_of(functions: dict, target: str) -> list[str]:
    """Every in-tree function calling ``target``, in one order."""
    return sorted(n for n in functions
                  if any(target in (c.get("targets") or []) for c in functions[n].get("calls", [])))


def _rows_no_swallow(functions: dict, fn: str, call_line: int | None) -> tuple[str, str]:
    """The no-swallow reading of ``fn``'s caller region from the extractor's rows.

    Returns ``(verdict, detail)``. ``"clean"``/``"swallow"`` decide from facts; ``"abstain"`` leaves the
    H2/H3 text rule to decide exactly as today. The region runs from the entry call to the function's end
    (the rows' ``end``, mirroring the text rule's), and the rows must be COMPLETE for it: every handler in
    the region typed and resolved, every throw in the region's try and handler spans kinded ``new``/``param``
    with its type known, no call or lock acquisition inside a region try (an unkinded potential throw), and
    no throw escaping the region opaquely. Anything the rows' vocabulary does not cover — an unparsed
    handler, an ``other`` throw, a fault leaving a handler as a new construction, a rethrow caught by a
    nested handler — abstains: the fallback decides, and no record is made.
    """
    g = functions.get(fn) or {}
    if "tries" not in g or "throw_lines" not in g:
        return ("abstain", "no row data")
    end = g.get("end")
    if not isinstance(call_line, int) or not isinstance(end, int):
        return ("abstain", "the region cannot be bounded from facts")
    tries = g.get("tries") or []
    for tr in tries:
        if not isinstance(tr, dict) or not isinstance(tr.get("line"), int) \
                or not isinstance(tr.get("end"), int):
            return ("abstain", "an unparsed try")
    handlers = []       # (try, handler) with the handler's line in the region
    for tr in tries:
        if tr["line"] > end:
            continue                    # the whole statement is past the region
        for h in tr.get("catches") or []:
            if not isinstance(h, dict) or not isinstance(h.get("line"), int) \
                    or not isinstance(h.get("end"), int):
                return ("abstain", "an unparsed handler")
            if call_line <= h["line"] <= end:
                handlers.append((tr, h))
    for _tr, h in handlers:
        if h.get("resolved") is not True or not h.get("type"):
            return ("abstain", f"the catch at line {h['line']} has no resolved caught type")
    region_tries = [tr for tr in tries if tr["line"] <= end and tr["end"] >= call_line]
    inits = {}          # (line, class) -> constructions in a region try: the ones throws throw
    for c in g.get("calls", []):
        if c.get("status") == "arg" or not isinstance(c.get("line"), int):
            continue
        if not (call_line <= c["line"] <= end):
            continue
        hit = next((tr for tr in region_tries if tr["line"] <= c["line"] <= tr["end"]), None)
        if hit is None:
            continue
        text = c.get("text") or ""
        if text.startswith("new "):
            # a construction: its short name (assembled <init> rows carry no targets to read)
            cls = text[4:].split("(")[0].split("<")[0].strip().rsplit(".", 1)[-1]
            if cls:
                key = (c["line"], cls)
                inits[key] = inits.get(key, 0) + 1
                continue                # matched against the try's new-throws below, or abstained
        return ("abstain", f"the try at line {hit['line']} holds a call the rows do not kind")
    for a in g.get("acquires", []):
        if not isinstance(a.get("line"), int):
            continue
        hit = next((tr for tr in region_tries if tr["line"] <= a["line"] <= tr["end"]), None)
        if hit is not None and call_line <= a["line"] <= end:
            return ("abstain", f"the try at line {hit['line']} holds a lock acquisition the rows do not kind")
    throws = []
    for t in g.get("throw_lines") or []:
        if not isinstance(t, dict) or not isinstance(t.get("line"), int):
            return ("abstain", "an unparsed throw")
        if not (call_line <= t["line"] <= end):
            continue
        if t.get("kind") not in ("new", "param"):
            return ("abstain", f"the throw at line {t['line']} is not kinded")
        if t["kind"] == "new" and not t.get("type"):
            return ("abstain", f"the throw at line {t['line']} has no resolved type")
        throws.append(t)
    try_spans = [(tr["line"], tr["end"]) for tr in region_tries]
    handler_spans = [(h["line"], h["end"]) for _tr, h in handlers]
    for (line, cls), count in sorted(inits.items()):
        matching = [t for t in throws if t["kind"] == "new" and t["line"] == line
                    and (t["type"] or "").rsplit(".", 1)[-1] == cls
                    and any(s <= line <= e for s, e in try_spans)]
        if count != 1 or len(matching) != 1:
            return ("abstain", f"the construction at line {line} is not the try's own throw")
    for t in throws:
        if not any(s <= t["line"] <= e for s, e in try_spans + handler_spans):
            return ("abstain", f"the throw at line {t['line']} leaves the region")

    def linked(t):
        """The region handler a param rethrow belongs to, when exactly one fits its span."""
        link = t.get("handler")
        if not (isinstance(link, list) and len(link) == 2 and all(isinstance(x, int) for x in link)):
            return None
        fits = [h for _tr, h in handlers if [h["line"], h["end"]] == link]
        return fits[0] if len(fits) == 1 else None

    for t in throws:
        if t["kind"] == "param" and linked(t) is None:
            return ("abstain", f"the rethrow at line {t['line']} names no single handler")

    def nested_caught(t, tr, h):
        """A handler nested strictly inside ``h`` catches the throw first (None when unknowable).

        Same-line equality of a nested candidate's span proves neither nesting nor its absence, so it is
        opaque; the handler's own try (itself and its siblings, which never catch the handler's own throws)
        is not a nested catcher.
        """
        thrown = t["type"] if t["kind"] == "new" else linked(t)["type"]
        for tr2, h2 in handlers:
            if tr2 is tr:
                continue
            if not (h["line"] <= tr2["line"] and tr2["end"] <= h["end"]):
                continue
            if tr2["line"] <= t["line"] <= tr2["end"] and h2["type"] == thrown:
                if (tr2["line"], tr2["end"]) == (h["line"], h["end"]):
                    return None
                return True
        return False

    for t in throws:
        owners = [(tr, h) for tr, h in handlers if h["line"] <= t["line"] <= h["end"]]
        if t["kind"] == "param":
            h = linked(t)
            if not any(h2 is h for _tr2, h2 in owners):
                return ("abstain", f"the rethrow at line {t['line']} is outside its handler")
            tr = next(tr2 for tr2, h2 in handlers if h2 is h)
            caught = nested_caught(t, tr, h)
            if caught is None or caught is True:
                return ("abstain", f"the rethrow at line {t['line']} is caught by a nested handler")
        else:
            for tr, h in owners:
                caught = nested_caught(t, tr, h)
                if caught is None:
                    return ("abstain", f"the throw at line {t['line']} cannot be placed")
                if caught is False:
                    return ("abstain", f"the throw at line {t['line']} leaves the handler "
                                       "in a shape the rows do not kind")
    for t in throws:
        if not any(s <= t["line"] <= e for s, e in try_spans):
            continue                    # a handler-span throw: rethrow evidence, not an escape
        thrown = t["type"] if t["kind"] == "new" else linked(t)["type"]
        if not any(h["type"] == thrown and tr["line"] <= t["line"] <= tr["end"] for tr, h in handlers):
            return ("abstain", f"the throw at line {t['line']} is caught by no handler in the region")

    def caught_by(t, tr, h):
        """A try-span throw the handler catches: exact type match within the handler's try."""
        thrown = t["type"] if t["kind"] == "new" else linked(t)["type"]
        return thrown == h["type"] and tr["line"] <= t["line"] <= tr["end"]

    def rethrows(_tr, h):
        return any(t["kind"] == "param" and linked(t) is h for t in throws)

    def closes(_tr, h):
        return any(isinstance(c.get("line"), int) and h["line"] <= c["line"] <= h["end"]
                   and isinstance(c.get("method"), str) and _CLOSE.search(c["method"] + "(")
                   for c in g.get("calls", []))

    for tr, h in handlers:
        caught = [t for t in throws if caught_by(t, tr, h)]
        if caught and not rethrows(tr, h) and not closes(tr, h):
            return ("swallow", f"the catch at line {h['line']} ({h['type']}) neither rethrows nor closes; "
                               f"the throw at line {caught[0]['line']}")
    if not handlers:
        return ("clean", "no catch in region")
    tr0, h0 = handlers[0]
    return ("clean", f"the try at line {tr0['line']} holds no throw the catch at line {h0['line']} "
                     f"({h0['type']}) swallows")


def _rows_note(rows_verdict: str, rows_detail: str, text_verdict: str) -> str:
    """The §3.2.2 record: nothing when rows abstain or agree; the rows side when they decide apart."""
    if rows_verdict == "abstain" or rows_verdict == text_verdict:
        return ""
    return f"; rows: {rows_detail} (rows-FIX candidate: the verdict follows the text rule)"


def _pinned_hand(entry: str, functions: dict, pin, root: str | Path | None) -> tuple[str | None, str]:
    """The H2/H3 hand: ``(evidence, "")`` when the pinned dispatch shape holds, else ``(None, reason)``.

    Unavailable — no source root, or no pin, or a pin that is not a name — returns ``(None, "")``: the check
    then behaves exactly as today, with today's missing string and nothing added. Any other failure returns
    ``(None, reason)``: the pin names nothing, names a function not called ``exceptionCaught``, reaches no
    close, or a caller of the entry swallows or cannot be read — and the refusal names it, so the G5 reviewer
    reads why the pin did not carry.

    Only the entry's direct callers are read — every one of them, but nothing above them. A swallowing caller
    the rule skipped would be a path where the fault demonstrably does not leave, which the available evidence
    cannot distinguish from the path the framework takes. Above the caller the rule stops, and the stop is
    measured, not assumed: on the pinned sshd tree the frame above the caller is the in-tree NIO2 transport,
    whose ``catch (Throwable exc) { completionHandler.failed(exc, attachment); }`` hands the fault to the
    completion handler that dispatches ``exceptionCaught`` — the pinned dispatch itself, happening in-tree. A
    rule that reads higher frames with this narrow ``throw``-or-``close`` text refuses that redispatch, and
    with it the evidenced tree. Higher frames are the framework's own code by the pin's assertion, and the
    facts cannot check the framework's code — that is the pin's trust, stated in the design — so an in-tree
    application swallow above the caller passes: the disclosed residual, pinned by a test that names it.
    """
    if root is None or not isinstance(pin, str) or not pin.strip():
        return (None, "")
    if pin not in functions:
        return (None, f"the pinned dispatch {pin} names no function of this tree")
    if not pin.endswith(".exceptionCaught"):
        return (None, f"the pinned dispatch {pin} is not named exceptionCaught")
    pin_cut: list = []
    close = _close_call(pin, functions, bound=pin_cut)
    if close is None:
        listed = _past_the_bound(pin_cut)
        if listed:
            return (None, f"the pinned dispatch {pin} reaches no close within two calls: its calls are read only two "
                          f"deep, so a close past that bound is neither counted nor ruled out; the calls past it are "
                          f"{_cut_list(listed)}")
        return (None, f"the pinned dispatch {pin} reaches no close")
    callers = _callers_of(functions, entry)
    if not callers:
        return (None, "no caller of the entry is in the tree, so no caller region can show the throwable leaving")
    root = Path(root)
    frames: list[tuple[str, str, int | None, str]] = []
    catches = 0
    for fn in callers:
        cline = _call_line(functions, fn, entry)
        verdict, text, found = _no_swallow(root, functions, fn, cline)
        rows_verdict, rows_detail = _rows_no_swallow(functions, fn, cline)
        note = _rows_note(rows_verdict, rows_detail, verdict)
        if verdict == "swallow":
            return (None, f"{_two(fn)} swallows the throwable ({text})" + note)
        if verdict != "clean":
            return (None, f"{_two(fn)} cannot be read ({text})" + note)
        frames.append((fn, functions[fn].get("file") or "?", cline, text + note))
        catches += found
    shape = "H3" if catches else "H2"
    fn, file, cline, text = frames[0]
    rest = "".join(f"; {_two(f)} from {fl}:{cl} ({t}) beside it" for f, fl, cl, t in frames[1:])
    return (f"{_two(fn)} hands the throwable from {_two(entry)} on by pinned dispatch ({shape}) from "
            f"{file}:{cline} ({text}){rest}; pinned {_two(pin)} reaches close in {_two(close[1])} at line "
            f"{close[2]} ({close[3]!r})", "")


def abort_path(inputs, actors: dict, *, profile: Profile = PROFILE_PEER_KEX_RACE,
               root: str | Path | None = None) -> ObligationResult:
    """Does the fault leave the handler and close the session? The facts, not the model, answer it."""
    functions = getattr(inputs.facts, "functions", None) or {}
    entry = actors.get("entry") or ""
    callers = [n for n, g in functions.items()
               if any(entry in (c.get("targets") or []) for c in g.get("calls", []))]
    hand = None
    for n in sorted(callers):
        for c in functions[n].get("calls", []):
            text = c.get("text") or ""
            if ("exceptionCaught" in text or _CLOSE.search(text)
                    or re.search(r"\bnew \w*(?:Exception|Error)\b", text)):
                hand = (n, c.get("line"), text.strip()[:60])
                break
        if hand:
            break
    pinned, pin_refusal = (None, "")
    if not hand:
        pinned, pin_refusal = _pinned_hand(entry, functions, actors.get("dispatch"), root)
    handler = None
    package = entry.rsplit(".", 1)[0].rsplit(".", 1)[-1]
    candidates = [n for n in functions if n.endswith(".exceptionCaught")]

    # a handler in the session's own package that closes directly, before one that only hands the close on
    handler_cut: list = []
    hits = [(0 if package in n else 1, n, _close_call(n, functions, bound=handler_cut)) for n in candidates]
    hits = sorted([h for h in hits if h[2] is not None], key=lambda h: (h[0], h[1]))
    if hits:
        handler = hits[0][2]
    if hand and handler:
        return ObligationResult(
            "abort-path", True,
            f"{_two(hand[0])} hands the throwable from {_two(entry)} on at line {hand[1]} ({hand[2]!r}); "
            f"{_two(handler[0])} reaches close in {_two(handler[1])} at line {handler[2]} ({handler[3]!r})")
    if pinned and handler:
        return ObligationResult("abort-path", True, pinned)
    missing = []
    if not hand and not pinned:
        hand_missing = ("no caller of the entry hands the throwable on (no wrapping exception, exceptionCaught or "
                        "close beside the call)")
        if pin_refusal:
            hand_missing = f"{hand_missing}; pinned dispatch refused: {pin_refusal}"
        missing.append(hand_missing)
    if not handler:
        listed = _past_the_bound(handler_cut)
        missing.append("no exceptionCaught handler reaches close: the fault would be logged, not ended" if not listed
                       else "no exceptionCaught handler reaches close within two calls, so the fault would be logged, "
                            "not ended, as far as these facts read: a handler's calls are read only two deep, so a "
                            "close past that bound is neither counted nor ruled out; the calls past it are "
                            f"{_cut_list(listed)}")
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
