"""The slice proposer: ranked candidate slices for the depth stage.

A slice is "a unit of attention: one or more properties under investigation plus the modules
they involve". This module turns the static facts into ranked proposals, each saying which
properties to test, which state, which functions (``@code`` symbols) and which **writers** the
spec must reach, which modules (bundles) it spans and whether that needs a composition spec. The
agent then chooses within its budget through :func:`choose_slices`, which refuses an unexplained
skip of a higher-ranked proposal, so the judgement is recorded as data.

**Strictly static.** The analysed code is read with ``ast``, ``tokenize`` and the concurrency
layer (which compiles but never runs it). Nothing is imported or executed. History is read with
``git log`` and ``git cat-file``.

Signals, each recorded on the proposal with its source and its effect on the score:

1. **Race candidates** (``index/concurrency.py``), with their GIL verdict and any sharing question.
2. **Static bug patterns** (``index/patterns.py``, ``bug_patterns(index)``), loaded lazily; if the
   module is absent or raises, the result says "patterns unavailable" and the run continues.
3. **Census module risk** (``survey/census.py``): a weak prior only.
4. **Function-level change and fix history** from ``git log``, when the root is in a git work tree;
   otherwise the result says "no history" and nothing is guessed.
5. **Docstring and comment claims** in the involved functions: property hints, each labelled
   "a claim to test, not a fact". They are never a reason to skip a slice.

Only signals 1 and 2 create proposals. Signals 3-5 attach to proposals that exist.

**Grouping.** Signals merge into one proposal when they touch the same state item, or when a
pattern with no state names a function that a race signal's conflicting pairs or windows touch.
A race is anchored on its state item, so "the same function" applies to function-anchored
signals. When one function reads one candidate item and later writes another (a check-then-act
across items, as in ``_call`` reading ``_state`` then appending to ``_queue``), the two proposals
list each other under ``related`` but are not merged: merging along those links can chain dozens of one
client class's items into one proposal, which is not a unit of attention. For the same reason
two races are never merged merely because one function writes both items.

**Score** (fixed before calibration; do not tune these against the calibration sets)::

    contribution of one signal
        race, cross-context              3.0
        race, caller vs caller           2.5   (two user threads: a caller-caller candidate, or the
                                                caller pairs of another candidate as a second signal,
                                                with their own GIL verdict)
        race, caller read-then-write     1.5   (depends on a sharing question)
        bug pattern (any kind)           3.0
      times 0.75 (NO_INTENT) for a caller-only signal (a caller-vs-caller or caller read-then-write candidate, or
        the caller pairs of another caller-only candidate) when the class owning the item (with its project bases and subclasses; the
        module, for a global) shows no thread-safety intent: no lock taken, no lock or sync primitive held, no
        execution context started, and no thread-safety claim in its docstrings or in the proposal's hints
        (``index/patterns.py`` ``thread_safety_intent``; a claim counts, because it is a claim to test). The
        signal stays, labelled "needs sharing: <question>": two user threads race on it only if one object
        is shared between them, which the owner gives no sign of.
      times 0.25 (LOOP_NO_INTENT; split from NO_INTENT, keeping its original value) for a cross-context signal whose every non-caller context is an event loop's
        (``Context.handoff == "loop"`` or ``loop_thread``), and for the caller pairs attached to it, unless the
        caller side shows intent: a lock, sync primitive or context start in the owner's class hierarchy (a
        docstring claim elsewhere in the class does not count here), or a thread-safety claim in the docstring
        of a caller-side access's function or of the public entry of its path. Code driven by its own loop
        races the caller only if a user thread other than the loop's calls in: the same sharing question,
        labelled "needs sharing: is one <Class> object used from a thread other than its event loop's?".
        Pool, thread, callback and task contexts are never demoted.
      times 0.25 (OWNER_ONLY; NO_INTENT's value for the same reason, set without measuring) for a cross-context
        signal whose every pair needs an object used outside its owner (``Candidate.owner_only``, concurrency
        layer: the caller using a project-built object directly, or a public constructor fed by user code, against
        the object inside its owner), labelled "needs sharing: an owner's object used outside it".
      times, for a race, its GIL factor
        reachable 1.0 | unknown 0.8 | no-window 1.0 | unreachable 0.3 ("free-threaded only")
        (no-window was 0.5; an ablation surfaced an order-only true bug with no K regressing, so
        order-only races are full evidence now)
      One event loop (``Candidate.one_loop``, concurrency "One event loop"):
        when every access runs on one asyncio loop (tasks, loop callbacks, caller code reached only through
        coroutines, or any caller code of an asyncio-only package), the GIL does not apply. The proposal says
        ``gil: n/a (one event loop)``; the window verdict is judged by the asyncio rules (a suspension between the
        check and the use) and takes the same factor, with no new weight: a suspension 1.0 | unknown 0.8 | no window,
        only the order open 0.5 | no window, no suspension between check and use ("not a race on one loop") 0.3. A
        (threads no-window verdicts were lifted to 1.0 but the loop's 0.5 stays: that evidence is threads-only.)
        task-vs-task or task-vs-caller-coroutine candidate with a suspension is thus a cross-context signal at 3.0;
        its caller pairs are "two user tasks on one event loop", judged the same way; and the loop rule's sharing
        question (a thread other than the loop's) is not asked, since the caller side runs on the loop. Thread pairs,
        and caller code a user thread may call in a package that also starts threads, keep the thread rules --
        unless the item is one loop code uses and no thread context of the package reaches: then its
        synchronous caller code is judged per object as loop-side, and the proposal is one-loop like the others
        (``loop_note`` in the detail says which assumption applied).
      Project event loops (``ConcurrencyFacts.loop_candidates``, concurrency "One event loop"):
        a one-loop ORDERING candidate of a project loop (accesses of one item in two runs of the loop) is one more race
        signal on its item, with no new weight: cross-context 3.0 x BORROWED_HALF (0.5) x the same-code factor x S, as
        an asyncio one-loop candidate with no window (dropping the 0.5 was measured and cost more than it gained,
        so it stays, even though GIL no-window verdicts are now 1.0);
        never demoted (its callbacks run on the loop),
        labelled "one event loop: project loop <id> (<confidence>) ... (ordering)". The item's thread signals are
        unchanged. The proposal lists the pairs' READERS under ``readers`` (a stale read in a callback is
        the bug shape) and the loop-thread question under ``open_questions``; ``functions`` and ``writers``
        keep their meaning, plus the candidate's ``caller_steps`` in ``functions``: public functions that
        call into the loop and reach the item (``TCPServer.stop`` removing a handler the loop dispatches). A candidate
        whose every pair is such a step against a run (``caller_only``) has the same weight but is not labelled one
        event loop: "project loop <id> (<confidence>): caller code vs a loop callback; ordering if the caller runs on
        the loop's thread, the thread rules otherwise".
        (text only) A proposal with a one-loop project-loop signal says in ``why``, whichever signal
        tops it, which callbacks of which loop touch the item, what order could fail, that it needs no second thread
        and no sharing answer, and the ``\\* @loop <dotted class>`` tag that models it; each of its
        ``sharing_questions`` gets ``gates`` (the thread signals only). ``choose_slices`` accepts any skip with a
        reason, but returns ``notes`` when a skip of such a proposal cites its sharing question or "ordering only".
      Signal delivery (``ConcurrencyFacts.signal_facts["waits"]``): when the main thread blocks in an
        unbounded wait with handlers installed while a thread that may receive a handled signal is live, a race
        candidate whose pairs touch the waiting function and whose contexts include a receiving thread gets one more
        signal, with no new weight: cross-context 3.0 x BORROWED_HALF (0.5) x S, labelled "not
        confirmable, platform-dependent: ...". It never makes a proposal and does not enter the proposal id.
      times 0.5 when every conflicting pair is the same code reached from two contexts
      times, for a race, the structure factor S of its state item (see "Structure" below)
        S = sqrt( (1 + 0.3*log2(n))  *  1.5 if the writers run in two or more contexts
                                     *  1.25 if a writer reads the item before writing it
                                             (read-modify-write or check-then-act)
                                     *  1.25 if one write lacks a lock that another write holds
                                     *  0.5 if every write holds a lock and only unlocked reads
                                            conflict (``write_lockset`` set, ``common_lockset`` empty) )
        (a 0.35 configuration-state term was removed: an ablation lifted true init-value bugs with no K
        regressing. Configuration races are still labelled as stale reads.)
        n = distinct writer functions (construction excluded)

      How these weights were set. The product was fixed first and measured; the square root, the
      0.5 read-only term and the owning-class condition of configuration state were added after
      that measurement (post hoc), and the calibration was re-run on the final formula. Later
      changes were each adopted by single-term ablation under a rule fixed before running (adopt iff
      some true-hit count at a depth K improves and none regresses): removing the no-window 0.5 and the 0.35
      configuration term (each lifted true bugs, jointly more, with no K regressing); keeping
      BORROWED_HALF at the project-loop ordering site (a counterfactual showed dropping it cost more
      than it gained); keeping the intent demotion (removing it helped the top but regressed at
      depth); keeping the diversity re-rank (turning it off was worse). Removing the unreachable,
      unknown, read-only, same-code, claims-B and process-lock terms moved nothing, so they stay.

      The history terms act only on trees with git history. The H cap was measured at 1.6, 2.0,
      2.5 and none: each lost at depth on the history-bearing sets, so 1.2 stays. Sibling heat 0.2
      against 0: removal gained one true bug and regressed nothing, so SIBLING_EACH is 0 and the
      sibling signal is a hint.

      The caller-only demotion was lifted twice, 0.25 -> 0.5 -> 0.75, each time because it buried
      genuine caller-caller races far below any depth line (demotions compounding toward ~0.15),
      each adopted under the same rule with no K regressing and the top ranks unchanged on a
      flooding check. A gated single-signal-only lift buried a two-signal true bug through the
      diversity cascade and was rejected; so were a diversity first-touch cap (true hits buried
      nearly everywhere), GIL-unreachable 0.3 -> 0.5 (no K moves) and a 0.25 compound floor (no
      rank moves). Per-cluster ranking caps were rejected before measuring: MMR already spans
      subsystems at the top. The loop rule split off at 0.25 (LOOP_NO_INTENT): it reused
      NO_INTENT's original value, not its evidence.
    E = sum of the contributions sorted descending, the i-th weighted 0.5**(i-1)
        (diminishing returns: ten races on one item are not ten times the evidence)
    B = min(0.6, 0.2 * number of docstring/comment claims
              + 0.0 if a race-worded fix touched the candidate's module/package but none of its
              functions)          claims: a small additive nudge; sibling heat is a hint, weight 0
    H = min(1.2, 1 + 0.5*log10(1 + C) + 1.0*log10(1 + F))          history (1 without git)
        C = most commits touching any involved function (functions and writers)
        F = most commits with a fix-like message touching any involved function
        capped like the census prior: fix-history must never bury code that has none
    P = 1 + 0.2 * r / r_max                                          census prior (weak)
        r = highest census risk score among the proposal's modules; r_max = the top module's

    score = (E + B) * H * P, rounded to 3 places; ties broken by id

A fix-like message matches ``\\b(fix|race|deadlock|lock|hang|leak|thread|concurren)``, case
insensitive. The word-start anchor keeps "change" from counting as "hang", "prefix" as "fix" and
"trace" as "race".

**Structure.** Decided from the concurrency facts, never from names. A function's contexts are the
contexts whose call-graph closure reaches it. An item is *configuration state* when every write of
it (construction excluded) is a plain store (no container mutation, no item store) by a method of
the class that owns the item (or a function of the module that owns a global), no writer reads
it first, every writer runs only in the caller context (no thread, callback, greenlet or async-task
context reaches a writer), and no writer runs after a thread start the facts can see: a function
that starts a context neither writes the item after the start's line nor calls, after it, a
function that reaches a writer. A race on configuration state is a stale read by the started
context; the signal is labelled "configuration read race (stale read)".

      History of the intent demotion. NO_INTENT, the intent test and the label were written down before
      measuring (caller-vs-caller signals on classes documented single-threaded had filled the top ranks).
      On that formula a cross-context true bug fell from rank 2 to 16 because the caller pairs attached to
      its CROSS-CONTEXT candidate were demoted. POST HOC, after seeing that, caller pairs attached to a
      cross-context candidate are no longer demoted: there the code itself shows the item reached from two
      threads, which is the sharing the demotion doubts. NO_INTENT and the intent test are unchanged.
      The loop rule was added afterwards, when the concurrency layer's event-loop contexts turned most
      caller-only candidates of a loop-driven library into caller-vs-loop ones (272 of 305 on one tree); it
      and its caller-pair demotion were written down before measuring it (NO_INTENT reused, not re-tuned).

**Diversity.** Without it, one connection-pool slice can rank first on every tree of a project, every reader
spends a slot there, and its neighbours (the same class's other state) take more of the slots, while the bugs
that matter lie in other subsystems. The
order is therefore re-ranked greedily (maximal marginal relevance): each step places the proposal with the highest

    score' = score_raw * (1 - LAMBDA * overlap)          LAMBDA = 0.5, ties broken by id

    overlap = ( cov(state items) + cov(functions and writers) + cov(subsystems) ) / 3

where ``cov(X)`` is the fraction of the proposal's X already held by the proposals placed above it (0 when the
proposal has no X), and a *subsystem* is the innermost class, else the module, owning a state item or an involved
function. A proposal wholly covered by what is placed above it keeps half its score; one sharing only a class
keeps 5/6. LAMBDA, the three equal parts and the subsystem definition were fixed before measuring (2026-10-08), on
principle, not tuned: half is the conventional MMR balance, and the three parts are the three ways a proposal
repeats another (the same state, the same code, the same object). ``score`` is score', which the order follows;
``score_raw`` and ``rank_raw`` keep the undiversified score and place, and ``diversity`` says why a proposal moved.
Companions are unchanged: a discounted proposal that shares a function, writer or state item with one above it can
still be chosen as its companion, in its slot, without raising the track's bar ("Choosing").
``discounted_kin`` points each proposal at the kin below it whose discount it contributed to
(``{id, rank, track_rank, shared}``, rank order, KIN_CAP kept, below-screen kin first): the discount
hides below-screen kin from the ranked list, and the pointer is their discovery path.

**Tracks.** Separate ranked queues, by the evidence behind a proposal and the scale it is ranked on, not
kinds of bug (a race can be in any of them). A proposal that carries a bug-pattern signal is in the
*pattern* track; every other proposal is in the *scored* track, ranked by its score. (Before 2026-10-30
the scored track was called *race* and returned under ``proposals``, and the sequential track *init*
under ``init_proposals``; ``track_name``, ``scored_of`` and ``sequential_of`` read files saved then.)
``rank`` is the place in one ordering by score (what calibration measures);
``track_rank`` is the place within the track (both after the diversity re-rank), and ``choose_slices`` applies its bar within each track.
On a Java tree the pattern track's ``track_rank`` follows each pattern kind's screen record first and the score second
(``KIND_SCREEN``), and ``pattern_proposals`` is listed in that order; ``rank`` stays the score order.
Tracks, not slots interleaved into one list: a pattern names a concrete code shape and a score a
possibility, so their scores are not on one scale, and a fixed interleaving ratio would be a weight with
no evidence behind it. Pattern proposals are few (11 of 73 on one measured tree), so their track is always returned
whole, under its own heading, and choosing the k-th of them asks reasons only for the k-1 pattern
proposals above it, never for the scored proposals above it in the score order (otherwise choosing a pattern
proposal at rank 73-88 would cost 70+ skip reasons). Every pattern proposal is returned in full: there are no
stubs, so a choice never needs a reason for a proposal the agent was not shown.
A third track, *sequential*, holds the lifecycle-initialisation
candidates of ``index/patterns.init_candidates`` (Python, Java, Node and Go: one-thread bugs, confirmed with one actor),
returned whole under ``sequential_proposals`` in their fixed order, with
``rank`` and ``track_rank`` both their place in it and ``score`` 0. They are built apart from the ranked list, so no
scored or pattern score, order or id reads them; each is a location and a property, never a verdict.
A fourth track, *structural*, holds ``index/structure``'s
candidates: classes whose fields one method writes together, that link to themselves, or whose doc states an invariant
(Java and Python). They are returned whole under ``structural_proposals``, scored ``(E+B)*H*P*F`` like the scored
track (rule/partial/writer/caller evidence, non-invariant
docstring hints, the same history factor and weak census prior) and ordered by score, ties by the fixed order,
with each writer's callers outside the class as ``container_callers`` so the
review flags a change that adds one. Each is an Alloy model to write, never a verdict.

**Limit.** ``propose_slices(limit=N)`` returns the scored track's top N plus the whole pattern track, and the
default budget (``depth_slices`` from ``.deixon/policy.yaml`` or the policy default).

**Choosing.** ``choose_slices`` refuses unless, in each track, every proposal ranked above the lowest
chosen one of that track is chosen or skipped with a reason; own slices displace scored-track proposals
(scored-track proposals chosen plus own slices must be accounted for at the top of the scored track).
``companions`` names pairs ``[a, b]`` of proposals modelled in one spec. A pair must be *linked*: the two
share a function or writer; or they share state (an attribute or global that both proposals' functions
access, from the concurrency facts); or one is joined by the other (a function of one makes a blocking
call -- ``join``, a future's ``result``, an Event or Condition ``wait`` -- whose ``waits_on`` names a
thread, pool or callback context that runs a function of the other; the caller context does not count,
since every public function runs there); or one calls the other (a function or writer of one directly calls a
function or writer of the other, from the concurrency facts' resolved calls; recorded as ``call: ...`` in
``companion_links``). Pairs may chain (``[a, b]``, ``[a, c]``): connected pairs form
one *companion group*. Every member is chosen; only the highest-ranked member raises its track's bar.

**Budget.** One slot per chosen proposal outside any companion group, one per companion group (however
many members), one per own slice. Above ``depth_slices`` the choice is refused unless
``over_budget_reason`` is given; the reason, the slots and the rule are recorded.
The structural track spends from its own pool (``structural_depth_slices``, default 2): scores
across tracks are not commensurable, so the pools stay separate rather than ranking Alloy
against races. Companion pairs may not span the structural track and a temporal track: one
spec cannot be both Alloy and TLA+.
``depth_slices`` is the backstop; the primary gate is the eligibility threshold:
a proposal is *eligible* for depth when its post-MMR score clears ``depth_threshold``
(policy ``first_look.depth_threshold``, default 1.5), or it is the discounted kin of an
eligible proposal (one hop: the same-bug-other-place candidates MMR discounts, read before
kin narrowing, so kin past ``KIN_CAP`` clear too). Every
eligible proposal must be chosen, skipped with a reason, or screened-falsified with a
reason -- a skip below the spend line is owed-debt, recorded as such; a discounted kin
may be skipped as ``kin of <representative id>`` (validated strictly: the cited id
exists, is eligible, lists the skipped proposal as kin, and is itself accounted for).
Choosing a below-threshold proposal needs ``over_budget_reason``, unless it is a screened
survivor (surviving falsification substitutes for score). The count of modelled
slices thus adapts to the evidence instead of padding to, or stopping at, a fixed
number; spend order stays the evidence rank, and the threshold never reorders it.
Each proposal also records ``severity`` (its consequence class from its properties:
silent corruption 3, fail-stop 2, unmapped middle 2) as advisory context: it gates
nothing and orders nothing (no severity signal has been validated on development data).

**Screen.** Before depth comes a cheap falsification screen: every proposal in the top
``screen_slices`` of its track (policy ``first_look.screen_slices``, default 50) carries a screen verdict,
``survivor`` or ``falsified``, with a reason. The budgeted default scales with the track (top 10%,
floor 50); an explicit non-50 number stays literal. Depth choices must be screened survivors; a falsified
verdict with a reason counts as skipped. The cliff moves from 3 examined slices to 50: the screen is a quick
reading (a claimed race with no second writer, a pattern whose shape the code does not show), and only
survivors spend depth slots. ``screen_slices: 0`` disables the screen. The structural track screens
under its own key (``structural_screen_slices``, default all capped at 25): small-N tracks need no
fraction scaling. The bottom history quartile
(``floor`` on the proposal) carries a coverage floor: at least ``FLOOR_QUOTA`` (5) of each track's
floor-marked proposals must be screened, so unexamined code triggers looking, never skipping.

**Actions.** Every proposal carries what the person can do with it, so the full list is usable without
spending depth on all of it: ``confirm`` (check at depth), one ``fix`` per catalogue remedy of its
meta-patterns (guidance, never a verdict), and ``dismiss`` (skip with a recorded reason). A fix is
gated by the sharing questions of the signals that point at its pattern (any-of): it applies when
the finding is real, and the gate says what "real" depends on; a fix with no gate applies outright.
``status`` is ``closed`` when the person's sharing answers (``answers=``) settle every race/pattern
signal not-shared, with the grounding in ``closed_by``; anything ungated (loop orderings, patterns)
stays open. Answers never move the ranking. ``partition_closed`` moves closed proposals of a tool
result into a ``closed_by_answers`` appendix, ranks kept: the appendix is presentation only, and
``choose_slices`` reads the same proposals with the same bar.

**Views.** One proposal set, two orderings over the frozen evidence rank. The fix list
(``fix_rank``) puts actionable slices first: ``fix`` disposition by score, then the rest by
score. The eval list (``eval_rank``) puts depth-valuable slices first: by ``depth_value``,
screen and closed last. ``depth_value`` is uncertainty x stakes / cost, heuristic v0: GIL
``unknown`` and each open sharing question (capped) and the history floor raise uncertainty;
composition and writer/context counts raise cost; stakes are the evidence rank itself (top
half counts double), so the weights stay codebase-relative. ``disposition`` is ``fix`` for
top-half evidence that is ungated or settled-shared, ``screen`` for the bottom evidence
quartile per track (tracks under four proposals have no floor), ``eval`` for the rest, and
``closed`` exactly when ``status`` is. The tool's ``view`` sorts the returned lists; the bar
still reads ``rank``.

**History mapping.** Each non-merge commit's ``-U0`` hunks (post-image side) are mapped to the
innermost function containing them by parsing *that commit's* version of the file with ``ast``
(an indentation scan when it does not parse, e.g. Python 2 syntax), and keyed by qualified name.
Only names present in the current tree count. A renamed function loses its earlier history.

**Both unions before every snapshot.** Two unions widen a group's ``functions`` in the group loop,
in this order and before anything reads them: the reader union (``_reader_union``), then the
container callers (``_container_callers_for``), the first callers outside a project container's
family (the "container callers" shape, Java only). Every snapshot — modules,
``needs_composition``, claims/``B``, history ``H``, census ``P``, ``relations``, subsystems,
diversity footprints, eligibility and kin — reads the widened set; there is no post-rank union
into ``functions``. The one deliberate exception is the dud-family markers
(``survey/markers.py``): they are handed the group's functions from before the caller climb,
because a marker is about the functions that access the state and a container caller reaches the
state only through the container's own methods.
"""

from __future__ import annotations

import ast
import collections
import hashlib
import io
import json
import math
import re
import subprocess
import time
import tokenize
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import yaml

from ..catalogue import by_id as _catalogue_by_id
from ..catalogue import for_signal
from ..catalogue.reentrant import contract_question_for as _reentrant_contract_question

from ..errors import Refusal
from ..index import py2 as _py2
from ..index import init_providers as _init_providers  # noqa: F401 (registers the Java init-track provider)
from .. import progress
from ..index.python import CodeIndex, bundle_name
from ..layout import STATE, state_path, state_rel
from .policy import SCREEN_ALL

# ----------------------------------------------------------------------------- weights (fixed)

W_RACE_CROSS = 3.0
W_RACE_CALLER = 1.5
W_RACE_CALLER_PAIR = 2.5
W_PATTERN = 3.0
NO_INTENT = 0.75           # caller-only race on state whose owner shows no thread-safety intent. Fixed at 0.25
                         # before measuring, lifted to 0.5 and then 0.75 on ablation (module docstring):
                         # demotion-suppressed caller-caller scores bury genuine races.
# The loop rule keeps its own 0.25. It reuses NO_INTENT's original value, not its evidence: the
# ablation evidence is caller-caller, and loop-demoted signals stay where the original design put
# them until loop-shaped misses say otherwise.
LOOP_NO_INTENT = 0.25
# a race whose every second context is a script thread, or a pattern in a script file (started or living outside the
# package: concurrency.script_files). Fixed before measuring, at NO_INTENT's value and for the same reason: such a
# signal shows the library racing only if a user shares one object between threads
SCRIPT_THREAD = 0.25
SCRIPT_LABEL = "script thread"
# a race whose every pair needs an object used outside its owner (``Candidate.owner_only``): a
# sharing question like a script thread's; NO_INTENT's value for the same reason, set without measuring
OWNER_ONLY = 0.25
OWNER_LABEL = "needs sharing: an owner's object used outside it"
# the person's option or scope answers leave only some conflicting pairs running (deploy/effects.py)
DEPLOY_LABEL = "partly inactive under the deployment answers"
SCRIPT_CODE_LABEL = "script code (outside the package)"
NEEDS_SHARING = "needs sharing"
S_WRITERS = 0.3          # 1 + S_WRITERS*log2(writer functions)
S_CONTEXTS = 1.5         # writers in two or more contexts
S_RMW = 1.25             # read-modify-write or check-then-act on the item
S_LOCKS = 1.25           # one write lacks a lock another write holds
S_CONFIG = 1.0           # configuration state (was 0.35; an ablation lifted true init-value bugs with no K
                         # regressing, so the stale-read demotion is gone; the CONFIG_LABEL still says what the
                         # race is). Verification is the backstop.
S_READS_ONLY = 0.5       # every write is locked; only unlocked reads conflict
CONFIG_LABEL = "configuration read race (stale read)"
# one event loop (``Candidate.one_loop``): the GIL does not apply; the window is judged by the asyncio
# rules and its verdict takes the GIL verdict's factor (``GIL_FACTOR``: no new weight)
ONE_LOOP_GIL = "n/a (one event loop)"
_LOOP_WINDOW = {"reachable": "a suspension (await) inside the window",
                "unknown": "a suspension inside the window is unknown",
                "no-window": "no window (each access runs between suspensions; only the order is open)",
                "unreachable": "no window (no suspension between the check and the use: not a race on one loop)"}


def _loop_label(verdict: str) -> str:
    return f"one event loop: {_LOOP_WINDOW.get(verdict, verdict)}"


def _project_loop_label(c) -> str:
    """The label of a project event loop's ordering signal: one event loop, the order of whole
    callbacks open, and how the loop's receivers were known. A caller-vs-callback signal (every pair
    has caller code on one side) is not labelled one event loop: the caller may run on another thread."""
    if getattr(c, "caller_only", False):
        return (f"project loop {c.project_loop} ({c.confidence}): caller code vs a loop callback; ordering if the "
                f"caller runs on the loop's thread, the thread rules otherwise")
    return (f"one event loop: project loop {c.project_loop} ({c.confidence}); each callback runs whole, only the "
            f"order of whole callbacks is open (ordering)")
GIL_FACTOR = {"reachable": 1.0, "unknown": 0.8, "no-window": 1.0, "unreachable": 0.3}
# THREADS no-window verdicts are full evidence (was 0.5; an ablation surfaced an order-only true bug with no
# K regressing: an order-only race is still a race, and the screen falsifies the lookalikes). One-loop
# (asyncio-judged) no-window verdicts keep 0.5 below: on one loop only suspensions switch, the original design
# demotes no-suspension windows, and the ablation sets had no asyncio, so they say nothing about loops.
# Verification is the backstop.
ONE_LOOP_NOWINDOW = 0.5  # a one-loop window with no suspension keeps the demotion (the await race ranks
                         # above the no-suspension window; untouched by the threads evidence)
BORROWED_HALF = 0.5         # the project-loop design's borrowed factor, kept for the non-verdict reuses (project-loop
                         # ordering, fork while threads live, signal-waits rank signals). The loop site keeps it on
                         # counterfactual evidence (dropping it cost 6-13 places outside loop slices); the fork
                         # and signal sites keep it for lack of evidence to move them (status quo for nudge weights).
# concurrency "process_sharing": a pair with a process context has gil "n/a (separate processes)",
# factor 1 (GIL_FACTOR's default: no new weight). A candidate whose every pair holds a lock in common is lowered by
# BORROWED_HALF (0.5) and labelled; a lock never drops it. A fork while other threads may
# be live is one more signal on the start's candidates, at BORROWED_HALF
PROCESS_GIL = "n/a (separate processes)"
# the window sentence of ``_why`` on Java, which has no interpreter lock (its candidates' ``gil`` is "reachable")
JAVA_WINDOW = ("no interpreter lock: the Java memory model allows a switch anywhere inside the window, unless a "
               "happens-before edge orders it")
# the window sentence on Go (its candidates' ``gil`` is "reachable" too, under the Go memory model)
GO_WINDOW = ("no interpreter lock: the Go memory model allows a goroutine switch anywhere inside the window, unless "
             "a lock, a channel operation or another happens-before edge orders it")
# Node needs its own sentence, not the CPython/GIL one. Workers run on separate heaps, so a race
# needs shared memory or the main thread's loop (its candidates' ``gil`` is "reachable" too).
NODE_WINDOW = ("no interpreter lock: worker threads run on separate heaps (only SharedArrayBuffers cross them); "
               "on one event loop another task can run at a suspension (await) inside the window")
LEAN_WINDOW = ("no interpreter lock: Lean Tasks run on several OS threads, so a switch can land anywhere inside "
               "the window, unless a Task join or another happens-before edge orders it")
PROCESS_LOCK = 0.5
PROCESS_LABEL = "separate processes (GIL n/a)"
PROCESS_LOCK_LABEL = "a lock in common, maybe not one object across processes (a question)"
FORK_THREADS_LABEL = "fork while other threads may be live (a fact, never a verdict)"
# concurrency ``signal_facts["waits"]``: the main thread parked in an unbounded wait while a handler is
# installed and a thread that may receive a handled signal is live. A rank signal only, on a race candidate whose pairs
# touch the waiting function and whose contexts include a receiving thread: BORROWED_HALF (0.5), labelled; never a
# proposal by itself (it does not join the proposal id), never a verdict
SIGNAL_LABEL = ("not confirmable, platform-dependent: on Linux a kill(2) signal is in practice delivered to the main "
                "thread unless it blocks it; FreeBSD/macOS may pick another thread")
SAME_CODE_FACTOR = 0.5
# diversity (module docstring, "Diversity"): score' = score * (1 - LAMBDA * overlap),
# overlap in [0, 1] against the proposals already placed. Fixed before measuring, on principle: a proposal wholly
# covered by what is placed above it is worth half a fresh one
DIVERSITY_LAMBDA = 0.5
# discounted-kin pointers per proposal (module docstring, "Diversity"). The discount hides
# below-screen kin from the ranked list; each proposal points at the kin below it (rank order).
# 8: on one measured tree 30 of 78 proposals have kin, p90 5, and only 4 lists reach the cap
# (recheck if the proposer changes shape); the cap drops above-screen kin first
KIN_CAP = 8
DECAY = 0.5
CLAIM_EACH, CLAIM_CAP = 0.2, 0.6
HIST_CHANGES, HIST_FIXES = 0.5, 1.0
# history is a weak multiplier, capped like the census prior, because absence of
# fix-history must never bury code; and the bottom history quartile carries a screening quota (FLOOR_QUOTA
# per track), because unexamined code must trigger looking, never skipping
HIST_CAP = 1.2
FLOOR_QUOTA = 5
CENSUS_PRIOR = 0.2
# Structural-track evidence weights: same
# (E+B)*H*P*F shape as the scored track, times the fence factor (F=0.25/1). Rule weights stack with DECAY like race evidence; partial
# writers are the documented reason to look, so they pay best after the rules themselves.
STRUCT_PARENT_LINK, STRUCT_COWRITE, STRUCT_INVARIANT_DOC = 2.0, 2.0, 1.0
STRUCT_PARTIAL_EACH, STRUCT_PARTIAL_CAP = 0.5, 1.0
STRUCT_WRITER_EACH, STRUCT_WRITER_CAP = 0.25, 0.5
STRUCT_CALLERS = 0.5
STRUCT_FENCED = 0.25       # a fenced shape scores quarter (below threshold for typical evidence)
STRUCTURAL_SCREEN_CAP = 25          # "all" screens at most this many structural proposals

FIX_MESSAGE = re.compile(r"\b(fix|race|deadlock|lock|hang|leak|thread|concurren)", re.I)
# sibling promotion: the race-worded subset of fix-like messages (FIX_MESSAGE minus fix|leak, whose
# shape is unknown). A race-worded fix promotes scored-track candidates in the fix's module/package that do
# not involve the fixed function; any other fix leaves them alone.
RACE_MESSAGE = re.compile(r"\b(race|deadlock|lock|hang|thread|concurren)", re.I)
# 0.2 -> 0.0. 0.2 was adopted on sets without history, where heat is always zero; measured on history-bearing
# sets, removal gained one true bug at @50 with no K regressing on any set. The signal is still recorded, as a hint.
SIBLING_EACH = 0.0
SIBLING_LABEL = "sibling of a race fix"
CLAIM = re.compile(r"\b(thread-?safe|threadsafe|exactly once|at most once|at least once|never|always|blocks|"
                   r"blocking|until|empt(?:y|ies)|atomic(?:ally)?|guarantee[sd]?)\b", re.I)
CLAIM_LABEL = "a claim to test, not a fact"
MAX_CLAIMS = 12
# stated thread-safety contracts (Java JCIP, Go doc phrases) feed the same two paths as Python
# docstring claims: every contract hints+scores (thread-relevance), only a positive one saves from the
# NO_INTENT demotion. Unknown kinds are hint-only: an unrecognized claim never suppresses scrutiny.
_CONTRACT_POLARITY = {"ThreadSafe": True, "Immutable": True, "GuardedBy": True, "NotThreadSafe": False,
                      "concurrent-safe": True, "exclusive-use": False}
_CONTRACT_SOURCE = {"ThreadSafe": "annotation", "Immutable": "annotation", "GuardedBy": "annotation",
                    "NotThreadSafe": "annotation", "concurrent-safe": "doc-contract",
                    "exclusive-use": "doc-contract"}


def contract_polarity(kind: str) -> bool:
    """A positive contract (thought about threads: saves from demotion) or not (hint-only)."""
    return _CONTRACT_POLARITY.get(kind, False)


def contract_text(c: dict) -> str:
    """The quotable text of a normalized contract row (guard values and doc phrases verbatim)."""
    kind, target = c.get("kind", ""), c.get("target", "")
    if c.get("phrase"):
        return f'doc of {target}: "{c["phrase"]}"'
    if c.get("value"):
        return f'@{kind}({c["value"]}) on {target}'
    if kind in _CONTRACT_SOURCE and _CONTRACT_SOURCE[kind] == "annotation":
        return f'@{kind} on {target}'
    return f'{kind} on {target}' if kind else target


def contract_claims(contracts: list[dict], involved, states) -> list[dict]:
    """Claim-dicts for contracts on an involved function (method/func) or a proposal state (field), in
    ``_Sources.claims`` shape, deduped by (target, kind, value, phrase). Class/type contracts are not fed
    here: they surface through ``_Intent.of`` (as Python class-docstring intent does), not as hints."""
    funcs, states = set(involved or ()), set(states or ())
    out, seen = [], set()
    for c in contracts or []:
        if not isinstance(c, dict):
            continue
        key = (c.get("target"), c.get("kind"), c.get("value") or "", c.get("phrase") or "")
        on, target = c.get("on"), c.get("target")
        if key in seen or not target or not ((on in ("method", "func") and target in funcs) or
                                             (on == "field" and target in states)):
            continue
        seen.add(key)
        text = contract_text(c)
        where = f'{c.get("file") or "?"}:{c.get("line") or 0}'
        out.append({"function": target, "where": where, "kind": _CONTRACT_SOURCE.get(c.get("kind"), "contract"),
                    **_clipped(text, CLAIM_CHARS), "label": CLAIM_LABEL})
    return out


def _contract_why(c: dict) -> str:
    """The demotion-save text for a positive contract, in the shape of the docstring-claim text."""
    kind = _CONTRACT_SOURCE.get(c.get("kind"), "contract")
    art = "an" if kind[0] in "aeiou" else "a"
    return f'{art} {kind} of {c.get("target")} claims: "{_clip(contract_text(c), 120)}" ({CLAIM_LABEL})'
# the race and pattern signals a proposal shows, strongest first, plus the first of any kind past the cap; one
# more signal counts the rest. The score reads them all. A large Java library's lock-order cycles can put over
# 20,000 signals on one proposal, where typical trees have a handful.
MAX_EVIDENCE = 20

PATTERN_PROPERTY = {
    "wait-without-predicate-loop": "eventual progress",
    "late-binding-closure-in-loop": "exactly-once",
    "create-without-cleanup": "orphaned reference",
    "lock-order-cycle": "deadlock freedom",
    "split-critical-section": "lost update",                 # Java only
    "partial-update-on-throw": "lost update",                # Java only
    "dynamic-lock-order": "deadlock freedom",                # Java only
    "argument-reread": "lost update",                        # Java only
    "stale-install": "lost update",                          # Java only
    "wait-cycle": "deadlock freedom",                        # Java only
    "double-close": "panic freedom",                          # Go only
    "send-on-closed": "panic freedom",                        # Go only
    "waitgroup-add-after-go": "eventual progress",            # Go only
    "once-reentrant": "deadlock freedom",                     # Go only
    "callback-under-lock": "deadlock freedom",
    "join-own-thread": "deadlock freedom",
    "process-global-state": "mutual exclusion",
    "blocking-under-lock": "deadlock freedom",
    "stop-without-join": "mutual exclusion",
    "sync-lock-across-await": "deadlock freedom",
    "thread-local-across-await": "mutual exclusion",
    "conditional-store-unconditional-read": "defined before use",
    "restore-skipped-on-error": "orphaned reference",
    "db-read-modify-write": "lost update",                   # Python (Django) only
    "reentrant-protocol-mutates-shared-resource": "exactly-once",  # Python/Java/Go/Node
}
_ADDS = {"append", "appendleft", "extend", "extendleft", "insert", "add", "put", "put_nowait", "setdefault",
         "update", "item"}
_DROPS = {"clear", "pop", "popleft", "popitem", "remove", "discard", "get_nowait", "attribute", "global"}


class SliceChoiceRefused(Refusal):
    """A slice choice that leaves a higher-ranked proposal unexplained, or names unknown proposals."""


# ----------------------------------------------------------------------------- public data

@dataclass
class Signal:
    kind: str            # race | pattern | init | history | census | claim | sibling | more (a count)
    source: str          # where it came from (tool and item)
    detail: str
    effect: str          # "+3.0", "x1.42", "hint"
    contribution: float  # additive evidence (race, pattern, claim) or a multiplier (history, census)
    label: str = ""      # e.g. "free-threaded only", "a claim to test, not a fact"


@dataclass
class SliceProposal:
    id: str
    rank: int
    score: float
    why: str
    properties: list[str]
    state: list[str]
    functions: list[str]
    writers: dict[str, list[str]]
    contexts: list[str]
    modules: list[str]
    needs_composition: bool
    sharing_questions: list[dict]
    gil: str
    signals: list[Signal]
    hints: list[dict] = field(default_factory=list)
    related: list[dict] = field(default_factory=list)   # proposals linked by a check-then-act window
    related_dropped: list[dict] = field(default_factory=list)  # check-then-act links with no proposal on
    # the other side: {state, how}. Informational only: unlike related, no entry resolves to a proposal id
    score_breakdown: str = ""
    meta_patterns: list[str] = field(default_factory=list)   # catalogue ids the signals point to
    actions: list[dict] = field(default_factory=list)   # confirm / fix (gated) / dismiss (docstring, "Actions")
    status: str = "open"                                # or "closed": every signal gated by answered-no questions
    closed_by: list[dict] = field(default_factory=list)   # the grounding answers ({id, question}) when closed
    depth_value: float = 0.0                            # heuristic v0: what a depth check would settle (docstring)
    disposition: str = ""                               # fix | screen | eval | closed; assigned in the rank pass
    fix_rank: int = 0                                   # position in the fix ordering (actionability first)
    eval_rank: int = 0                                   # position in the eval ordering (depth-value first)
    structure: dict = field(default_factory=dict)   # state -> writers, contexts, rmw, locks, configuration, S
    track: str = "scored"       # "pattern" when any signal is a bug pattern, "sequential" for init candidates, else "scored" ("Tracks")
    track_rank: int = 0         # rank within the track; the choice's bar applies within each track
    # what ``choose_slices`` needs to check a companion link (module docstring, "Choosing"): ``accesses``, the
    # state items the involved functions access (construction excluded); ``runs_in``, the non-caller contexts
    # that reach them; ``waits``, their blocking calls that wait on a known context ({function, line, call,
    # op, waits_on})
    relations: dict = field(default_factory=dict)
    # diversity (module docstring, "Diversity"): ``score`` is the score after the overlap discount, the one the
    # order follows; ``score_raw`` the score before it, and ``rank_raw`` the place in the order by ``score_raw``;
    # ``subsystems`` the owners (innermost class, else module) of the state items and involved functions;
    # ``diversity`` says why the proposal moved, or "" when it did not
    score_raw: float = 0.0
    rank_raw: int = 0
    subsystems: list[str] = field(default_factory=list)
    diversity: str = ""
    # discounted kin (module docstring, "Diversity"): the proposals placed below this one whose
    # discount this proposal contributed to -- {id, rank, shared: {state, functions, subsystems}} in
    # rank order, capped at KIN_CAP. The discount hides below-screen kin from the ranked list; the
    # pointer lets a reader viewing this proposal find them (and choose them as companions, one slot)
    discounted_kin: list[dict] = field(default_factory=list)
    # silence counter (0.8.0 D2): the kin ids the KIN_CAP narrowing dropped, in rank order. The
    # counter is len(kin_dropped_ids) -- one source of truth, no separate int -- and a "more" signal
    # beside it names the counts for readers of signals
    kin_dropped_ids: list[str] = field(default_factory=list)
    # project event loops (module docstring, "Project event loops") and the reader union
    # (``_reader_union``): ``readers``, per state item, the verified read-side functions of the
    # member race candidates' recorded accesses plus the surviving loop candidates' ``c.readers``
    # (which join ``functions`` too, before the snapshots are computed); a stale read in a callback
    # is the bug, so the spec must reach them; ``open_questions``, the loop-thread question each such
    # signal leaves open. Empty on a proposal with no race or loop member
    readers: dict = field(default_factory=dict)
    open_questions: list[str] = field(default_factory=list)
    # project containers: per function of a container class's family
    # whose state the proposal names, its first callers outside the family. They join ``functions`` in the group
    # loop, before the rank pass, so every snapshot reads them (the markers excepted: module docstring)
    container_callers: dict = field(default_factory=dict)
    # per container caller, the receivers it calls the container
    # through, as written (``openStatements``, a local ``list``): which instance each caller uses, as a label only
    container_holders: dict = field(default_factory=dict)
    # coverage floor: in the bottom history quartile (no history, or no spread, marks nothing)
    floor: bool = False
    # depth eligibility (module docstring, "Budget"): ``eligible`` when the post-MMR score
    # clears the depth threshold, or the proposal is the discounted kin of an eligible one (one
    # hop over the pre-narrowing kin list); ``eligible_why`` cites the score or the
    # representative. ``severity`` is the advisory consequence class (gates nothing, orders nothing).
    severity: int = 0
    severity_why: str = ""
    eligible: bool = False
    eligible_why: str = ""
    # dud-family markers (survey/markers.py): DEAD-SETTER / SETUP-ONLY / OVER-MERGED /
    # ROLE-CONFINED, with screener assists; ``demotion`` cites the score factor applied.
    markers: list[str] = field(default_factory=list)
    screen_assist: list[str] = field(default_factory=list)
    demotion: str = ""
    cycle_pairs: list = field(default_factory=list)  # lock-order cycle pairs: [(A, B, rev_fn|None, rev_line|None)]
    # survey/refutations.py: the code identity of everything the proposal involves, and, when an
    # earlier screen falsified it, that verdict with whether the code is unchanged. Annotation only: nothing reads
    # ``settled`` to rank, order or bar. ``settled`` is left out of the dict when empty
    code_hash: str = ""
    settled: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        if not d["settled"]:
            del d["settled"]
        if not d["related_dropped"]:
            del d["related_dropped"]
        return d


def _has_pattern(p) -> bool:
    return any(s.kind == "pattern" for s in p.signals)


# on a Java tree the pattern track is ordered by each kind's screen record, then by score. A kind's prior is
# (survived + 1) / (screened + 2) over recorded screen verdicts; a kind with none takes the pooled scored-track
# survival (375 / 1345). No Python screen record exists, so a Python tree keeps the score order. The table was
# measured on one codebase; runs on other codebases are the evidence for changing it.
KIND_SCREEN = {"java": {"partial-update-on-throw": (31, 45), "lock-order-cycle": (25, 231),
                        "split-critical-section": (1, 24)},
               "go": {}}      # no Go screen record yet; kinds keep score order until Go screen verdicts exist
KIND_BASE = {"java": (375, 1345), "go": (0, 0)}


def _pattern_kinds(p) -> set[str]:
    return {s.source.split()[1] for s in p.signals
            if s.kind == "pattern" and s.source.startswith("bug_patterns") and len(s.source.split()) > 1}


def _order_pattern_track(out: list, language: str) -> None:
    """On a language with a screen record, the pattern track's ``track_rank`` by kind prior, then ``rank``."""
    if language not in KIND_SCREEN:
        return
    pats = [p for p in out if p.track == PATTERN]
    for i, p in enumerate(sorted(pats, key=lambda p: (-_kind_prior(p, language), p.rank)), 1):
        p.track_rank = i


def _kind_prior(p, language: str) -> float:
    table, (bs, bn) = KIND_SCREEN.get(language, {}), KIND_BASE.get(language, (0, 0))
    base = bs / bn if bn else 0.0
    return max(((table[k][0] + 1) / (table[k][1] + 2) if k in table else base for k in _pattern_kinds(p)),
               default=base)


# The track names ("Tracks"); a file saved before 2026-10-30 says "race" and "init"
SCORED, PATTERN, SEQUENTIAL, STRUCTURAL = "scored", "pattern", "sequential", "structural"
OLD_TRACKS = {"race": SCORED, "init": SEQUENTIAL}


def track_name(t: str | None) -> str:
    """A track as named today: an old name mapped, a missing one the scored track."""
    return OLD_TRACKS.get(t, t) if t else SCORED


def scored_of(d: dict) -> list:
    """The scored track of a ``propose_slices`` dict, saved before or after the rename."""
    return list(d.get("scored_proposals", d.get("proposals")) or [])


def sequential_of(d: dict) -> list:
    """The sequential track of a ``propose_slices`` dict, saved before or after the rename."""
    return list(d.get("sequential_proposals", d.get("init_proposals")) or [])


class Proposals(list):
    """The ranked proposals, plus what each signal source could contribute on this run.

    Three tracks (module docstring, "Tracks"): ``to_dict`` returns the scored track under ``scored_proposals``,
    the pattern track, whole and in full, under ``pattern_proposals``, and the sequential track under
    ``sequential_proposals``; ``budget`` is the default number of slices
    to choose (``depth_slices``) and how slots are counted."""

    def __init__(self, items=(), sources: dict | None = None, notes: list[str] | None = None,
                 total: int | None = None, budget: dict | None = None, track_totals: dict | None = None,
                 init: list | None = None, structural: list | None = None):
        super().__init__(items)
        self.init = list(init or [])                      # the sequential track, apart from the ranked list
        self.structural = list(structural or [])          # the structural track, apart from it too
        self.sources = sources or {}
        self.notes = notes or []
        self.total = len(self) if total is None else total
        self.budget = budget or {}
        self.track_totals = track_totals or {t: sum(1 for p in self if getattr(p, "track", SCORED) == t)
                                             for t in (SCORED, PATTERN)}

    def to_dict(self, limit: int | None = None) -> dict:
        scored = [p for p in self if getattr(p, "track", SCORED) != PATTERN]
        pattern = sorted((p for p in self if getattr(p, "track", SCORED) == PATTERN),
                         key=lambda p: getattr(p, "track_rank", 0))       # a Java track is not in score order
        if limit is not None:
            scored = scored[:limit]
        return {"sources": self.sources, "notes": self.notes, "total": self.total,
                "budget": self.budget,
                "tracks": {SCORED: {"shown": len(scored), "total": self.track_totals.get(SCORED, len(scored))},
                           PATTERN: {"shown": len(pattern), "total": self.track_totals.get(PATTERN, len(pattern))},
                           SEQUENTIAL: {"shown": len(self.init), "total": len(self.init)},
                           STRUCTURAL: {"shown": len(self.structural), "total": len(self.structural)},
                           "rule": "choose_slices applies its bar within each track (track_rank); the pattern, "
                                   "sequential and structural tracks are always returned whole"},
                "scored_proposals": [p.to_dict() for p in scored],
                "pattern_proposals": [p.to_dict() for p in pattern],
                "sequential_proposals": [p.to_dict() for p in self.init],
                "structural_proposals": [p.to_dict() for p in self.structural],
                "weights": weights()}


# Depth-value weights, heuristic v0: they order the eval list only, never the score; tuned against
# measured depth outcomes later. Uncertainty raisers / cost raisers / fixability read
# straight off the proposal; stakes are the evidence rank itself (codebase-relative, no absolute weights).
_DV_GIL_UNKNOWN = 1.0
_DV_OPEN_Q = 0.5
_DV_OPEN_Q_CAP = 1.5
_DV_FLOOR = 0.5
_DV_COST_COMP = 1.0
_DV_COST_EACH = 0.1

# Eligibility for depth (module docstring, "Budget"): a proposal is eligible when its post-MMR
# score clears DEPTH_THRESHOLD, or it is the discounted kin of an eligible proposal (one hop over
# the pre-narrowing kin list). The
# threshold was fixed in advance on development operating points (minimum true-hit scores of 1.64 and
# 2.08 on two sets, rounded down to 1.5): it sits between typical caller-only maxima and cross-context
# minima, so single-threaded-quiet trees model ~nothing while demoted-but-supported caller pairs
# can still clear it. The policy's depth_threshold overrides the default.
DEPTH_THRESHOLD = 1.5

# Consequence class by race property / pattern kind (module docstring, "Budget"). Recorded
# per proposal as ADVISORY context (fix-list display, user judgement, later tuning): it gates
# nothing and orders nothing, because no severity signal validated on development data (the
# metas S=3 band anti-predicts, property splits are underpowered at 16 hits, exact-score ties
# forbid tiebreak changes). Control-systems consequence rationale: silent corruption outranks
# fail-stop outranks slow degradation; a hang stops the system without corrupting it.
SEVERITY = {"lost update": 3, "deadlock freedom": 3, "mutual exclusion": 2,
            "orphaned reference": 2, "ordering": 2}
SEVERITY_DEFAULT = 2          # pattern-track properties and anything unmapped: middle


def _severity_of(properties: list[str]) -> tuple[int, str]:
    """The proposal's consequence class: the max over its properties (module docstring, "Budget")."""
    if not properties or all(p not in SEVERITY for p in properties):
        return SEVERITY_DEFAULT, "unmapped: middle"
    sev, _, _, prop = max((SEVERITY.get(p, SEVERITY_DEFAULT), p in SEVERITY, -i, p)
                          for i, p in enumerate(properties))
    return sev, prop


def _assign_disposition(out: list, answers, owner_of: dict) -> None:
    """Per-proposal ``depth_value``, ``disposition``, ``fix_rank`` and ``eval_rank`` (module docstring,
    "Views"): advisory orderings over the frozen evidence rank. ``answers`` is ``.get(owner)`` like
    ``propose_slices`` takes (None leaves every gate open); ``owner_of`` maps question id to owner."""
    totals: dict[str, int] = {}
    for p in out:
        totals[p.track] = totals.get(p.track, 0) + 1

    def _ans(qid: str):
        o = owner_of.get(qid, "")
        return answers.get(o) if answers is not None and o else None

    for p in out:
        total = totals[p.track]
        top_half = 2 * p.track_rank <= total + 1
        floored = total >= 4 and 4 * p.track_rank > 3 * total
        u = 0.0
        if p.gil == "unknown":
            u += _DV_GIL_UNKNOWN
        n_open, any_yes = 0, False
        for q in p.sharing_questions:
            a = _ans(q["id"])
            if a is not None and a.get("shared") is True:
                any_yes = True
            elif a is None or a.get("shared") is not False:
                n_open += 1
        u += min(_DV_OPEN_Q_CAP, _DV_OPEN_Q * n_open)
        if p.floor:
            u += _DV_FLOOR
        n = sum(len(v) for v in p.writers.values()) + len(p.contexts)
        cost = 1.0 + (_DV_COST_COMP if p.needs_composition else 0.0) + _DV_COST_EACH * n
        p.depth_value = round(u * (2.0 if top_half else 1.0) / cost, 3)
        if p.status == "closed":
            p.disposition = "closed"
        elif floored:
            p.disposition = "screen"
        elif top_half and (not p.sharing_questions or any_yes):
            p.disposition = "fix"
        else:
            p.disposition = "eval"
    for i, p in enumerate(sorted(out, key=lambda p: (p.disposition != "fix", -p.score)), 1):
        p.fix_rank = i
    for i, p in enumerate(sorted(out, key=lambda p: (
            p.disposition in ("screen", "closed"),
            -p.depth_value if p.disposition not in ("screen", "closed") else 0.0, -p.score)), 1):
        p.eval_rank = i


def _assign_eligibility(out: list, threshold: float) -> None:
    """Per-proposal severity + depth eligibility (module docstring, "Budget").

    Runs after MMR, before kin selection: eligibility reads the post-MMR score and the full
    (pre-narrowing) kin list, since MMR discounts the full list. The kin exemption is one hop: a
    below-threshold proposal is eligible when an eligible representative lists it in
    ``discounted_kin`` (the same-bug-other-place candidates MMR discounts, which is why kin
    pointers exist; boundary true hits can clear this way)."""
    for p in out:
        p.severity, p.severity_why = _severity_of(p.properties)
        if p.score >= threshold:
            p.eligible, p.eligible_why = True, f"score {p.score} >= {threshold}"
    by_id = {p.id: p for p in out}
    reps = {p.id for p in out if p.eligible}     # snapshot: the exemption is one hop, not transitive
    for p in out:
        if p.id not in reps:
            continue
        for kin in p.discounted_kin or []:
            q = by_id.get(kin.get("id"))
            if q is not None and not q.eligible:
                q.eligible = True
                q.eligible_why = f"kin of {p.id} (score {p.score} >= {threshold})"


def partition_closed(d: dict) -> dict:
    """Move status-closed proposals of an MCP output dict into a ``closed_by_answers`` appendix (module
    docstring, "Actions"): ranks and ids are kept, so the appendix is presentation only and ``choose_slices``
    reads the same proposals. Nothing is added when nothing is closed, so the result keeps its bytes.
    Returns ``d``."""
    closed = []
    tracks = d.get("tracks") or {}
    for key, t in (("scored_proposals", SCORED), ("pattern_proposals", PATTERN)):
        moved = [p for p in d.get(key) or [] if p.get("status") == "closed"]
        d[key] = [p for p in d.get(key) or [] if p.get("status") != "closed"]
        closed.extend(moved)
        td = tracks.get(t)
        if isinstance(td, dict) and moved:
            td["shown"] = len(d[key])
            td["closed"] = len(moved)
    if closed:
        d["closed_by_answers"] = closed
    return d


def weights() -> dict:
    return {"race_cross_context": W_RACE_CROSS, "race_caller_vs_caller": W_RACE_CALLER_PAIR,
            "race_caller_read_then_write": W_RACE_CALLER,
            "structure": {"S": "sqrt(product of the terms)",
                          "writers": f"1 + {S_WRITERS}*log2(n writer functions)", "contexts": S_CONTEXTS,
                          "read_modify_write": S_RMW, "inconsistent_write_locks": S_LOCKS,
                          "only_unlocked_reads_conflict": S_READS_ONLY, "configuration": S_CONFIG},
            "pattern": W_PATTERN, "no_thread_safety_intent": NO_INTENT,
            "no_thread_safety_intent_loop": LOOP_NO_INTENT,
            "gil_factor": GIL_FACTOR, "same_code_factor": SAME_CODE_FACTOR,
            "decay": DECAY, "claim_each": CLAIM_EACH, "claim_cap": CLAIM_CAP, "sibling_each": SIBLING_EACH,
            "one_loop_nowindow": ONE_LOOP_NOWINDOW,
            "history": f"min({HIST_CAP}, 1 + {HIST_CHANGES}*log10(1+C) + {HIST_FIXES}*log10(1+F))",
            "census_prior": f"1 + {CENSUS_PRIOR}*r/r_max",
            "diversity": {"lambda": DIVERSITY_LAMBDA,
                          "score": "score_raw * (1 - lambda * overlap), greedy over the proposals placed above",
                          "overlap": "mean of the covered fractions of state items, functions and writers, and "
                                     "subsystems (innermost class, else module)"}}


# ----------------------------------------------------------------------------- git history

def _git(root: Path, *args: str, timeout: int = 300) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout,
                           errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _function_ranges(source: str) -> list[tuple[int, int, str]]:
    """(start, end, qualified-name-within-file) of every def, innermost resolvable by range."""
    return _function_ranges_parsed(source)[0]


def _function_ranges_parsed(source: str) -> tuple[list[tuple[int, int, str]], bool]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        # Python 2 syntax in an old commit: the line-preserving rewrite (index/py2.py) keeps every def's lines
        p2 = _py2.parse(source)
        if p2 is None:
            return _indent_ranges(source), False
        tree = p2.tree
    out: list[tuple[int, int, str]] = []

    def walk(nodes, prefix):
        for n in nodes:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = prefix + n.name
                start = min([d.lineno for d in n.decorator_list] + [n.lineno])
                out.append((start, n.end_lineno or n.lineno, q))
                walk(n.body, q + ".")
            elif isinstance(n, ast.ClassDef):
                walk(n.body, prefix + n.name + ".")
            elif hasattr(n, "body") and isinstance(getattr(n, "body"), list):
                walk(n.body, prefix)
                for extra in ("orelse", "finalbody", "handlers"):
                    walk(getattr(n, extra, []) or [], prefix)
    walk(tree.body, "")
    return out, True


_DEF_LINE = re.compile(r"^(\s*)(?:async\s+)?(def|class)\s+(\w+)")


def _indent_ranges(source: str) -> list[tuple[int, int, str]]:
    """Fallback for files ``ast`` cannot parse (Python 2 syntax in old commits): defs by indentation."""
    lines = source.splitlines()
    out, stack = [], []          # stack of (indent, kind, name, start)

    def close(upto_indent, end):
        while stack and stack[-1][0] >= upto_indent:
            ind, kind, name, start = stack.pop()
            if kind == "def":
                out.append((start, end, ".".join([s[2] for s in stack] + [name])))
    last = 0
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        ind = len(line) - len(line.lstrip())
        close(ind, last)
        m = _DEF_LINE.match(line)
        if m:
            stack.append((ind, m.group(2), m.group(3), i))
        last = i
    close(-1, last)
    return out


def _innermost(ranges, line: int) -> str | None:
    best = None
    for a, b, q in ranges:
        if a <= line <= b and (best is None or a >= best[0]):
            best = (a, b, q)
    return best[2] if best else None


def _hunk_functions(ranges, start: int, count: int) -> set[str]:
    """Functions a hunk touches: its lines, or for a pure insertion/deletion (count 0) the point after
    line ``start`` (the function containing both ``start`` and ``start+1``, else the one containing ``start``)."""
    if count > 0:
        return {q for ln in range(start, start + count) if (q := _innermost(ranges, ln))}
    both = [r for r in ranges if r[0] <= start and start + 1 <= r[1]]
    if both:
        return {max(both, key=lambda r: r[0])[2]}
    q = _innermost(ranges, start)
    return {q} if q else set()


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_hunks(diff: str, side: str = "new") -> dict[str, list[tuple[int, int]]]:
    """file -> [(start, count)] for one side of a ``-U0`` diff."""
    out: dict[str, list[tuple[int, int]]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("--- "):
            old = line[4:].strip()
            if side == "old":
                path = old[2:] if old.startswith("a/") else None
        elif line.startswith("+++ "):
            new = line[4:].strip()
            if side == "new":
                path = new[2:] if new.startswith("b/") else None
        elif line.startswith("@@") and path:
            m = _HUNK.match(line)
            if not m:
                continue
            if side == "new":
                s, c = int(m.group(3)), int(m.group(4) if m.group(4) is not None else 1)
            else:
                s, c = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            out.setdefault(path, []).append((s, c))
    return out


class _Blobs:
    """``git cat-file --batch``: one process for every historical file version."""

    def __init__(self, root: Path):
        self.p = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE)

    def get(self, spec: str) -> str | None:
        self.p.stdin.write((spec + "\n").encode())
        self.p.stdin.flush()
        header = self.p.stdout.readline().decode().split()
        if len(header) < 3 or header[1] != "blob":
            return None
        data = self.p.stdout.read(int(header[2]))
        self.p.stdout.read(1)
        return data.decode("utf-8", "replace")

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()


@dataclass
class History:
    status: str                                   # "history from N commits" | "no history: ..."
    commits: dict[str, int] = field(default_factory=dict)   # function -> commits touching it
    fixes: dict[str, int] = field(default_factory=dict)     # function -> fix-like commits touching it
    scanned: int = 0
    unparsed_versions: int = 0
    race_fixes: dict[str, int] = field(default_factory=dict)      # scope -> race-worded fixes touching it
    race_fixes_fn: dict[str, int] = field(default_factory=dict)   # function -> race-worded fixes touching it
    scopes: dict[str, list] = field(default_factory=dict)         # function -> [module] + [package?]

    @property
    def available(self) -> bool:
        return not self.status.startswith("no history")


def function_history(index: CodeIndex, git_root: str | Path | None = None) -> History:
    """Per current-tree function: commits touching it and commits whose message is fix-like."""
    root = Path(git_root or index.root)
    if (_git(root, "rev-parse", "--is-inside-work-tree") or "").strip() != "true":
        return History("no history: not a git work tree")
    if (_git(root, "rev-parse", "--is-shallow-repository") or "").strip() == "true":
        note = " (shallow clone: truncated)"
    else:
        note = ""
    # blobless partial clones pass both checks above,
    # then the log -p walk below fetches every blob lazily (hours). Refuse up
    # front instead; the ranking runs without the history signal.
    partial = (_git(root, "config", "extensions.partialClone") or "").strip()
    if not partial:
        partial = (_git(root, "config", "--get-regexp", r"^remote\..*\.partialclonefilter$") or "").strip()
    if partial:
        return History("no history: partial clone (blob filter); history would fetch every blob lazily")
    prefix = (_git(root, "rev-parse", "--show-prefix") or "").strip()
    lang = getattr(index, "language", "python")
    java = lang == "java"     # Java files, method ranges by java_ranges
    go = lang == "go"         # Go files, func ranges by go_ranges, dir-qualified joins (below)
    node = lang == "node"     # JS/TS files, func ranges by node_ranges (tree-sitter on text)
    pats = ["*.java"] if java else ["*.go"] if go else \
        ["*.js", "*.mjs", "*.cjs", "*.ts", "*.mts", "*.cts", "*.jsx", "*.tsx"] if node else ["*.py"]
    out = _git(root, "log", "--no-merges", "--no-renames", "--relative", "-p", "-U0", "--no-color",
               "--no-ext-diff", "--format=%x1e%H%x1f%B%x1f", "--", *pats, timeout=900)
    if out is None:
        return History("no history: git log failed")
    dotted = dict(index.dotted) if (java or go or node) else \
        {s.file: s.name for s in index.symbols.values() if s.kind == "module"}
    current = {s.name for s in index.symbols.values() if s.kind in ("function", "method")}
    h = History("")
    for s in index.symbols.values():
        if s.kind in ("function", "method"):
            mod = index.module_of_file(s.file)
            if mod:
                pkg = mod.rpartition(".")[0]
                h.scopes[s.name] = [mod] + ([pkg] if pkg else [])
    blobs = _Blobs(root)
    try:
        for rec in out.split("\x1e"):
            if not rec.strip():
                continue
            parts = rec.split("\x1f", 2)
            if len(parts) < 3:
                continue
            sha, msg, diff = parts[0].strip(), parts[1], parts[2]
            h.scanned += 1
            fix = bool(FIX_MESSAGE.search(msg))
            race = bool(RACE_MESSAGE.search(msg))
            touched: set[str] = set()
            for path, hunks in parse_hunks(diff, "new").items():
                mod = dotted.get(path)
                if mod is None:
                    continue
                src = blobs.get(f"{sha}:{prefix}{path}")
                if src is None:
                    continue
                if java:
                    from ..index.java_ranges import java_ranges
                    ranges, parsed = java_ranges(src, mod.rsplit(".", 1)[-1]), True
                elif go:
                    from ..index.go_ranges import go_ranges
                    ranges, parsed = go_ranges(src), True
                elif node:
                    from ..index.node_ranges import node_ranges
                    ext = "." + path.rsplit(".", 1)[-1] if "." in path else ".js"
                    ranges, parsed = node_ranges(src, ext), True
                else:
                    ranges, parsed = _function_ranges_parsed(src)
                h.unparsed_versions += not parsed
                for s, c in hunks:
                    for q in _hunk_functions(ranges, s, c):
                        if go:
                            # the extractor's q spelling: dir-qualified, root files bare
                            dq = path.rsplit("/", 1)[0].replace("/", ".") if "/" in path else ""
                            name = f"{dq}.{q}" if dq else q
                        else:
                            name = f"{mod}.{q}"
                        if name in current:
                            touched.add(name)
            for q in touched:
                h.commits[q] = h.commits.get(q, 0) + 1
                if fix:
                    h.fixes[q] = h.fixes.get(q, 0) + 1
                if race:
                    h.race_fixes_fn[q] = h.race_fixes_fn.get(q, 0) + 1
                    for scope in h.scopes.get(q, ()):
                        h.race_fixes[scope] = h.race_fixes.get(scope, 0) + 1
    finally:
        blobs.close()
    h.status = f"history from {h.scanned} non-merge commits{note}"
    return h


def history_factor(h: History | None, funcs) -> tuple[float, int, int]:
    if h is None or not h.available:
        return 1.0, 0, 0
    c = max((h.commits.get(f, 0) for f in funcs), default=0)
    fx = max((h.fixes.get(f, 0) for f in funcs), default=0)
    raw = 1 + HIST_CHANGES * math.log10(1 + c) + HIST_FIXES * math.log10(1 + fx)
    return min(HIST_CAP, raw), c, fx


def sibling_heat(h: History | None, funcs) -> tuple[int, list[str]]:
    """Race-fix commits in the functions' scopes (sibling promotion): how many race-worded fixes touched
    the same module or package, and which scopes fired. Zero when history is unavailable, when any involved
    function was itself race-fixed (the fixed function keeps its H; the heat is for its unfixed siblings), or
    when no scope fired. Recall-direction only: callers add B for heat and change nothing without it."""
    if h is None or not h.available:
        return 0, []
    if any(h.race_fixes_fn.get(f, 0) > 0 for f in funcs):
        return 0, []
    fired = sorted({s for f in funcs for s in h.scopes.get(f, []) if h.race_fixes.get(s, 0) > 0})
    return sum(h.race_fixes[s] for s in fired), fired


def _mark_floor(out: list, hs: list[float], available: bool) -> None:
    """Mark the bottom history quartile (the coverage floor). No history, or no spread in H, marks
    nothing: a quartile needs a distribution. Ties at the cut mark together, so at least a quarter."""
    if not available or not out:
        return
    lo, hi = min(hs), max(hs)
    if lo == hi:
        return
    cut = sorted(hs)[len(hs) // 4]
    for p, h in zip(out, hs):
        p.floor = h <= cut


# ----------------------------------------------------------------------------- docstring claims

class _Sources:
    def __init__(self, index: CodeIndex):
        self.index = index
        self.files: dict[str, tuple[dict, dict]] = {}

    def _file(self, rel: str):
        if rel not in self.files:
            docs: dict[int, str] = {}
            comments: dict[int, str] = {}
            try:
                text = self.index.source_text(rel)      # the Python 2 rewrite (same lines) for a py2 file
            except OSError:
                text = ""
            try:
                for n in ast.walk(ast.parse(text)):
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        d = ast.get_docstring(n)
                        if d:
                            docs[n.lineno] = d
            except (SyntaxError, ValueError):
                pass
            try:
                for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                    if tok.type == tokenize.COMMENT:
                        comments[tok.start[0]] = tok.string.lstrip("#").strip()
            except (tokenize.TokenError, IndentationError, SyntaxError):
                pass
            self.files[rel] = (docs, comments)
        return self.files[rel]

    def claims(self, func: str) -> list[dict]:
        sym = self.index.symbols.get(func)
        if sym is None:
            return []
        docs, comments = self._file(sym.file)
        out = []
        for line, d in docs.items():
            if sym.start <= line <= sym.end and _innermost_def_line(docs, sym, line):
                for sent in re.split(r"(?<=[.!?])\s+|\n\s*\n", d):
                    sent = " ".join(sent.split())
                    if sent and CLAIM.search(sent):
                        out.append({"function": func, "where": f"{sym.file}:{line}", "kind": "docstring",
                                    **_clipped(sent, CLAIM_CHARS), "label": CLAIM_LABEL})
                break
        for line in sorted(comments):
            if sym.start <= line <= sym.end and CLAIM.search(comments[line]):
                out.append({"function": func, "where": f"{sym.file}:{line}", "kind": "comment",
                            **_clipped(comments[line], CLAIM_CHARS), "label": CLAIM_LABEL})
        return out


CLAIM_CHARS = 240


def _clip(text: str, n: int) -> str:
    """``text`` whole when it fits in ``n`` characters, else cut at the last word boundary before ``n`` and
    ended with "…" (never cut mid-word)."""
    if len(text) <= n:
        return text
    cut = text[:n]
    if not text[n].isspace():
        sp = cut.rfind(" ")
        if sp > n // 2:
            cut = cut[:sp]
    return cut.rstrip() + "…"


def _clipped(text: str, n: int) -> dict:
    """A claim's ``text`` (clipped by ``_clip``) and, when clipped, the ``full`` text."""
    short = _clip(text, n)
    return {"text": short} if short == text else {"text": short, "full": text}


def _innermost_def_line(docs, sym, line) -> bool:
    """The docstring belongs to the symbol itself: the def line is the symbol's first def line."""
    return line == min(ln for ln in docs if sym.start <= ln <= sym.end)


# ----------------------------------------------------------------------------- the proposer

class _UF:
    def __init__(self):
        self.p: dict = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def _short(q: str, keep: int = 2) -> str:
    return ".".join(q.split(".")[-keep:])


def _window_states(w) -> tuple[str, str, str]:
    """(rw of first, state of first, state of second) from a Window's text."""
    f = w.first.split(" ")
    s = w.second.split(" ")
    return (f[0], f[1] if len(f) > 1 else "", s[1] if len(s) > 1 else "")


def _kept_pairs(c) -> list:
    """A candidate's kept sharing-gated pairs (0.8.0 W2-04): the escaped and script kept samples.
    [] on every path that builds no kept sample (the readers treat them as rank signals only)."""
    return list(getattr(c, "escaped_pairs", None) or []) + list(getattr(c, "script_pairs", None) or [])


def _race_property(c) -> list[str]:
    props = []
    accs = c.accesses
    ww = any(p[0].rw == "write" and p[1].rw == "write" for p in list(c.pairs) + _kept_pairs(c))
    rmw = any(_window_states(w)[0] == "read" and _window_states(w)[1] == c.state == _window_states(w)[2]
              and w.second.startswith("write") for w in c.windows) or c.kind in ("caller-read-then-write", "caller-caller")
    if ww or rmw:
        props.append("lost update")
    adds = {a.context for a in accs if a.rw == "write" and a.via in _ADDS}
    drops = {a.context for a in accs if a.rw == "write" and a.via in _DROPS}
    if adds and drops and (len(adds | drops) > 1):
        props.append("orphaned reference")
    cross = any(_window_states(w)[0] == "read" and _window_states(w)[1] != _window_states(w)[2]
                and c.state in (_window_states(w)[1], _window_states(w)[2]) for w in c.windows)
    if cross or not props:
        props.append("mutual exclusion")
    return props


_ITEM_WRITES = {"item"}
_CONTAINER_WRITES = (_ADDS | _DROPS | {"rotate", "sort", "reverse", "difference_update", "intersection_update",
                                       "symmetric_difference_update"}) - {"attribute", "global"}
_START = re.compile(r"^(?P<file>.+?):(?P<line>\d+) \((?P<via>.*) in (?P<fn>[^\s()]+)\)$")


def _is_caller_pair(c) -> bool:
    """A race between two user threads in the caller context, as the concurrency facts report it (a flag,
    a kind, or contexts ``["caller", "caller"]``). Absent: the old behaviour."""
    if getattr(c, "caller_caller", False) or getattr(c, "caller_vs_caller", False):
        return True
    if c.kind in ("caller-vs-caller", "caller-caller", "caller-pair"):
        return True
    return list(getattr(c, "contexts", []) or []) == ["caller", "caller"]


class _Structure:
    """Per state item: writer functions, the contexts they run in, read-modify-write, lock consistency of
    the writes, and whether the item is configuration state (module docstring, "Structure")."""

    def __init__(self, facts):
        self.facts = facts
        self.fns: dict = facts.functions or {}
        self.accs: dict[str, list[tuple[str, dict]]] = {}
        for q, d in self.fns.items():
            # objects shared with a started thread are listed apart from the attribute accesses
            for a in d.get("accesses", []) + d.get("start_shared", []) + d.get("process_shared", []):   # and process-shared ones
                self.accs.setdefault(a["state"], []).append((q, a))
        self._reach: dict[str, set[str]] = {}       # before _function_contexts: its fallback walks the calls
        self.ctx_of = self._function_contexts()
        self.starts: dict[str, list[int]] = {}     # function -> lines where it starts a non-caller context
        for ctx in facts.contexts:
            if ctx.kind == "caller":
                continue
            for ev in ctx.evidence:
                m = _START.match(ev)
                if m:
                    self.starts.setdefault(m.group("fn"), []).append(int(m.group("line")))
        self.cache: dict[str, dict] = {}

    def _edges(self, q) -> set[str]:
        return {t for c in self.fns.get(q, {}).get("calls", []) for t in c.get("targets", []) if t in self.fns}

    def reach(self, q: str) -> set[str]:
        if q not in self._reach:
            seen, work = {q}, [q]
            while work:
                for g in self._edges(work.pop()):
                    if g not in seen:
                        seen.add(g)
                        work.append(g)
            self._reach[q] = seen
        return self._reach[q]

    def _function_contexts(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        eng = getattr(self.facts, "_engine", None)
        closures = getattr(eng, "closures", None)
        derived = (getattr(self.facts, "_derived", None) or {}).get("function_contexts")
        if eng is None and derived:                # facts loaded from the dxfacts contract
            return {q: set(cids) for q, cids in derived.items()}
        if isinstance(closures, dict) and closures:
            for cid, val in closures.items():
                entry = val[0] if isinstance(val, tuple) else val
                for q in entry:
                    out.setdefault(q, set()).add(cid)
            return out
        for ctx in self.facts.contexts:            # from the reported facts: entries and resolved calls
            for e in ctx.entries:
                for q in self.reach(e) if e in self.fns else ():
                    out.setdefault(q, set()).add(ctx.id)
        return out

    def of(self, state: str, cand=None) -> dict:
        if state in self.cache:
            return self.cache[state]
        accs = self.accs.get(state, [])
        writes = [(q, a) for q, a in accs if a["rw"] == "write" and a["via"] != "construction"]
        writers = sorted({q for q, _ in writes})
        ctxs = sorted(set().union(*(self.ctx_of.get(q, set()) for q in writers)) if writers else set())
        rmw = False
        for q in writers:
            mine = [a for qq, a in accs if qq == q]
            for w in (a for a in mine if a["rw"] == "write" and a["via"] != "construction"):
                plain = w["via"] not in _ITEM_WRITES and w["via"] not in _CONTAINER_WRITES
                if any(r["rw"] == "read" and (r["line"] < w["line"] or (r["line"] == w["line"] and plain))
                       for r in mine):
                    rmw = True
        # lock consistency of the writes: the candidate's accesses carry per-context locksets
        held = []
        if cand is not None:
            held = [set(a.locks) for a in cand.accesses if a.rw == "write" and a.via != "construction"]
        if not held:
            held = [set(a.get("locks_with_entry", a.get("locks", []))) for _, a in writes]
        union = set().union(*held) if held else set()
        inconsistent = any(any(lk not in h for h in held) for lk in union)
        config = bool(writes) and not rmw and self._configuration(writes, writers)
        wl = list(getattr(cand, "write_lockset", None) or []) if cand is not None else []
        reads_only = bool(wl) and not list(getattr(cand, "common_lockset", None) or [])
        n = len(writers)
        s = (1 + S_WRITERS * math.log2(n)) if n > 1 else 1.0
        if len(ctxs) > 1:
            s *= S_CONTEXTS
        if rmw:
            s *= S_RMW
        if inconsistent:
            s *= S_LOCKS
        if reads_only:
            s *= S_READS_ONLY
        if config:
            s *= S_CONFIG
        s = math.sqrt(s)
        out = {"writers": n, "only_unlocked_reads_conflict": reads_only, "write_lockset": wl, "writer_contexts": ctxs, "read_modify_write": rmw,
               "inconsistent_write_locks": inconsistent, "configuration": config, "factor": round(s, 4)}
        self.cache[state] = out
        return out

    def _configuration(self, writes, writers) -> bool:
        for q, a in writes:
            if q.rsplit(".", 1)[0] != a["state"].rsplit(".", 1)[0]:
                return False                          # written from outside the owning class or module
            if self.ctx_of.get(q, set()) - {"caller"}:
                return False                          # a thread, callback, greenlet or task writes it
            if a["via"] in _ITEM_WRITES or a["via"] in _CONTAINER_WRITES:
                return False                          # a container update, not a setting
        wset = set(writers)
        for f, lines in self.starts.items():
            first = min(lines)
            if any(q == f and a["line"] > first for q, a in writes):
                return False                          # written after the start, by the starter itself
            for c in self.fns.get(f, {}).get("calls", []):
                if c.get("line", 0) > first and any(t in self.fns and self.reach(t) & wset
                                                    for t in c.get("targets", [])):
                    return False                      # the starter calls a writer after the start
        return True


class _Intent:
    """Thread-safety intent of the owner of a state item (module docstring, "Score"; the test itself is
    ``index/patterns.py`` ``thread_safety_intent``), plus thread-safety claims in the hints of the functions
    involved. Unavailable (nothing demoted, and the result says so) when the facts carry no analysis."""

    def __init__(self, facts, src: "_Sources", writers_of: dict):
        self.src, self.writers_of = src, writers_of
        self.eng = getattr(facts, "_engine", None)
        self.table: dict | None = None
        derived = getattr(facts, "_derived", None) or {}
        self._contracts = list(derived.get("contracts") or [])      # stated contracts (Java/Go)
        if self.eng is None and derived.get("intent") is not None:
            # facts loaded from the dxfacts contract carry the intent table, the class hierarchy and the
            # docstring claims the engine would have read
            from ..index.patterns import claims_thread_safety
            self.table, self._d, self._claims = derived["intent"], derived, claims_thread_safety
            self.status = f"thread-safety intent read for {len(self.table)} classes and modules"
            return
        if self.eng is None:
            self.status = "thread-safety intent unavailable: the facts carry no analysis; caller-only races not demoted"
            return
        try:
            from ..index.patterns import claims_thread_safety, intent_of, thread_safety_intent
            self.table = thread_safety_intent(self.eng)
            self._of, self._claims = intent_of, claims_thread_safety
            self.status = f"thread-safety intent read for {len(self.table)} classes and modules"
        except Exception as exc:          # absent or failing: say so, demote nothing
            self.table = None
            self.status = (f"thread-safety intent unavailable: {type(exc).__name__}: {exc}; caller-only races "
                           f"not demoted")

    @property
    def available(self) -> bool:
        return self.table is not None

    @staticmethod
    def owner(state: str) -> str:
        return state.rsplit(".", 1)[0]

    def of(self, state: str, funcs) -> str:
        """Why the owner of ``state`` shows thread-safety intent, or "" (also "" when unavailable)."""
        if self.table is None:
            return ""
        why = self._intent_of(self.owner(state))
        if why:
            return why
        for c in sorted(self._contracts, key=lambda c: (c.get("target", ""), c.get("kind", ""))):
            if not contract_polarity(c.get("kind", "")):    # only a positive contract saves
                continue
            on, target = c.get("on"), c.get("target")
            if (on in ("class", "type") and target == self.owner(state)) or target == state or \
                    (on in ("method", "func") and target in set(funcs or ())):
                return _contract_why(c)
        for f in sorted(set(funcs) | set(self.writers_of.get(state, ()))):
            for cl in self.src.claims(f):
                if self._claims(cl.get("full", cl["text"])[:CLAIM_CHARS]):    # the text matched before clipping
                    return f"a {cl['kind']} of {f} claims: \"{_clip(cl.get('full', cl['text']), 120)}\" ({CLAIM_LABEL})"
        return ""

    def _intent_of(self, owner: str) -> str:
        if self.eng is not None:
            return self._of(self.eng.e, owner, self.table)
        if owner in self.table:                    # ``patterns.intent_of`` over the contract's hierarchy
            return self.table[owner]
        if owner in self._d["mro"]:
            for c in list(self._d["mro"][owner]) + list(self._d["subclasses"][owner]):
                if c in self.table:
                    return f"{c}: {self.table[c]}"
        return ""

    def _hierarchy(self, owner: str) -> list[str]:
        if self.eng is not None:
            e = self.eng.e
            return list(e.mro(owner)) + sorted(e.subclasses(owner)) if owner in e.classes else []
        if owner not in self._d["mro"]:
            return []
        return list(self._d["mro"][owner]) + list(self._d["subclasses"][owner])

    def structural(self, state: str) -> str:
        """A lock, sync primitive or context start in the owner's class hierarchy (a docstring claim does not
        count), or ""."""
        if self.table is None:
            return ""
        owner = self.owner(state)
        hier = [owner] + [c for c in self._hierarchy(owner) if c != owner]
        for c in hier:
            why = self.table.get(c, "")
            if why and "claims:" not in why:
                return why if c == owner else f"{c}: {why}"
        return ""

    def caller_claim(self, c) -> str:
        """A thread-safety claim in the docstring of a caller-side access's function or of the public entry of
        its path, or ""."""
        if self.table is None:
            return ""
        if self.eng is None:
            doc = self._d.get("docstring_claims", {})
            seen = set()
            for pair in list(c.pairs) + list(getattr(c, "caller_pairs", []) or []) + _kept_pairs(c):
                for a in pair:
                    if a.context != "caller":
                        continue
                    for q in [a.function] + [x.rsplit(":", 1)[0] for x in (a.path or [])[:1]]:
                        if q in seen:
                            continue
                        seen.add(q)
                        if doc.get(q):
                            return f"the docstring of {q} claims: \"{doc[q]}\" ({CLAIM_LABEL})"
            return ""
        fns = self.eng.e.fns
        seen = set()
        for pair in list(c.pairs) + list(getattr(c, "caller_pairs", []) or []) + _kept_pairs(c):
            for a in pair:
                if a.context != "caller":
                    continue
                names = [a.function] + [x.rsplit(":", 1)[0] for x in (a.path or [])[:1]]
                for q in names:
                    if q in seen or q not in fns:
                        continue
                    seen.add(q)
                    node = fns[q].node
                    if isinstance(node, ast.Lambda):
                        continue
                    claim = self._claims(ast.get_docstring(node) or "")
                    if claim:
                        return f"the docstring of {q} claims: \"{claim}\" ({CLAIM_LABEL})"
        return ""

    def loop_only(self, c, facts) -> list[str]:
        """The loop contexts of a cross-context candidate whose every non-caller context is an event loop's
        (``handoff == "loop"`` or ``loop_thread``); [] otherwise or when the facts carry no such field."""
        get = getattr(facts, "context", None)
        others = [x for x in c.contexts if x != "caller"]
        if c.kind != "cross-context" or "caller" not in c.contexts or not others or get is None:
            return []
        loops = []
        for x in others:
            ctx = get(x)
            if ctx is None or not (getattr(ctx, "handoff", "") == "loop" or getattr(ctx, "loop_thread", False)):
                return []
            loops.append(x)
        return loops

    def none_text(self, state: str) -> str:
        # Note: member details never reach proposal outputs, so contracts do not touch this text; a
        # negative class-level claim shares Python's (non-)visibility.
        return (f"{self.owner(state)} shows no thread-safety intent (no lock, sync primitive, context start or "
                f"thread-safety claim)")

    def loop_label(self, c) -> str:
        return (f"{NEEDS_SHARING}: is one {_short(self.owner(c.state), 1)} object used from a thread other than its "
                f"event loop's?")

    def sharing_label(self, c, questions: dict) -> str:
        q = questions.get(c.question) if c.question else None
        text = q.question if q is not None else f"is one {_short(self.owner(c.state), 1)} object shared by several threads?"
        return f"{NEEDS_SHARING}: {text}"


def _load_patterns(index: CodeIndex, analysis=None):
    from ..index.patterns import bug_patterns     # lazily: the module may not exist yet
    return list(bug_patterns(index, analysis))


def _mark_text_weak(out, init, structural) -> None:
    """Append the weak-facts label to every proposal on all three tracks (init included)."""
    for p in list(out) + list(init) + list(structural):
        p.why += ("\n(text-weak facts: unreviewed candidates — confirmation needs "
                  "person-exported facts)")


_DEFAULT = object()


def propose_slices(index: CodeIndex, *, root: str | Path | None = None, limit: int | None = None,
                   patterns=_DEFAULT, history_root: str | Path | None = _DEFAULT, facts=None,
                   census_risk: list[dict] | None = None, history_scope: str = "involved",
                   answers=None) -> Proposals:
    """Ranked slice proposals (module docstring: signals, grouping, score).

    ``patterns`` is a provider ``f(index) -> list[Pattern]``; by default
    ``deixon_engine.index.patterns.bug_patterns``. ``None`` means unavailable.
    ``history_root`` is the git work tree to read history from (default ``root``); ``None`` disables it.
    ``facts`` and ``census_risk`` may be passed when the caller already computed them.
    ``history_scope`` is "involved" (functions and writers: the fixed formula) or "functions" (the
    triggering functions only: a post-hoc sensitivity variant, not the default; see the calibration README).
    ``answers`` grounds proposal status: ``.get(owner) -> {shared, ...}`` (the sharing answers); a proposal
    whose every race/pattern signal is gated by questions answered not-shared is ``closed`` (grounding in
    ``closed_by``). ``None`` (default) leaves every proposal open; the ranking never reads answers.
    """
    if history_scope not in ("involved", "functions"):
        raise ValueError(f"history_scope must be 'involved' or 'functions', not {history_scope!r}")
    from ..index.concurrency import concurrency_facts
    from ..skeleton.tla import verified_writers
    from .census import attribute_writers, census

    t0 = time.perf_counter()
    root = Path(root or index.root)
    sources: dict[str, str] = {}
    notes: list[str] = []

    own_facts = facts is None              # census and patterns reuse them only when they are the defaults
    if facts is None:
        facts = concurrency_facts(index)
        progress.complete_stage("facts")
    _mark_db_rows(index, facts)
    sources["concurrency"] = (f"{len(facts.candidates)} race candidates, {len(facts.questions)} sharing questions; "
                              f"switch analysis: {facts.switch_analysis}")

    pats: list = []
    if patterns is None:
        sources["patterns"] = "patterns unavailable: no provider"
    else:
        provider = _load_patterns if patterns is _DEFAULT else patterns
        if patterns is _DEFAULT and own_facts:    # the patterns reuse the facts' analysis, not a second one
            provider = lambda ix: _load_patterns(ix, facts._engine)   # noqa: E731
        try:
            pats = list(provider(index))
            sources["patterns"] = f"{len(pats)} bug patterns"
        except Exception as exc:          # absent module, or the provider failed: say so, continue
            pats = []
            sources["patterns"] = f"patterns unavailable: {type(exc).__name__}: {exc}"
        if patterns is _DEFAULT:
            progress.complete_stage("patterns")
    if sources["patterns"].startswith("patterns unavailable"):
        notes.append(sources["patterns"])

    hroot = root if history_root is _DEFAULT else history_root
    hist = function_history(index, hroot) if hroot is not None else History("no history: disabled by the caller")
    progress.complete_stage("history")
    sources["history"] = hist.status + (f"; {hist.unparsed_versions} file versions scanned by indentation"
                                        if hist.unparsed_versions else "")
    if not hist.available:
        notes.append(hist.status)

    if census_risk is None:
        census_risk = census(index, facts=facts if own_facts else None).risk
        progress.complete_stage("census")
    risk = {r["module"]: r["score"] for r in census_risk}
    r_max = max(risk.values(), default=0) or 0
    sources["census"] = f"module risk prior over {len(risk)} modules (top score {r_max})"

    # writers of every state item, every context, construction excluded
    writers_of = verified_writers(index, {k: set(v) for k, v in attribute_writers(facts).items()})
    # the census counts the same way (subclass self-stores are not base writes)
    for q, d in (facts.functions or {}).items():       # writers of objects shared with a started thread
        for a in d.get("start_shared", []) + d.get("process_shared", []):    # shared-memory, lifecycles
            if a["rw"] == "write":
                writers_of.setdefault(a["state"], set()).add(q)
    questions = {q.id: q for q in facts.questions}
    owner_of = {q.id: q.about for q in facts.questions}

    def _answered_no(qid: str) -> bool:
        if answers is None:
            return False
        a = answers.get(owner_of.get(qid, "")) if owner_of.get(qid) else None
        return bool(a) and "shared" in a and a.get("shared") is False

    # ---- raw signals: (anchor keys, payload)
    raw: list[dict] = []
    cand_states = {c.state for c in facts.candidates}
    struct = _Structure(facts)
    src = _Sources(index)
    intent = _Intent(facts, src, writers_of)
    dep0 = getattr(facts, "deployment", None) or {}
    if intent.table and (dep0.get("scope") or {}).get("entries"):
        # thread-safety intent shown only by code the deployment does not use (e.g. an unused queue channel starting
        # a callback) is no intent of the code it runs
        from ..deploy.effects import scope_reason
        intent.table = {k: v for k, v in intent.table.items() if not scope_reason(dep0, k, None, None, module=k)}
    if not intent.available:
        notes.append(intent.status)
    sources["intent"] = intent.status
    sig_waits = list((getattr(facts, "signal_facts", None) or {}).get("waits", []))
    # the person's option and scope answers (deploy/effects.py): a candidate whose every conflicting pair needs code
    # that does not run under them is dropped, one with some such pairs is demoted by its share of live pairs; a
    # pattern in such code is dropped. Each says why in ``notes``. Nothing changes without such an answer
    dep = getattr(facts, "deployment", None) or {}
    dep_scale: dict[int, tuple[float, str]] = {}
    dep_counts = {"dropped": 0, "demoted": 0, "patterns_dropped": 0}

    def dep_skip(c, table: str) -> bool:
        eff = (dep.get(table) or {}).get(c.state) if dep else None
        if not eff:
            return False
        why = "; ".join(eff["why"][:3])
        if eff["inactive_pairs"] >= eff["pairs"]:
            notes.append(f"deployment answers: dropped the race candidate on {c.state}: every conflicting pair "
                         f"({eff['pairs']}) needs code that does not run in this deployment ({why})")
            dep_counts["dropped"] += 1
            return True
        live = (eff["pairs"] - eff["inactive_pairs"]) / eff["pairs"]
        dep_scale[id(c)] = (live, f"deployment answers: {eff['inactive_pairs']} of {eff['pairs']} conflicting pairs "
                                  f"need code that does not run ({why}): x{live:.2f}")
        dep_counts["demoted"] += 1
        return False

    def dep_funcs(c, fs: set, caller: bool = False) -> list[str]:
        """The functions a candidate's proposal leaves out under the answers: those only its conflicting pairs
        that need code which does not run reach (a pair with a side in unused scope or ruled-out code), and any in
        such code itself, as long as some function stays."""
        from ..deploy.effects import dead_reason
        pairs = list(c.caller_pairs if caller else c.pairs)
        if not caller:
            pairs += _kept_pairs(c)
        dead_p = [p for p in pairs if len(p) == 2 and any(dead_reason(dep, a.function, a.file, a.line) for a in p)]
        live = {a.function for p in pairs if p not in dead_p for a in p} | {
            a.function for a in getattr(c, "accesses", None) or () if not dead_reason(dep, a.function, a.file, a.line)}
        out = sorted(f for f in fs if dead_reason(dep, f, None, None) or (
            f not in live and any(a.function == f for p in dead_p for a in p)))
        return out if len(out) < len(fs) else []

    node_init_dropped = 0      # whole race candidates dropped as $init-only (node only)
    node_init_signals = 0      # caller-vs-caller signals dropped as $init-only (node only)
    for c in facts.candidates:
        if dep and dep_skip(c, "candidates"):
            continue
        pair = c.kind not in ("cross-context", "caller-read-then-write") and _is_caller_pair(c)
        base = W_RACE_CROSS if c.kind == "cross-context" else W_RACE_CALLER_PAIR if pair else W_RACE_CALLER
        factor = ONE_LOOP_NOWINDOW if getattr(c, "one_loop", False) and c.gil == "no-window" \
            else GIL_FACTOR.get(c.gil, 1.0)
        process = c.gil == PROCESS_GIL             # separate processes, the GIL does not apply (factor 1)
        locked = process and bool(getattr(c, "lock_question", ""))
        if locked:
            factor *= PROCESS_LOCK
        same = "every conflicting pair is the same code reached from two contexts" in c.notes
        st = struct.of(c.state, c)
        contrib = base * factor * (SAME_CODE_FACTOR if same else 1.0) * st["factor"]
        funcs = {a.function for p in list(c.pairs) + _kept_pairs(c) for a in p}
        funcs |= {w.function for w in c.windows if c.state in (_window_states(w)[1], _window_states(w)[2])}
        dep_out = dep_funcs(c, funcs) if dep else []
        if dep_out:
            funcs -= set(dep_out)
        if getattr(index, "language", "python") == "node":
            funcs = {f for f in funcs if not f.endswith(".$init")}  # module top-levels never propose
            if not funcs:
                notes.append(f"node lifecycle: dropped the race candidate on {c.state}: every function its "
                             f"conflicting pairs and windows reach is a module top-level ($init), which never proposes")
                node_init_dropped += 1
                continue                                # an $init-only candidate is unactionable
        caller_only = c.kind != "cross-context"
        why_intent = intent.of(c.state, funcs) if caller_only else ""
        demoted = caller_only and intent.available and not why_intent
        one_loop = bool(getattr(c, "one_loop", False))
        # one event loop: the caller side runs on the loop too, so the "used from a thread other than its
        # event loop's?" question does not arise
        loops = intent.loop_only(c, facts) if intent.available and not one_loop else []
        loop_why = (intent.structural(c.state) or intent.caller_claim(c)) if loops else ""
        loop_demoted = bool(loops) and not loop_why
        if demoted:
            contrib *= NO_INTENT
        elif loop_demoted:
            contrib *= LOOP_NO_INTENT
        script_only = bool(getattr(c, "script_only", False))
        if script_only:
            contrib *= SCRIPT_THREAD
        owner_only = bool(getattr(c, "owner_only", False))
        if owner_only:
            contrib *= OWNER_ONLY
        sharing = intent.sharing_label(c, questions) if demoted else intent.loop_label(c) if loop_demoted else ""
        labels = ([_loop_label(c.gil)] if one_loop else ["free-threaded only"] if c.gil == "unreachable" else []) + \
                 ([PROCESS_LABEL] + ([PROCESS_LOCK_LABEL] if locked else []) if process else []) + \
                 ([SCRIPT_LABEL] if script_only else []) + ([OWNER_LABEL] if owner_only else []) + \
                 ([CONFIG_LABEL] if st["configuration"] else []) + ([sharing] if sharing else [])
        label = "; ".join(labels)
        detail = (f"{c.kind} on {c.state}: contexts {', '.join(c.contexts)}; locks in common: "
                  f"{', '.join(c.common_lockset) or 'none'}; locks at every write: "
                  f"{', '.join(getattr(c, 'write_lockset', None) or []) or 'none'}; "
                  + (f"GIL: n/a, one event loop; window by the asyncio rules: {_LOOP_WINDOW[c.gil]} ({c.gil_note}); "
                     if one_loop else f"GIL: {c.gil} ({c.gil_note}); ")
                  + f"structure: "
                  f"{st['writers']} writer function(s) in {len(st['writer_contexts'])} context(s)"
                  + ("; read-modify-write" if st["read_modify_write"] else "")
                  + ("; one write lacks a lock another write holds" if st["inconsistent_write_locks"] else "")
                  + (f"; every write holds {', '.join(st['write_lockset'])}, only unlocked reads conflict"
                     if st["only_unlocked_reads_conflict"] else "")
                  + ("; configuration state (caller-only plain stores before any visible thread start)"
                     if st["configuration"] else "")
                  + f"; S={st['factor']:.3f}")
        if script_only:
            detail += (f"; script thread: every second context is started outside the package "
                       f"({', '.join(c.script_contexts)}): x{SCRIPT_THREAD}")
        elif getattr(c, "script_contexts", None):
            detail += f"; script threads not counted: {', '.join(c.script_contexts)}"
        if owner_only:
            detail += (f"; every pair needs an object used outside its owner ({', '.join(c.owners)}): "
                       f"x{OWNER_ONLY}")
        if getattr(c, "escaped_pairs_total", 0):
            detail += (f"; kept escaped pairs: {len(c.escaped_pairs)} of {c.escaped_pairs_total} shown "
                       f"(sharing-gated rank signal: they race only if code uses an owner's object "
                       f"outside it)")
        if getattr(c, "script_pairs_total", 0):
            detail += (f"; kept script-side pairs: {len(c.script_pairs)} of {c.script_pairs_total} shown "
                       f"(sharing-gated rank signal: script threads "
                       f"{', '.join(getattr(c, 'script_contexts', []))})")
        if process:
            detail += (f"; process sharing: {getattr(c, 'item_kind', '')} shared with {', '.join(getattr(c, 'process_contexts', []))}"
                       f", start method {', '.join(getattr(c, 'start_method', [])) or '?'}")
            if locked:
                detail += f"; every pair holds a lock in common: x{PROCESS_LOCK} and a question"
        if dep_out:
            detail += (f"; deployment answers: left out {', '.join(sorted(dep_out))}: only conflicting pairs that "
                       f"need code that does not run reach them")
        if c.question:
            detail += f"; depends on sharing question {c.question}"
        if demoted:
            detail += f"; {intent.none_text(c.state)}: x{NO_INTENT}"
        elif caller_only and why_intent:
            detail += f"; thread-safety intent: {why_intent}"
        if loop_demoted and not demoted:
            detail += (f"; every other context is an event loop's ({', '.join(loops)}) and the caller side shows no "
                       f"thread-safety intent (no lock, sync primitive or context start in "
                       f"{intent.owner(c.state)}, no claim on the caller's API): x{LOOP_NO_INTENT}")
        elif loops and not demoted:
            detail += f"; loop context(s) only, but the caller side shows thread-safety intent: {loop_why}"
        raw.append({"keys": {("state", c.state)}, "states": {c.state}, "functions": funcs,
                    "contexts": set(c.contexts), "questions": {c.question} if c.question else set(),
                    "properties": _race_property(c), "gil": c.gil, "kind": "race",
                    "code_signals": [f"race:{x}" for x in _race_property(c)],
                    "signal": Signal("race", f"concurrency_facts candidate {c.state}", detail,
                                     f"+{contrib:.2f}", round(contrib, 4), label),
                    "anchor": f"race:{c.state}", "cand": c, "structure": {c.state: st},
                    "demoted": demoted or loop_demoted, "loop": loop_demoted, "one_loop": one_loop})
        if process and getattr(c, "fork_threads", None):
            # a fork while other threads may be live; a fact and a signal on this candidate, never a verdict
            fc = W_RACE_CROSS * BORROWED_HALF * st["factor"]
            raw.append({"keys": {("state", c.state)}, "states": {c.state}, "functions": funcs,
                        "contexts": set(c.contexts), "questions": set(), "properties": ["deadlock freedom"],
                        "gil": c.gil, "kind": "race", "code_signals": [],
                        "signal": Signal("race", f"concurrency_facts fork while threads live ({c.state})",
                                         "fork while other threads may be live: a lock another thread holds at the "
                                         "fork stays held in the child; " + "; ".join(c.fork_threads[:3]),
                                         f"+{fc:.2f}", round(fc, 4), FORK_THREADS_LABEL),
                        "anchor": f"fork-threads:{c.state}", "cand": c, "structure": {c.state: st},
                        "demoted": False, "one_loop": False})
        sw = [w for w in sig_waits if w["function"] in funcs and (set(w["contexts"]) & set(c.contexts) or (
            w.get("library") and c.kind == "cross-context" and any(x.startswith("thread:") for x in c.contexts)))]
        if sw:
            # a rank signal on this candidate, never a candidate, verdict or refutation; not in the proposal id
            w0 = sw[0]
            sc = W_RACE_CROSS * BORROWED_HALF * st["factor"]
            raw.append({"keys": {("state", c.state)}, "states": {c.state}, "functions": funcs,
                        "contexts": set(c.contexts), "questions": set(), "properties": [], "gil": c.gil,
                        "kind": "race", "code_signals": [],
                        "signal": Signal("race", f"concurrency_facts signal delivery ({w0['function']})",
                                         f"the main thread waits in {w0['call']} at {w0['wait']} (no timeout) with "
                                         f"handlers for {', '.join(w0['handled'])} installed while a thread that may "
                                         f"receive them is live: " + "; ".join(w0["receivers"][:2])
                                         + f"; the handler runs only once that call returns. {w0['question']}"
                                         + (f" ({len(sw) - 1} more such wait(s) in this function)" if len(sw) > 1
                                            else ""),
                                         f"+{sc:.2f}", round(sc, 4), SIGNAL_LABEL),
                        "anchor": f"signal-wait:{c.state}", "no_id": True, "cand": c, "structure": {c.state: st},
                        "demoted": False, "one_loop": False})
        if not pair and getattr(c, "caller_caller", False) and getattr(c, "caller_pairs", None):
            # the same item also conflicts between two user threads (caller vs caller): its own signal
            cgil = getattr(c, "caller_gil", "") or c.gil
            cgil_fallback = not getattr(c, "caller_gil", "")
            cfac = ONE_LOOP_NOWINDOW if one_loop and cgil == "no-window" else GIL_FACTOR.get(cgil, 1.0)
            cc = W_RACE_CALLER_PAIR * cfac * st["factor"]
            cfuncs = {a.function for p in c.caller_pairs for a in p}
            if dep:
                cfuncs -= set(dep_funcs(c, cfuncs, caller=True))
            if getattr(index, "language", "python") == "node":
                cfuncs = {f for f in cfuncs if not f.endswith(".$init")}
                if not cfuncs:
                    notes.append(f"node lifecycle: dropped the caller-vs-caller signal on {c.state}: its caller pairs "
                                 f"reach only module top-level ($init) functions, which never propose; the candidate's "
                                 f"other signals stand")
                    node_init_signals += 1
                    continue                            # $init-only, unactionable (as above)
            # POST-HOC (after measuring): the caller pairs of a cross-context candidate are not demoted; the code itself
            # shows the item shared between two threads (module docstring, "History of the intent demotion")
            cwhy = intent.of(c.state, cfuncs)
            cdem = intent.available and (not cwhy and c.kind != "cross-context")
            if cdem:
                cc *= NO_INTENT
            elif loop_demoted:
                cc *= LOOP_NO_INTENT
            cdem_any = cdem or loop_demoted
            clabels = ([_loop_label(cgil)] if one_loop else ["free-threaded only"] if cgil == "unreachable" else []) + \
                      ([intent.loop_label(c) if loop_demoted else intent.sharing_label(c, questions)] if cdem_any else [])
            cdetail = ((f"caller-vs-caller on {c.state}: two user tasks (caller coroutines) on one event loop conflict "
                        f"with no lock in common; GIL: n/a; window by the asyncio rules: {_LOOP_WINDOW[cgil]}")
                       if one_loop else
                       (f"caller-vs-caller on {c.state}: the loop re-enters through awaits with no lock in common; "
                        f"GIL: {cgil} (node-loop windows)")
                       if getattr(index, "language", "python") == "node" else
                       (f"caller-vs-caller on {c.state}: two user threads in the caller context conflict with no lock "
                        f"in common; GIL: {cgil}")) + f"; S={st['factor']:.3f}" \
                + (f"; {intent.none_text(c.state)}: x{NO_INTENT if cdem else LOOP_NO_INTENT}" if cdem_any else
                   f"; thread-safety intent: {cwhy}" if cwhy else "")
            if cgil_fallback:
                cdetail = cdetail + (f"; no caller verdict was computed for these pairs (caller_gil missing), "
                                     f"so the score used the general verdict ({cgil})")
            raw.append({"keys": {("state", c.state)}, "states": {c.state}, "functions": cfuncs,
                        "contexts": {"caller"}, "questions": {c.question} if c.question else set(),
                        "properties": ["lost update"], "gil": cgil, "kind": "race",
                        "code_signals": ["race:lost update"],
                        "signal": Signal("race", f"concurrency_facts caller-vs-caller pairs of {c.state}",
                                         cdetail, f"+{cc:.2f}", round(cc, 4), "; ".join(clabels)),
                        "anchor": f"race-caller-pair:{c.state}", "cand": c, "structure": {c.state: st},
                        "demoted": cdem_any, "one_loop": one_loop})
    # project event loops: one-loop ORDERING signals (cross-context weight x S x same-code),
    # never demoted (the callbacks run on the loop), labelled, with their readers and the loop-thread question. They
    # only add evidence: the thread signals of the same item above are unchanged
    loop_readers: dict[str, set] = {}
    for c in getattr(facts, "loop_candidates", None) or []:
        if dep and dep_skip(c, "loop_candidates"):
            continue
        # no $init strip on this loop (the race loop only, as today): a loop candidate proposes, and its only drop
        # is the loud dep_skip above — so no silent drop exists here either way
        st = struct.of(c.state, c)
        same = "every conflicting pair is the same code reached from two contexts" in c.notes
        # BORROWED_HALF stays: a counterfactual showed dropping it gained 2-3 places inside loop
        # slices and cost 6-13 outside them
        contrib = W_RACE_CROSS * BORROWED_HALF * (SAME_CODE_FACTOR if same else 1.0) * st["factor"]
        # the caller steps (public functions that call into the loop and reach the item) are involved
        # functions: their call is the step whose order against the loop's callbacks is open
        steps = list(getattr(c, "caller_steps", None) or [])
        caller_only = bool(getattr(c, "caller_only", False))
        funcs = {a.function for p in list(c.pairs) + _kept_pairs(c) for a in p} | set(steps)
        label = _project_loop_label(c)
        detail = ((f"caller code vs project-loop callbacks on {c.state}: caller steps {', '.join(steps)}; runs "
                   f"{', '.join(c.callbacks)} of {c.project_loop} ({c.confidence}); ordering if the caller runs on the "
                   f"loop's thread, the thread rules otherwise" if caller_only else
                   f"one-loop ordering on {c.state}: runs {', '.join(c.callbacks)} of {c.project_loop} "
                   f"({c.confidence})" + (f"; caller steps {', '.join(steps)}" if steps else ""))
                  + f"; readers {', '.join(c.readers) or 'none'}; writers {', '.join(c.writers)}; "
                  + (f"GIL: {c.gil}" if caller_only else "GIL: n/a, one event loop")
                  + f"; window: {_LOOP_WINDOW[c.gil]} ({c.gil_note}); structure: "
                  f"{st['writers']} writer function(s) in {len(st['writer_contexts'])} context(s); S={st['factor']:.3f}"
                  f"; open question: {c.loop_question}")
        raw.append({"keys": {("state", c.state)}, "states": {c.state}, "functions": funcs,
                    "contexts": set(c.contexts), "questions": set(), "properties": ["ordering"], "gil": c.gil,
                    "kind": "race", "code_signals": ["context:callback"] + [f"race:{x}" for x in _race_property(c)],
                    "signal": Signal("race", f"concurrency_facts project-loop ordering {c.state}", detail,
                                     f"+{contrib:.2f}", round(contrib, 4), label),
                    "anchor": f"race-loop:{c.state}", "cand": c, "structure": {c.state: st},
                    "demoted": False, "one_loop": not caller_only, "project_loop": True,
                    "loop_desc": _loop_desc(facts, c.project_loop),
                    "readers": {c.state: list(c.readers)} if c.readers else {},
                    "open_questions": [c.loop_question] if c.loop_question else []})
        if c.readers:
            loop_readers.setdefault(c.state, set()).update(c.readers)
    scripts = set(getattr(facts, "script_files", None) or [])
    for p in pats:
        st = getattr(p, "state", None)
        states = set(st) if isinstance(st, (list, tuple, set)) else ({st} if st else set())
        fn = getattr(p, "function", "") or ""
        keys = {("state", s) for s in states} or {("function", fn)}
        prop = getattr(p, "property", None) or PATTERN_PROPERTY.get(getattr(p, "kind", ""), "deadlock freedom")
        ev = getattr(p, "evidence", "")
        ev = "; ".join(map(str, ev)) if isinstance(ev, (list, tuple)) else str(ev)
        where = f"{getattr(p, 'file', '')}:{getattr(p, 'line', '')}"
        if dep:
            from ..deploy.effects import dead_reason
            dead = dead_reason(dep, fn or None, getattr(p, "file", None), getattr(p, "line", None))
            if dead:
                notes.append(f"deployment answers: dropped the {p.kind} pattern in {fn} at {where}: the code does not "
                             f"run in this deployment ({dead})")
                dep_counts["patterns_dropped"] += 1
                continue
        sym = index.symbols.get(fn) if fn else None
        in_script = bool(scripts) and (getattr(p, "file", "") in scripts or (sym is not None and sym.file in scripts))
        w = W_PATTERN * (SCRIPT_THREAD if in_script else 1.0)
        pdetail = f"{p.kind} in {fn}: {ev}" + (f"; {SCRIPT_CODE_LABEL}: x{SCRIPT_THREAD}" if in_script else "")
        # a pattern may name the other functions it involves (sync-lock-across-await: the lock's other takers)
        pfuncs = ({fn} if fn else set()) | {f for f in (getattr(p, "functions", ()) or ()) if f}
        raw.append({"keys": keys, "states": states, "functions": pfuncs, "contexts": set(),
                    "questions": set(), "properties": [prop], "gil": None, "kind": "pattern",
                    "locks": tuple(getattr(p, "locks", None) or ()),
                    "pairs": tuple(getattr(p, "pairs", None) or ()),
                    "code_signals": [f"pattern:{p.kind}"],
                    "signal": Signal("pattern", f"bug_patterns {p.kind} at {where}", pdetail,      # whole, never clipped
                                     f"+{w:.2f}", w, SCRIPT_CODE_LABEL if in_script else ""),
                    "anchor": f"pattern:{p.kind}:{fn}:{','.join(sorted(states))}"})

    if dep_scale:
        for r in raw:
            sc = dep_scale.get(id(r.get("cand")))
            if sc is not None:
                s0, new = r["signal"], r["signal"].contribution * sc[0]
                r["signal"] = Signal(s0.kind, s0.source, f"{s0.detail}; {sc[1]}", f"+{new:.2f}", round(new, 4),
                                     "; ".join(x for x in (s0.label, DEPLOY_LABEL) if x))
    if dep:
        regions = len(dep.get("inactive") or ())
        unused = [e["entry"] for e in (dep.get("scope") or {}).get("entries", ()) if e["status"] == "unused"]
        sources["deployment"] = (f"{regions} code region(s) inactive under answered options"
                                 + (f"; unused scope: {', '.join(unused)}" if unused else "")
                                 + f"; {dep_counts['dropped']} race candidate(s) dropped, {dep_counts['demoted']} "
                                   f"demoted, {dep_counts['patterns_dropped']} pattern(s) dropped")
        for row in dep.get("loop_threads") or ():
            if row.get("library_contexts"):       # the contexts already follow it; say so once
                notes.append(f"deployment answers: {row['why']}")
    if node_init_dropped or node_init_signals:
        sources["node_init"] = (f"node lifecycle: {node_init_dropped} race candidate(s) dropped as $init-only, "
                                f"{node_init_signals} caller-vs-caller signal(s) dropped as $init-only")

    # the reader union and the container call graph are precomputed once, before the group loop, so
    # every snapshot downstream (modules, needs_composition, claims/B, history H, census P, relations,
    # subsystems, diversify footprints, eligibility) reads the unioned set with no rebuild pass and no
    # stale-copy risk
    checked = _reader_union(facts, index, dep, loop_readers)
    cc_ctx = _container_context(facts)

    # ---- grouping
    uf = _UF()
    for i, r in enumerate(raw):
        for k in r["keys"]:
            uf.union(("sig", i), k)
    # a pattern anchored on a function joins every race whose pairs or windows touch that function
    fn_keys = {k for r in raw for k in r["keys"] if k[0] == "function"}
    for i, r in enumerate(raw):
        if r["kind"] == "race":
            for f in r["functions"]:
                if ("function", f) in fn_keys:
                    uf.union(("sig", i), ("function", f))
    # a function that reads one candidate item and later writes another relates the two (check-then-act);
    # recorded on both proposals as ``related``, not merged (merging chains transitively through a class)
    links: set[tuple[str, str]] = set()
    for r in raw:
        c = r.get("cand")
        if c is None:
            continue
        for w in c.windows:
            rw, s1, s2 = _window_states(w)
            if rw == "read" and s1 != s2 and s1 in cand_states and s2 in cand_states:
                links.add((s1, s2))
    groups: dict = {}
    for i, r in enumerate(raw):
        groups.setdefault(uf.find(("sig", i)), []).append(r)

    out: list[SliceProposal] = []
    marker_fns: list[list] = []        # per proposal, in ``out`` order: its functions before the caller climb
    hs: list[float] = []
    for members in groups.values():
        states = sorted(set().union(*(m["states"] for m in members)))
        funcs = sorted(set().union(*(m["functions"] for m in members)))
        writers = {s: sorted(writers_of.get(s, set())) for s in states}
        involved = sorted(set(funcs) | {w for ws in writers.values() for w in ws})
        # the reader union, applied once per group before any snapshot: only a group with a race or
        # loop member contributes (the member guard that was ``if not p.structure: continue``); the
        # unioned readers replace the raw loop preset, so ``readers`` and ``functions`` cannot diverge
        # for a reader ``verified_readers`` drops (C4)
        readers: dict[str, set] = {}
        if any(m["kind"] == "race" and m.get("structure") for m in members):
            for s in states:
                new = checked.get(s)
                if new:
                    readers[s] = set(new)
            extra = {f for s in states for f in checked.get(s) or ()} - set(funcs)
            if extra:
                funcs = sorted(set(funcs) | extra)
                involved = sorted(set(funcs) | {w for ws in writers.values() for w in ws})
        # the container callers, after the reader union (the climb starts from the unioned set) and
        # before any snapshot; a group with a pattern member gains none, as the pattern track never did.
        # The markers keep the list from before this step (module docstring)
        pre_cc = list(funcs)
        cc_found, cc_holders = {}, {}
        if cc_ctx is not None and not any(m["signal"].kind == "pattern" for m in members):
            cc_found, cc_holders = _container_callers_for(funcs, states, facts, cc_ctx)
            if cc_found:
                funcs = sorted(set(funcs) | {g for v in cc_found.values() for g in v})
                involved = sorted(set(funcs) | {w for ws in writers.values() for w in ws})
        contexts = sorted(set().union(*(m["contexts"] for m in members)))
        qids = sorted(set().union(*(m["questions"] for m in members)))
        props: list[str] = []
        for m in members:
            for p in m["properties"]:
                if p not in props:
                    props.append(p)
        metas: list[str] = []                      # the catalogue's meta-patterns (catalogue/meta_patterns.yaml)
        meta_qs: dict[str, set] = {}             # meta id -> question ids of the members pointing at it
        for m in members:
            for s in m.get("code_signals", []):
                for mid in for_signal(s):
                    if mid not in metas:
                        metas.append(mid)
                    meta_qs.setdefault(mid, set()).update(m.get("questions", ()))
        mods = set()
        for f in involved:
            sym = index.symbols.get(f)
            if sym:
                mods.add(sym.file)
        for s in states:
            owner = index.symbols.get(s.rsplit(".", 1)[0])
            if owner:
                mods.add(owner.file)
        bundles = sorted({bundle_name(index.bundle_of(m)) for f in mods if (m := index.module_of_file(f))})
        modnames = {m for f in mods if (m := index.module_of_file(f))}

        sigs = [m["signal"] for m in members]
        evidence = sorted((s.contribution for s in sigs), reverse=True)
        E = sum(c * DECAY ** i for i, c in enumerate(evidence))
        claims = []
        for f in involved:
            claims += src.claims(f)
        # stated contracts on involved functions and proposal states (Java/Go; Python has none,
        # so its claim list is identical by construction). The feed self-dedups; src.claims stays verbatim.
        contracts = (getattr(facts, "_derived", None) or {}).get("contracts") or []
        claims += contract_claims(contracts, involved, states)
        n_claims = len(claims)       # the pre-clip count: B reads all, the hints clip (0.8.0 D2)
        claims = claims[:MAX_CLAIMS]
        race_only = any(m["kind"] == "race" for m in members) and not any(m["kind"] == "pattern" for m in members)
        heat, fired = sibling_heat(hist, involved if history_scope == "involved" else funcs) if race_only else (0, [])
        B = min(CLAIM_CAP, CLAIM_EACH * n_claims + SIBLING_EACH * (1 if heat else 0))
        H, hc, hf = history_factor(hist, involved if history_scope == "involved" else funcs)
        hs.append(H)
        r = max((risk.get(m, 0) for m in modnames), default=0)
        P = 1 + CENSUS_PRIOR * (r / r_max) if r_max else 1.0
        score = round((E + B) * H * P, 3)
        sigs = sorted(sigs, key=lambda s: (-s.contribution, s.source))
        if len(sigs) > MAX_EVIDENCE:
            shown = sigs[:MAX_EVIDENCE]
            shown += [next(s for s in sigs if s.kind == k) for k in dict.fromkeys(s.kind for s in sigs)
                      if k not in {s.kind for s in shown}]
            ids = {id(s) for s in shown}
            kinds = collections.Counter(s.kind for s in sigs if id(s) not in ids)
            more = ", ".join(f"{n} {k}" for k, n in sorted(kinds.items()))
            sigs = shown + [Signal("more", "propose_slices", f"{len(sigs) - len(shown)} more evidence signals not "
                                   f"shown ({more}); the score reads them all", "hint", 0.0)]
        for c in claims:
            # contract kinds name their source; the Python literal is kept verbatim.
            src_word = "docstring/comment" if c.get("kind") in ("docstring", "comment") else c.get("kind")
            sigs.append(Signal("claim", f"{src_word} of {c['function']} at {c['where']}", c["text"],
                               f"+{CLAIM_EACH:.2f}" if B else "hint", CLAIM_EACH, CLAIM_LABEL))
        if n_claims > len(claims):
            sigs.append(Signal("more", "propose_slices",
                               f"{n_claims - len(claims)} more claims not shown ({len(claims)} of {n_claims} "
                               f"as hints); B counts all {n_claims}", "hint", 0.0))
        if heat:
            room = CLAIM_EACH * n_claims < CLAIM_CAP
            sigs.append(Signal("sibling", "git log",
                               f"{heat} race-fix commit{'s' if heat != 1 else ''} in sibling scope "
                               f"{', '.join(fired)} (none touching the involved functions)",
                               f"+{SIBLING_EACH:.2f}" if room and SIBLING_EACH else "hint", SIBLING_EACH,
                               SIBLING_LABEL))
        if hist.available:
            sigs.append(Signal("history", "git log", f"most-changed involved function: {hc} commits; most "
                               f"fix-like: {hf} commits", f"x{H:.3f}", round(H, 4)))
        else:
            sigs.append(Signal("history", "git log", hist.status, "x1.000", 1.0))
        sigs.append(Signal("census", "census risk ranking", f"highest module risk {r} of top {r_max}",
                           f"x{P:.3f}", round(P, 4), "weak prior"))
        races = [m for m in members if m["kind"] == "race"]
        gils = {m["gil"] for m in races if not m.get("one_loop")}
        gil = ("reachable" if "reachable" in gils else PROCESS_GIL if PROCESS_GIL in gils
               else "unknown" if "unknown" in gils
               else "no-window" if "no-window" in gils else "free-threaded only" if gils
               else ONE_LOOP_GIL if races else "n/a")
        anchors = sorted(m["anchor"] for m in members if not m.get("no_id"))   # the signal-delivery rank signal: not the id
        pid = "sl-" + hashlib.sha1("\n".join(anchors).encode()).hexdigest()[:10]
        structure = {k: v for m in members for k, v in m.get("structure", {}).items()}
        oq = sorted({q for m in members for q in m.get("open_questions", [])})
        shown = [q for q in qids if q in questions]
        lm = _loop_member(members)
        ev = [m for m in members if m["kind"] in ("race", "pattern")]
        closed = bool(ev) and all(m.get("questions") and
                                  all(_answered_no(q) for q in m["questions"]) for m in ev)
        actions = [{"action": "confirm",
                    "detail": "Check at depth: choose this slice (choose_slices), then specify and confirm it."}]
        seen_rems: set = set()
        for mid in metas:
            gates = sorted({questions[q].question for q in meta_qs.get(mid, ()) if q in questions})
            for r in _catalogue_by_id(mid).remedies:
                if (mid, r) in seen_rems:
                    continue
                seen_rems.add((mid, r))
                actions.append({"action": "fix", "remedy": r, "from": mid,
                                "gate": gates or None,
                                "detail": "Guidance, not a verdict: applies when the finding is real"
                                          + ("; nothing gates it" if not gates else "")})
        actions.append({"action": "dismiss",
                        "detail": "Skip with a recorded reason (choose_slices skipped): "
                                  "the judgement stays as data."})
        cyc = list(dict.fromkeys(q for m in members for q in (m.get("pairs") or ())))
        contract_qs = []
        for m in members:
            if "pattern:reentrant-protocol-mutates-shared-resource" in m.get("code_signals", ()):
                for s in sorted(m.get("states", ())):
                    if s:
                        q = _reentrant_contract_question(s)
                        if q["id"] not in {x["id"] for x in contract_qs}:
                            contract_qs.append(q)
        out.append(SliceProposal(
            id=pid, rank=0, score=score, why=_why(members, states, writers, contexts, gil, shown,
                                                  runtime=getattr(facts, "runtime", ""), readers=readers),
            properties=props, state=states, functions=funcs, writers=writers, contexts=contexts,
            cycle_pairs=[list(q) for q in cyc],
            modules=bundles, needs_composition=len(bundles) > 1,
            sharing_questions=[{"id": q, "question": questions[q].question,
                                **({"gates": _loop_gates(lm)} if lm is not None else {})} for q in shown]
                              + contract_qs,
            gil=gil, signals=sigs, hints=claims, meta_patterns=metas, actions=actions,
            status="closed" if closed else "open",
            closed_by=[{"id": q, "question": questions[q].question} for q in shown] if closed else [],
            structure=structure, relations=_relations(facts, struct, involved),
            readers={k: sorted(v) for k, v in sorted(readers.items())}, open_questions=oq,
            container_callers=cc_found, container_holders=cc_holders,
            score_breakdown=(f"E={E:.3f} (evidence {', '.join(f'{c:.2f}' for c in evidence[:MAX_EVIDENCE])}"
                             + (f", and {len(evidence) - MAX_EVIDENCE} more" if len(evidence) > MAX_EVIDENCE else "")
                             + (f"; race structure S {', '.join(f'{v['factor']:.3f}' for v in structure.values())}"
                                if structure else "")
                             + f"); B={B:.2f}; "
                             f"H={H:.3f} (C={hc}, F={hf}); P={P:.3f} (r={r}, r_max={r_max}); "
                             f"score=(E+B)*H*P={score}")))
        marker_fns.append(pre_cc)
    from .markers import apply_markers
    apply_markers(out, facts, fns_of=marker_fns)
    _mark_floor(out, hs, hist.available)
    for p in out:
        p.subsystems = sorted({_owner(index, x) for x in p.state} | {_owner(index, x) for x in _involved_of(p)})
    out = diversify(out)
    seen_in: dict[str, int] = {}
    for i, p in enumerate(out, 1):
        p.rank = i
        p.track = PATTERN if _has_pattern(p) else SCORED
        seen_in[p.track] = seen_in.get(p.track, 0) + 1
        p.track_rank = seen_in[p.track]
    _order_pattern_track(out, getattr(index, "language", "python"))
    budget = _budget(root)
    _screen_reminder(notes, seen_in, budget, state_rel(root, "policy.yaml"))
    # eligibility before kin selection (0.8.0 D2): the one-hop exemption reads the full kin list,
    # as the exemption's own docstring promises (MMR discounts the full list); narrowing is presentation
    _assign_eligibility(out, budget["depth_threshold"])
    _select_kin(out, {t: _scaled_depth(budget["screen_slices"], seen_in.get(t, 0)) for t in (SCORED, PATTERN)})
    _assign_disposition(out, answers, owner_of)
    owner = {s: p for p in out for s in p.state}
    for s1, s2 in sorted(links):
        a, b = owner.get(s1), owner.get(s2)
        if a is None and b is None:
            notes.append(f"dropped the check-then-act link between {s1} and {s2}: neither state has a proposal "
                         f"(reads {s1}, then writes {s2})")
            continue
        if a is b:
            continue                  # both states sit on the one proposal: nothing dropped, nothing owed
        if a is None:
            b.related_dropped.append({"state": s1,
                                      "how": f"{s1} is read before {s2} is written; no proposal covers {s1}"})
            continue
        if b is None:
            a.related_dropped.append({"state": s2, "how": f"reads {s1}, then writes {s2}; no proposal covers {s2}"})
            continue
        for x, y, how in ((a, b, f"reads {s1}, then writes {s2}"), (b, a, f"{s1} is read before {s2} is written")):
            if not any(r["id"] == y.id and r["how"] == how for r in x.related):
                x.related.append({"id": y.id, "how": how})
    try:
        init = _init_track(index)
        sources["init"] = f"{len(init)} lifecycle-initialisation candidate(s)" if index.language == "python" \
            else f"not run: the sequential track is Python only, this index is {index.language}"
    except ImportError as e:                        # as the pattern track: the run continues without it
        init = []
        sources["init"] = f"sequential track unavailable: {type(e).__name__}: {e}"
    try:
        structural = _structural_track(index, facts, hist=hist, risk=risk, r_max=r_max,
                                       claims_of=src.claims)
        sources["structural"] = f"{len(structural)} structural candidate(s)"
        _assign_eligibility(structural, budget["depth_threshold"])
    except ImportError as e:                        # as the other tracks: the run continues without it
        structural = []
        sources["structural"] = f"structural track unavailable: {type(e).__name__}: {e}"
    from .refutations import annotate, note as settled_note
    settled = settled_note(annotate(root, index, list(out) + list(init) + list(structural)))   # annotation only
    if settled:
        sources["settled"] = settled
    sources["seconds"] = f"{time.perf_counter() - t0:.2f}"
    progress.complete_stage("grouping")
    _derived = getattr(facts, "_derived", None) or {}
    if isinstance(_derived, dict) and _derived.get("provenance", {}).get("reader") == "lean-text":
        _mark_text_weak(out, init, structural)
    if limit is None:
        return Proposals(out, sources, notes, total=len(out), budget=budget, track_totals=seen_in, init=init,
                         structural=structural)
    shown = [p for p in out if p.track == PATTERN or p.track_rank <= limit]   # the pattern track is never cut
    return Proposals(shown, sources, notes, total=len(out), budget=budget, track_totals=seen_in, init=init,
                     structural=structural)


INIT_LABEL = "lifecycle initialisation: a location and a property, not a verdict"


def _init_track(index: CodeIndex) -> list[SliceProposal]:
    """The sequential track, from ``index/patterns.init_candidates`` in its fixed order (module docstring, "Tracks")."""
    from ..index.patterns import init_candidates
    out = []
    for i, x in enumerate(init_candidates(index), 1):
        anchor = f"init:{x['rule']}:{','.join(x['state'])}:{','.join(x['functions'])}"
        mod = index.module_of_file(x["file"])
        out.append(SliceProposal(
            id="sl-" + hashlib.sha1(anchor.encode()).hexdigest()[:10], rank=i, score=0.0, why=x["evidence"] + ".",
            properties=[x["property"]], state=x["state"], functions=x["functions"], writers={}, contexts=[],
            modules=[bundle_name(index.bundle_of(mod))] if mod else [], needs_composition=False,
            sharing_questions=[], gil="n/a",
            signals=[Signal("init", f"init_candidates {x['rule']} ({x['signal']})", x["evidence"],
                            f"order {i}", 0.0, INIT_LABEL)],
            meta_patterns=for_signal(x["signal"]),
            actions=[{"action": "confirm", "detail": "Specify the lifecycle as one actor (sequential-invariant); a "
                                                     "single-path confirmation is not built yet."},
                     {"action": "dismiss", "detail": "Skip with a recorded reason: the judgement stays as data."}],
            readers={x["state"][0]: x["readers"]} if x["readers"] else {}, track=SEQUENTIAL, track_rank=i))
    return out


def structural_hints(claims: list[dict]) -> list[dict]:
    """Docstring claims that may hint: all
    but invariant-matching ones, since the INV match already fired the invariant-doc rule and
    counting it again would pay twice."""
    from ..index.structure import INV
    return [c for c in claims if not INV.search(c.get("text", ""))]


def structural_evidence(x: dict, outside: bool) -> list[float]:
    """Evidence contributions for one structural candidate, highest first: rule weights with diminishing returns, partial
    writers, writers beyond the first, cross-class reach. ``x`` is an ``index/structure``
    candidate dict."""
    ev = sorted([{"parent link": STRUCT_PARENT_LINK, "co-write": STRUCT_COWRITE,
                  "invariant doc": STRUCT_INVARIANT_DOC}[r] for r in x["rules"]], reverse=True)
    if x["partial"]:
        ev.append(min(STRUCT_PARTIAL_CAP, STRUCT_PARTIAL_EACH * len(x["partial"])))
    if len(x["functions"]) > 1:
        ev.append(min(STRUCT_WRITER_CAP, STRUCT_WRITER_EACH * (len(x["functions"]) - 1)))
    if outside:
        ev.append(STRUCT_CALLERS)
    return sorted(ev, reverse=True)


def _structural_track(index: CodeIndex, facts, *, hist=None, risk=None, r_max: int = 0,
                      claims_of=None) -> list[SliceProposal]:
    """The structural track, from ``index/structure`` (module docstring, "Tracks"):
    candidates come from ``_derived["structural"]`` in every language; facts built before the union key existed
    (no such key) fall back to computing them, so old serialized docs behave as before. Each writer's callers
    outside the class are its ``container_callers``, so the review flags a change that adds one.

    Scored like the scored track:
    ``score=(E+B)*H*P*F`` over rule/partial/writer/caller evidence, non-invariant docstring claims,
    the same history factor over the class methods, the same weak census prior, and the
    fence factor (F=0.25 for a fenced shape, else 1). Ordered by score, ties by the fixed
    order; eligibility reads the shared depth threshold."""
    from ..index.structure import python_structural
    from ..skeleton.alloy import PATTERNS
    derived = getattr(facts, "_derived", None) or {}
    if "structural" in derived:
        cands = list(derived["structural"])
    else:
        cands = python_structural(index) if getattr(index, "language", "python") == "python" else []
    seen: set[tuple] = set()
    dd = []
    for x in cands:
        k = (x["class"], x.get("file", ""), x.get("line", 0), tuple(x["rules"]), x.get("evidence", ""))
        if k in seen:
            continue                  # identical twin claims collapse to one
        seen.add(k)
        dd.append(x)
    cands = dd
    callers: dict[str, set] = {}
    for q, d in (getattr(facts, "functions", None) or {}).items():
        for c in d.get("calls", ()):
            for t in c.get("targets", ()):
                callers.setdefault(t, set()).add(q)
    scored = []
    for i, x in enumerate(cands):
        cls = x["class"]
        outside = {w: sorted(g for g in callers.get(w, ()) if not g.startswith(cls + "."))
                   for w in x["functions"]}
        outside = {w: v for w, v in outside.items() if v}
        ev = structural_evidence(x, bool(outside))
        E = sum(c * DECAY ** j for j, c in enumerate(ev))
        claims = []
        n_claims = 0
        if claims_of is not None:
            for f in x["functions"]:
                claims += claims_of(f)
            claims = structural_hints(claims)
            n_claims = len(claims)   # the pre-clip count: B reads all, the claim signals clip (0.8.0 D2)
            claims = claims[:MAX_CLAIMS]
        B = min(CLAIM_CAP, CLAIM_EACH * n_claims)
        H, hc, hf = history_factor(hist, x["functions"])
        modnames = {m for f in [x["file"]] + [index.symbols[w].file for w in x["functions"]
                                               if w in (index.symbols or {})]
                    if (m := index.module_of_file(f))}
        r = max((risk.get(m, 0) for m in modnames), default=0) if risk else 0
        P = 1 + CENSUS_PRIOR * (r / r_max) if r_max else 1.0
        F = STRUCT_FENCED if x.get("fenced") else 1.0
        score = round((E + B) * H * P * F, 3)
        sigs = [Signal("structural", f"index/structure {r0}",
                       {"parent link": f"{cls}: a parent link",
                        "co-write": f"one method writes {cls.split('.')[-1]}'s container fields together",
                        "invariant doc": f"its doc states: \"{x['invariant']}\""}.get(r0, r0),
                       f"+{w:.2f}", w) for r0, w in
                sorted(((r0, {"parent link": STRUCT_PARENT_LINK, "co-write": STRUCT_COWRITE,
                              "invariant doc": STRUCT_INVARIANT_DOC}[r0]) for r0 in x["rules"]),
                       key=lambda t: -t[1])]
        if x["partial"]:
            sigs.append(Signal("structural", f"index/structure {cls}",
                               f"{len(x['partial'])} method(s) write only part of the fields",
                               f"+{min(STRUCT_PARTIAL_CAP, STRUCT_PARTIAL_EACH * len(x['partial'])):.2f}",
                               min(STRUCT_PARTIAL_CAP, STRUCT_PARTIAL_EACH * len(x["partial"]))))
        if len(x["functions"]) > 1:
            sigs.append(Signal("structural", f"index/structure {cls}",
                               f"{len(x['functions'])} writer methods",
                               f"+{min(STRUCT_WRITER_CAP, STRUCT_WRITER_EACH * (len(x['functions']) - 1)):.2f}",
                               min(STRUCT_WRITER_CAP, STRUCT_WRITER_EACH * (len(x["functions"]) - 1))))
        if outside:
            sigs.append(Signal("structural", f"index/structure {cls}",
                               "writers called from outside the class",
                               f"+{STRUCT_CALLERS:.2f}", STRUCT_CALLERS))
        for c in claims:
            sigs.append(Signal("claim", f"docstring/comment of {c['function']} at {c['where']}", c["text"],
                               f"+{CLAIM_EACH:.2f}" if B else "hint", CLAIM_EACH, CLAIM_LABEL))
        if n_claims > len(claims):
            sigs.append(Signal("more", "propose_slices structural",
                               f"{n_claims - len(claims)} more claims not shown ({len(claims)} of {n_claims} "
                               f"as hints); B counts all {n_claims}", "hint", 0.0))
        if hist is not None and hist.available:
            sigs.append(Signal("history", "git log", f"most-changed class method: {hc} commits; most "
                               f"fix-like: {hf} commits", f"x{H:.3f}", round(H, 4)))
        else:
            sigs.append(Signal("history", "git log", hist.status if hist is not None else "no history",
                               "x1.000", 1.0))
        sigs.append(Signal("census", "census risk ranking", f"highest module risk {r} of top {r_max}",
                           f"x{P:.3f}", round(P, 4), "weak prior"))
        sigs = sorted([s for s in sigs if s.kind == "structural"], key=lambda s: -s.contribution) + \
            [s for s in sigs if s.kind != "structural"]
        assert_name, desc = PATTERNS[x["pattern"]]
        mod = index.module_of_file(x["file"])
        anchor = f"structural:{cls}:{','.join(x['state'])}"
        scored.append((i, SliceProposal(
            id="sl-" + hashlib.sha1(anchor.encode()).hexdigest()[:10], rank=0, score=score,
            why=x["evidence"] + ".",
            properties=[f"{assert_name}: {desc}"], state=x["state"],
            functions=sorted(set(x["functions"]) | {g for v in outside.values() for g in v}),
            writers=x["writers"], contexts=[], modules=[bundle_name(index.bundle_of(mod))] if mod else [],
            needs_composition=False, sharing_questions=[], gil="n/a", signals=sigs,
            meta_patterns=[x["pattern"]],
            actions=[{"action": "model", "detail": f"generate_alloy_skeleton(root, {cls!r}, {x['pattern']!r}); write "
                                                   f"the operations and the claim, then alloy_check(model, "
                                                   f"mode='code')"},
                     {"action": "dismiss", "detail": "Skip with a recorded reason: the judgement stays as data."}],
            structure={"class": cls, "rules": x["rules"], "partial": x["partial"], "invariant": x["invariant"]},
            container_callers=outside, track=STRUCTURAL, track_rank=0,
            score_breakdown=(f"E={E:.3f} (evidence {', '.join(f'{c:.2f}' for c in ev)}); B={B:.2f}; "
                             f"H={H:.3f} (C={hc}, F={hf}); P={P:.3f} (r={r}, r_max={r_max}); "
                             f"fence={F} ({'; '.join(x.get('fenced') or ['ok'])}); "
                             f"score=(E+B)*H*P{'*F' if F != 1.0 else ''}={score}"))))
    scored.sort(key=lambda t: (-t[1].score, t[0]))
    out = []
    for j, (_, p) in enumerate(scored, 1):
        p.rank, p.track_rank = j, j
        out.append(p)
    return out


def _container_of(name: str, family: dict) -> str | None:
    """The container family holding ``name``: the innermost container class enclosing it (it or a nested class's
    member), mapped by ``family`` to its family (the topmost container in its MRO, so subclasses join their base)."""
    parts = name.split("#", 1)[0].split(".")
    for i in range(len(parts) - 1, 0, -1):
        if ".".join(parts[:i]) in family:
            return family[".".join(parts[:i])]
    return None


def _container_context(facts) -> tuple[dict, dict] | None:
    """The project containers' families and the reverse call graph, once per run, or ``None`` when the tree has no
    project container (``_derived["containers"]``: Java only), so other languages never reach the climb."""
    derived = getattr(facts, "_derived", None) or {}
    containers = set(derived.get("containers") or ())
    if not containers:
        return None
    mro = derived.get("mro") or {}
    family = {k: next((b for b in reversed(mro.get(k) or [k]) if b in containers), k) for k in containers}
    callers: dict[str, set] = {}
    for q, d in (facts.functions or {}).items():
        for c in d.get("calls", ()):
            for t in c.get("targets", ()):
                callers.setdefault(t, set()).add(q)
    return family, callers


def _container_callers_for(functions, state, facts, ctx) -> tuple[dict, dict]:
    """For each of ``functions`` in the family of a project container whose state is in ``state``, the first callers
    outside that family, found through the call graph and climbing through the family's own functions:
    ``(container_callers, container_holders)``. Called from the group loop of ``propose_slices`` after the reader
    union and before the snapshots (module docstring, "Both unions before every snapshot")."""
    family, callers = ctx
    held = {k for s in state if (k := _container_of(s, family))}
    found: dict[str, list] = {}
    for f in functions:
        k = _container_of(f, family)
        if k not in held:
            continue
        outside, seen, work = set(), {f}, [f]
        while work:
            for g in callers.get(work.pop(), ()):
                if _container_of(g, family) == k:
                    if g not in seen:
                        seen.add(g)
                        work.append(g)
                else:
                    outside.add(g)
        if outside:
            found[f] = sorted(outside)
    holders: dict = {}
    if found:
        holders = {g: hs for g in sorted({g for v in found.values() for g in v})
                   if (hs := container_holders(facts, g, held, family))}
    return found, holders


def _reader_union(facts, index, dep, loop_readers: dict | None = None) -> dict[str, set[str]]:
    """The reader-union precompute (module docstring, "Both unions before every snapshot", and the ``readers`` field):
    for every state, the verified read-side functions of the race candidates' recorded accesses
    (``.$init`` dropped, deployment-dead reads dropped via ``dead_reason`` — the same filters the
    post-rank pass used) plus the surviving loop candidates' ``c.readers`` verbatim, passed through
    ``verified_readers`` once. ``loop_readers`` is the ``{state: readers}`` collected from loop
    candidates that survived the whole-candidate ``dep_skip``; loop readers union verbatim because
    their only liveness gate is that loud whole-candidate skip (a function-level filter would invent
    liveness evidence that does not exist). The returned ``checked`` is applied per group in
    ``propose_slices`` before the snapshots are computed."""
    from ..deploy.effects import dead_reason
    from ..skeleton.tla import verified_readers
    by_state: dict[str, set] = {}
    for c in facts.candidates:
        rs = {a.function for a in c.accesses if a.rw == "read"
              and not a.function.endswith(".$init")
              and not dead_reason(dep, a.function, a.file, a.line)}
        if rs:
            by_state.setdefault(c.state, set()).update(rs)
    for s, rs in (loop_readers or {}).items():
        if rs:
            by_state.setdefault(s, set()).update(rs)
    if not by_state:
        return {}
    return verified_readers(index, by_state)


_HOLDER = re.compile(r"\s*(?:this\.)?([A-Za-z_$][\w$]*)\s*\.")


def call_holder(text: str) -> str | None:
    """The receiver a call is made through, as written: its first name, ``this.`` dropped (``openStatements`` in
    ``openStatements.add(s)``, ``items`` in ``items.cursor().stepIn(s)``); None for a call with no receiver."""
    m = _HOLDER.match(text or "")
    return m.group(1) if m and m.group(1) != "this" else None


def container_holders(facts, caller: str, families: set, family: dict) -> list[str]:
    """The holders of ``caller``'s calls into any of the container ``families``, sorted."""
    out = set()
    for c in ((facts.functions or {}).get(caller) or {}).get("calls", ()):
        if any(_container_of(t, family) in families for t in c.get("targets", ())):
            h = call_holder(c.get("text", ""))
            if h:
                out.add(h)
    return sorted(out)


def _owner(index: CodeIndex, name: str) -> str:
    """The subsystem a dotted name belongs to: its innermost class, else its module (a ``#<line>`` suffix dropped)."""
    parts = name.split("#", 1)[0].split(".")
    for i in range(len(parts), 0, -1):
        sym = index.symbols.get(".".join(parts[:i]))
        if sym is not None and sym.kind in ("class", "module"):
            return sym.name
    return name.split("#", 1)[0].rsplit(".", 1)[0]


def _involved_of(p) -> set[str]:
    return set(p.functions) | {w for ws in (p.writers or {}).values() for w in ws}


def _coverage(items: set, covered: set) -> float:
    return len(items & covered) / len(items) if items else 0.0


def diversify(props: list, lam: float = DIVERSITY_LAMBDA) -> list:
    """Re-rank proposals greedily so the top of the list spans subsystems (module docstring, "Diversity").

    Each step places the proposal with the highest ``score_raw * (1 - lam * overlap)``, ties by id, where
    ``overlap`` is the mean of three coverages of the proposal by the union of those already placed: of its state
    items, of its functions and writers, and of its subsystems. Sets ``score`` (discounted), ``score_raw``,
    ``rank_raw`` and ``diversity`` on each proposal and returns them in the new order. ``lam = 0`` is the order
    by raw score. Discounts only grow as more is placed, so a lazy greedy over a heap is exact. Also records,
    on each placed proposal, every proposal below it whose discount it contributed to (``discounted_kin``,
    rank order, uncapped: ``_select_kin`` narrows it once track ranks exist). The bookkeeping is append-only:
    it never changes the order or the scores."""
    import heapq

    raw_order = sorted(props, key=lambda p: (-p.score, p.id))
    for i, p in enumerate(raw_order, 1):
        p.score_raw, p.rank_raw = p.score, i
        p.discounted_kin = []
    by_id = {p.id: p for p in props}
    foot = {p.id: (set(p.state), _involved_of(p), set(getattr(p, "subsystems", []) or [])) for p in props}
    covered: tuple[set, set, set] = (set(), set(), set())
    first: list[dict] = [{}, {}, {}]                # item -> the first placed proposal (place, id) holding it

    def overlap(p) -> tuple[float, list[float]]:
        comps = [_coverage(foot[p.id][k], covered[k]) for k in range(3)]
        return sum(comps) / 3, comps

    def adjusted(p) -> float:
        return round(p.score_raw * (1 - lam * overlap(p)[0]), 3) if lam else p.score_raw

    heap = [(-p.score_raw, p.id, p) for p in props]
    heapq.heapify(heap)
    placed: list = []
    while heap:
        _, pid, p = heapq.heappop(heap)
        key = (-adjusted(p), pid)
        if heap and key > heap[0][:2]:
            heapq.heappush(heap, (*key, p))
            continue
        ov, comps = overlap(p)
        p.score = -key[0]
        place = len(placed) + 1
        if lam and ov > 0:
            parts, withs = [], set()
            kin_share: dict[str, dict] = {}
            for k, what in enumerate(("state", "functions", "subsystem")):
                shared = sorted(foot[p.id][k] & covered[k])
                if shared:
                    withs |= {first[k][x] for x in shared}
                    for x in shared:                        # attribute each shared item to its first holder
                        ks = kin_share.setdefault(first[k][x][1], {"state": [], "functions": [], "subsystems": []})
                        ks[("state", "functions", "subsystems")[k]].append(x)
                    parts.append(f"{what} {', '.join(shared[:3])}" + (f" (+{len(shared) - 3})" if len(shared) > 3 else "")
                                 + f" [{comps[k]:.2f}]")
            for aid, ks in sorted(kin_share.items()):
                # every kin recorded (rank order); _select_kin keeps KIN_CAP after track ranks exist
                by_id[aid].discounted_kin.append({"id": p.id, "rank": place, "shared": ks})
            who = ", ".join(f"#{n} {i}" for n, i in sorted(withs)[:3])
            code = foot[p.id][0] & covered[0] or foot[p.id][1] & covered[1]
            p.diversity = (f"discounted x{1 - lam * ov:.3f} (overlap {ov:.2f}, lambda {lam}) for overlap with {who} "
                           f"on {'; '.join(parts)}; raw rank {p.rank_raw}, score_raw {p.score_raw}"
                           + ("; shares code with a proposal above, so it may be chosen as that proposal's "
                              "companion (one slot)" if code else ""))
        elif lam and place < p.rank_raw:
            p.diversity = (f"moved up from raw rank {p.rank_raw}: no overlap with the proposals placed above it, "
                           f"while overlapping ones were discounted")
        else:
            p.diversity = ""
        for k in range(3):
            for x in foot[p.id][k] - covered[k]:
                first[k][x] = (place, p.id)
            covered[k].update(foot[p.id][k])
        placed.append(p)
    return placed


def _select_kin(props: list, screen) -> None:
    """Narrow each proposal's recorded ``discounted_kin`` to KIN_CAP, in place.

    Below-screen kin first (their track rank is past the screen, so the ranked list hides them and the
    pointer is their only discovery path), then above-screen kin, each by track rank; the kept entries
    are shown in rank order with their track rank attached. ``screen`` is per-track depths or a
    number; ``<= 0`` (the screen disabled) keeps the nearest kin by track rank. Narrowing is
    presentation: eligibility already read the full list (``_assign_eligibility`` runs first), and the
    narrowed-out ids land in ``kin_dropped_ids`` with a "more" signal naming the counts."""
    by_id = {p.id: p for p in props}

    def above(e) -> bool:
        k = by_id[e["id"]]
        d = screen.get(getattr(k, "track", SCORED), 0) if isinstance(screen, dict) else screen
        return k.track_rank <= d if d > 0 else True

    for p in props:
        if not p.discounted_kin:
            continue
        key = lambda e: (above(e), by_id[e["id"]].track_rank)
        ordered = sorted(p.discounted_kin, key=key)
        kept, dropped = ordered[:KIN_CAP], ordered[KIN_CAP:]
        for e in kept:
            e["track_rank"] = by_id[e["id"]].track_rank
        p.discounted_kin = sorted(kept, key=lambda e: e["rank"])
        p.kin_dropped_ids = [e["id"] for e in sorted(dropped, key=lambda e: e["rank"])]
        if dropped:
            total = len(ordered)
            p.signals.append(Signal("more", "propose_slices",
                                    f"{len(dropped)} more kin not shown ({len(kept)} of {total} kept); "
                                    f"eligibility reads all {total}; dropped ids in kin_dropped_ids",
                                    "hint", 0.0))


def _relations(facts, struct: "_Structure", involved) -> dict:
    """What a companion link is checked against (module docstring, "Choosing"), from the concurrency facts:
    the state the involved functions access (attribute accesses plus start-/process-shared rows, construction
    excluded), the non-caller contexts that run them, and their blocking calls that wait on a known non-caller
    context (a join, a future's result, an Event or Condition wait)."""
    fns = facts.functions or {}
    accesses = sorted({a["state"] for q in involved
                       for a in (fns.get(q, {}).get("accesses", [])
                                 + fns.get(q, {}).get("start_shared", [])
                                 + fns.get(q, {}).get("process_shared", []))
                       if a.get("via") != "construction"})
    runs = sorted({c for q in involved for c in struct.ctx_of.get(q, set()) if c != "caller"})
    waits = []
    blocking = getattr(facts, "blocking_calls", None)
    for q in involved if callable(blocking) else ():
        try:
            calls = blocking(q, True)
        except Exception:                          # facts without an analysis: no waits known
            calls = []
        for b in calls:
            on = sorted({x for x in b.get("waits_on", []) or [] if x != "caller"})
            if on:
                w = {"function": q, "line": b.get("line"), "call": b.get("call", ""), "op": b.get("op", ""),
                     "waits_on": on}
                if b.get("via"):
                    w["via"] = b["via"]
                if w not in waits:
                    waits.append(w)
    # direct calls from an involved function to a project function (a companion linked through a call,
    # ``Connection._send`` -> ``Protocol.send_request``): [caller, callee, line]
    calls = sorted({(q, t, x.get("line") or 0) for q in involved for x in fns.get(q, {}).get("calls", [])
                    if x.get("status") == "proj" for t in x.get("targets", []) if t != q})
    return {"accesses": accesses, "runs_in": runs, "waits": waits, "calls": [list(c) for c in calls]}


def _budget(root: Path) -> dict:
    """The default number of slices to choose: ``depth_slices`` from the policy (``survey/policy.py``)."""
    from .policy import Policy, load_policy
    p = state_path(root, "policy.yaml")
    try:
        pol = load_policy(root)
        where = f"{state_rel(root, 'policy.yaml')} (the default where it is unset)" if p.exists() else "default"
    except Exception as exc:                       # a malformed policy: say so, give the default
        pol, where = Policy(), f"default (policy.yaml refused: {exc})"
    out = {"depth_slices": pol.depth_slices, "depth_threshold": pol.depth_threshold,
           "structural_depth_slices": pol.structural_depth_slices,
           "structural_screen_slices": pol.structural_screen_slices,
           "screen_slices": pol.screen_slices, "from": where, "counting": SLOT_RULE}
    if pol.depth_fraction is not None:            # only when set, so a default budget keeps its bytes
        out["depth_fraction"] = pol.depth_fraction
    if pol.depth_max is not None:
        out["depth_max"] = pol.depth_max
    if pol.reserved_severity_slot:                # only when set, for the same reason
        out["reserved_severity_slot"] = True
    return out


def _screen_depth(screen) -> float:
    """The screen's depth as a number: ``"all"`` (a full read) is unbounded."""
    return math.inf if screen == SCREEN_ALL else (screen or 0)


def _scaled_depth(n, track_len: int):
    """The effective depth of one track under a budgeted screen.

    The budgeted default (50, unset or indistinguishable from unset) screens the top 10% of the
    track, floor 50; an explicit non-50 number stays literal; ``"all"``/0 keep their meanings."""
    from .policy import Policy
    if n == SCREEN_ALL:
        return math.inf
    if not n or n != Policy().screen_slices:
        return n or 0
    return max(n, math.ceil(track_len / 10))


SLOT_RULE = ("one slot per chosen proposal outside a companion group, one per companion group (a pair or a chain "
             "of pairs, however many members: they are modelled in one spec), one per own slice; choose_slices "
             "refuses more than depth_slices unless over_budget_reason is given; every depth-eligible proposal "
             "(score at/above depth_threshold, or kin of one) must be chosen, skipped with a reason, or "
             "screened-falsified, and choosing below the threshold needs over_budget_reason (screened "
             "survivors bypass it: surviving falsification substitutes for score)")


# a full read (``screen_slices: all``)
FULL_READ_SURVIVAL = 0.25          # typical median screen survival: only the expected-slots note reads it
SECOND_READ_SHARE = 0.10           # falsified verdicts that need a second reader, chosen by the hash of their id
RATINGS = ("plausibility", "consequence", "exposure")
RATING_SCALES = ("plausibility 3 = the interleaving is possible as written, 2 = with uncommon but legitimate use, "
                 "1 = only under unusual use; consequence 3 = crash, hang, corruption or leak, 2 = a wrong or stale "
                 "value, 1 = cosmetic; exposure 3 = a core or start-up path most users run, 2 = a common feature, "
                 "1 = an optional module or a rare configuration")

SCREEN_RULE = ("screen-then-model: every proposal in the top screen_slices of its track (the budgeted default "
               "50 scales: top 10%, floor 50) carries a screen verdict {id, verdict, reason} with verdict 'survivor' "
               "or 'falsified'; depth choices must be survivors; a falsified verdict with a reason counts as skipped")


def _screen_reminder(notes: list[str], seen_in: dict[str, int], budget: dict,
                     policy_file: str = f"{STATE}/policy.yaml") -> None:
    """Remind the person what the screen leaves unexamined (text only: no score, rank, id or verdict reads it).

    A proposal below the screen of its track is never examined unless the person asks for it, so each track
    with such proposals gets one note naming the count, the screen depth and where it came from, and the
    three ways to reach further: read every proposal (``limit=null``), name slices for depth
    (``choose_slices`` own slices, or ``over_budget_reason`` past the budget), or raise
    ``first_look.screen_slices`` in ``.deixon/policy.yaml``."""
    screen = budget.get("screen_slices")
    if screen == SCREEN_ALL:                       # a full read: every proposal is read
        counts = ", ".join(f"{t} {seen_in.get(t, 0)}" for t in (SCORED, PATTERN))
        n = sum(seen_in.get(t, 0) for t in (SCORED, PATTERN))
        f = budget.get("depth_fraction")
        slots = (f"; expected depth slots about {max(budget.get('depth_slices') or 0, math.ceil(f * n * FULL_READ_SURVIVAL))}"
                 f" (depth_fraction {f} of about {round(n * FULL_READ_SURVIVAL)} survivors at a typical median "
                 f"survival {FULL_READ_SURVIVAL}" + (f", capped at depth_max {budget['depth_max']}"
                                                     if budget.get("depth_max") else "") + ")" if f else "")
        notes.append(f"full read (screen_slices=all from {budget.get('from')}): screen every proposal ({counts}); "
                     "each survivor carries plausibility, consequence and exposure (1-3), a hashed 10% of the "
                     "falsified verdicts need a second read, and the depth bar follows the judgement order" + slots)
        return
    if not screen:
        notes.append("the falsification screen is disabled (screen_slices=0 from "
                     f"{budget.get('from')}): no proposal carries a screen verdict and depth choices need none; "
                     "pass limit=null to read every proposal, or name slices for depth through choose_slices "
                     "(own slices, or over_budget_reason past the budget)")
        return
    for t in (SCORED, PATTERN):
        total = seen_in.get(t, 0)
        depth = _scaled_depth(screen, total)
        below = total - min(total, depth)
        if below:
            scaled = f", scaled to top 10% (depth {depth})" if depth != screen else ""
            notes.append(f"{t} track: {below} of {total} proposals sit below the screen "
                         f"(screen_slices={screen} from {budget.get('from')}{scaled}) and were not examined: "
                         "pass limit=null to read every proposal, name any for depth through choose_slices "
                         "(own slices, or over_budget_reason past the budget), or raise "
                         f"first_look.screen_slices in {policy_file}")


# Readers tended to skip project-loop proposals as "ordering of whole callbacks on one
# loop, with [a sharing question] open". The label said only "the open question is their order", or (when a thread
# signal of the same item scored higher) nothing about the loop at all, and the item's sharing question, which is the
# thread signals', read as a condition on the ordering. So a proposal with a one-loop project-loop signal now says,
# whichever signal tops it, which callbacks of which loop touch the item, what order would fail, that no second thread
# and no sharing answer is needed, and the ``@loop`` tag that models it; and each of its sharing questions says what
# it gates. Text only: no score, rank, id, GIL label or verdict reads it.
def _loop_member(members):
    """The strongest one-loop project-loop member of a proposal (not caller-only), or None."""
    ms = [m for m in members if m.get("project_loop") and not getattr(m["cand"], "caller_only", False)]
    return max(ms, key=lambda m: m["signal"].contribution) if ms else None


def _loop_desc(facts, cid: str) -> str:
    """How a proposal names a project loop: by its class, or, for a registry loop (the loop's id is the class of
    the objects it drains, which is no loop itself), as the loop that runs those objects and where it drains them."""
    info = (getattr(facts, "project_loops", None) or {}).get(cid)
    rest = cid[len("sched:"):] if cid.startswith("sched:") else cid[len("loop:"):]
    cls = _short(rest, 1)
    reg = info.get("registry") if isinstance(info, dict) else None
    drains = list((reg or {}).get("drains") or [])
    if drains:
        return (f"the project event loop that runs registered `{cls}` objects (drained in "
                f"{', '.join(f'`{_short(d)}`' for d in drains[:2])}{', ...' if len(drains) > 2 else ''})")
    return f"the project event loop `{cls}`"


def _run_of(a) -> str:
    """The loop run (callback) an access of a project-loop pair is in; "" for the loop's own draining code."""
    first = (getattr(a, "path", None) or [""])[0]
    return first[:-len(" (callback)")] if first.endswith(" (callback)") else ""


def _loop_example(c) -> str:
    """One concrete pair of the candidate, in words: which callback reads or writes the item, and in which function."""
    pair = next((p for p in list(c.pairs or []) + _kept_pairs(c) if len(p) == 2), None)
    if pair is None:
        return f"{len(c.callbacks)} callbacks touch it"
    a, b = pair
    ra, rb = _run_of(a), _run_of(b)
    keep = 2                                       # two different callbacks never read as one (``wrapper``, ``wrapper``)
    while ra and rb and ra != rb and _short(ra, keep) == _short(rb, keep) and keep < max(len(ra.split(".")),
                                                                                         len(rb.split("."))):
        keep += 1

    def who(x):
        run = _run_of(x)
        where = f"in `{_short(x.function)}`"
        return (f"callback `{_short(run, keep)}`" + (f" ({where})" if run != x.function else "")) if run else \
            f"the loop's own draining code ({where})"
    if a.rw == "read" or b.rw == "read":
        r, w = (a, b) if a.rw == "read" else (b, a)
        return f"{who(r)} reads it and {who(w)} writes it"
    return f"{who(a)} and {who(b)} both write it"


def _loop_sentence(m, qids=()) -> str:
    """What can fail on the loop, and how to model it."""
    c = m["cand"]
    q = (f", and it does not depend on {', '.join(qids)}, which asks about two user threads" if qids else "")
    return (f"What can fail on that loop: {_loop_example(c)}. The loop runs each callback whole, but in an order its "
            f"events decide, so another callback (a timer, or another connection's) can run between two callbacks of "
            f"one object and act on what the first one saw: a stale read, a lost update or a use after close. Such an "
            f"order is a bug on ONE thread: it needs no second thread{q}. Model it with "
            f"`\\* @loop {c.project_loop[len('loop:'):]}: <threads>`; confirm and replay check that order (kind "
            f"`ordering`).")


def _loop_gates(m) -> str:
    """What a sharing question of a proposal with a one-loop project-loop signal gates."""
    return (f"the thread signals only (two user threads on one shared object); the one-loop ordering of the "
            f"callbacks of `{_short(m['cand'].project_loop[len('loop:'):], 1)}` does not depend on it")


def _mark_db_rows(index, facts) -> None:
    """A race candidate on a field of a concrete Django model is a database column, not an object the
    user's threads share. Marks ``db_table`` and the functions that row-lock (``select_for_update``) for ``_why``;
    the ranking does not read them."""
    models = getattr(index, "django_models", None) or {}
    if not models:
        return
    locking = sorted({s.function for s in index.of("lock") if s.note == "database"})
    for c in facts.candidates:
        m = models.get(c.state.rsplit(".", 1)[0])
        if m is not None and not m.abstract:
            c.db_table, c.row_locking = m.table, locking


def _db_row_why(c, n: int, writers, tail: str) -> str:
    ws = writers.get(c.state, [])
    locked = [w for w in ws if w in getattr(c, "row_locking", [])]
    lk = (f" Writers that lock the row first (select_for_update): {', '.join(_short(w) for w in locked)}; the "
          f"others do not." if locked else " No writer locks the row first (no select_for_update).")
    return (f"`{_short(c.state)}` is a column of the database table `{c.db_table}` (a Django model field), written by "
            f"{n} function{'s' if n != 1 else ''}. Each request or task loads its own copy of the row, so the "
            f"conflict is not two threads on one object: it is two transactions that read the row before either "
            f"writes, under the deployment's isolation (read committed unless answered: Db_ReadCommitted).{lk}"
            f"{tail}")


def _why(members, states, writers, contexts, gil, qids=(), runtime: str = "", readers: dict | None = None) -> str:
    top = max(members, key=lambda m: m["signal"].contribution)
    text = _why_top(members, writers, top, runtime, readers)
    lm = _loop_member(members)
    if lm is None:
        return text
    if lm is top:
        return f"{text} {_loop_sentence(lm, qids)}"
    c = lm["cand"]
    return (f"{text} Also one event loop: {len(c.callbacks)} callbacks of {lm.get('loop_desc') or 'a project loop'} "
            f"access `{_short(c.state)}` ({c.confidence}). {_loop_sentence(lm, qids)}")


def _why_top(members, writers, top, runtime: str = "", readers: dict | None = None) -> str:
    more = len(members) - 1
    tail = f" ({more} more signal{'s' if more != 1 else ''} merged)" if more else ""
    if top["kind"] == "race":
        c = top["cand"]
        n = len(writers.get(c.state, []))
        if top.get("project_loop") and getattr(c, "caller_only", False):
            return (f"`{_short(c.state)}` is accessed by caller code ({', '.join(_short(s) for s in c.caller_steps)}) "
                    f"and by {len(c.callbacks)} runs of the project event loop `{_short(c.project_loop[5:], 1)}` "
                    f"(readers: {', '.join(_short(r) for r in c.readers) or 'none'}; writers: "
                    f"{', '.join(_short(w) for w in c.writers)}); on the loop's thread the open question is their "
                    f"order, from another thread the thread rules apply ({c.confidence}){tail}.")
        if top.get("project_loop"):
            return (f"`{_short(c.state)}` is accessed by {len(c.callbacks)} callbacks of "
                    f"{top.get('loop_desc') or 'the project event loop `' + _short(c.project_loop[5:], 1) + '`'} "
                    f"(readers: {', '.join(_short(r) for r in c.readers) or 'none'}; "
                    f"writers: {', '.join(_short(w) for w in c.writers)}) (one event loop, {c.confidence}){tail}.")
        if getattr(c, "db_table", ""):
            return _db_row_why(c, n, writers, tail)
        if c.gil == PROCESS_GIL:
            pcs = ", ".join(getattr(c, "process_contexts", []))
            lk = (" Every pair holds a lock in common, which across processes may exclude nothing (a question), so it "
                  "ranks lower." if getattr(c, "lock_question", "") else "")
            return (f"`{_short(c.state)}` ({getattr(c, 'item_kind', '')}) is written by {n} "
                    f"function{'s' if n != 1 else ''} and reached from a parent and a child process ({pcs}); separate "
                    f"processes, so the GIL does not apply and nothing orders them but the code{tail}.{lk}")
        gil_txt = {"reachable": "on one event loop another task can run at a suspension (await) inside the window",
                   "unknown": "whether a task can be suspended inside the window is unknown",
                   "no-window": "each access runs between suspensions, so only the order between tasks is open",
                   "unreachable": "no window has a suspension between the check and the use, so on one event loop "
                                  "this is not a race"}[c.gil] if top.get("one_loop") else \
                  JAVA_WINDOW if runtime == "java" else \
                  GO_WINDOW if runtime == "go" else \
                  NODE_WINDOW if runtime == "node" else \
                  LEAN_WINDOW if runtime == "lean" else \
                  {"reachable": "CPython with the GIL can switch inside the window",
                   "unknown": "whether the GIL can switch inside the window is unknown",
                   "no-window": "each access is atomic under the GIL, so only the order between contexts is open",
                   "unreachable": "the GIL cannot switch inside any window, so this is real only on free-threaded "
                                  "Python"}[c.gil]
        where = (("two user tasks calling into one shared object on one event loop"
                  if c.kind not in ("cross-context", "caller-read-then-write") and _is_caller_pair(c)
                  else "several user tasks on one event loop, if one object is shared" if c.kind != "cross-context"
                  else f"{len(c.contexts)} contexts on one event loop") if top.get("one_loop") else
                 "two user callers of one shared object (loop tasks, or workers over shared memory)"
                 if runtime == "node" and c.kind not in ("cross-context", "caller-read-then-write")
                 and _is_caller_pair(c)
                 else "several user callers, if one object is shared"
                 if runtime == "node" and c.kind != "cross-context"
                 else "two user threads calling into one shared object"
                 if c.kind not in ("cross-context", "caller-read-then-write") and _is_caller_pair(c)
                 else "several user threads, if one object is shared" if c.kind != "cross-context"
                 else f"{len(c.contexts)} contexts")
        st = top.get("structure", {}).get(c.state, {})
        ro = (f" (but every write holds {', '.join(st.get('write_lockset', []))}: only unlocked reads conflict)"
              if st.get("only_unlocked_reads_conflict") else "")
        cfg = (" It is configuration state (set only by caller-context plain stores before any visible thread "
               "start): a stale read, not a lost update, so it ranks low." if st.get("configuration") else "")
        dem = ""
        if top.get("demoted"):
            lab = next((x for x in top["signal"].label.split("; ") if x.startswith(NEEDS_SHARING)), NEEDS_SHARING)
            q = lab[len(NEEDS_SHARING):].lstrip(": ").strip()
            dem = (f" Its other contexts are event loops, and `{_short(c.state.rsplit('.', 1)[0], 1)}` shows no "
                   f"thread-safety intent on the caller side, so it needs sharing ({q}) and ranks well below "
                   f"cross-context races." if top.get("loop") else
                   f" `{_short(c.state.rsplit('.', 1)[0], 1)}` shows no thread-safety intent, so it needs sharing"
                   + (f" ({q})" if q else "") + " and ranks well below cross-context races.")
        rs = sorted((readers or {}).get(c.state) or ())
        if not rs:
            rd = ""
        else:
            names = ", ".join(_short(r) for r in rs)
            total = getattr(c, "readers_total", 0)
            # ``readers_total`` is the pre-cap distinct read-side function total of the accesses
            # (concurrency.py ``_candidate``, the same ``.$init``/dead-read filters ``_reader_union`` uses).
            # Show the total only when the access cap actually cut readers (``readers_total`` > the names
            # listed); at a non-binding size the wording stays exactly as before.
            rd = (f"; also read by {names} ({len(rs)} of {total} linked readers shown)"
                  if total > len(rs) else
                  f"; also read by {names} (linked readers)")
        return (f"`{_short(c.state)}` is written by {n} function{'s' if n != 1 else ''} and reached from {where} "
                f"with no lock in common{ro}; {gil_txt}{tail}.{cfg}{dem}{rd}")
    s = top["signal"]
    return f"Static bug pattern: {s.detail.split(':', 1)[0]}{tail}."


# ----------------------------------------------------------------------------- persistence and choice

def slices_dir(root: str | Path) -> Path:
    return state_path(root, "slices")


def write_proposals(root: str | Path, proposals: Proposals) -> Path:
    d = slices_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "proposals.json"
    body = proposals.to_dict()
    body["written"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    p.write_text(json.dumps(body, indent=1, sort_keys=True))
    return p


def _tracked(data: dict) -> list[dict]:
    """Every saved proposal with its track and track rank (a file written before tracks existed: derived
    from the signals and the score order)."""
    ranked = list(scored_of(data))
    ids = {x["id"] for x in ranked}
    ranked += [x for x in data.get("pattern_proposals", []) if x["id"] not in ids]
    ranked.sort(key=lambda x: x["rank"])
    seen: dict[str, int] = {}
    for x in ranked:
        t = track_name(x.get("track")) if x.get("track") else \
            (PATTERN if any(sg.get("kind") == "pattern" for sg in x.get("signals", [])) else SCORED)
        seen[t] = seen.get(t, 0) + 1
        x["track"] = t
        x.setdefault("track_rank", seen[t])
        if not x.get("track_rank"):
            x["track_rank"] = seen[t]
    return ranked


def _whole_tracks(data: dict) -> list[dict]:
    """The sequential and structural proposals, each with its track and track rank. They are returned whole and
    carry no score, so ``choose_slices`` takes their ids (choose, skip, screen, companions) and applies the bar within
    their track, but neither the screen's coverage rule nor the eligibility gate."""
    out = []
    for t, rows in ((SEQUENTIAL, sequential_of(data)), (STRUCTURAL, data.get("structural_proposals") or [])):
        for i, x in enumerate(sorted(rows, key=lambda x: x.get("rank", 0)), 1):
            x["track"] = t
            x["track_rank"] = x.get("track_rank") or i
            out.append(x)
    return out


def _involved(x: dict) -> set[str]:
    return set(x.get("functions", [])) | {w for ws in (x.get("writers") or {}).values() for w in ws}


def _companion_link(a: dict, b: dict) -> str:
    """How two proposals are linked as companions (module docstring, "Choosing"), or "" when they are not."""
    shared = sorted(_involved(a) & _involved(b))
    if shared:
        return f"share function or writer {', '.join(shared[:3])}"
    ra, rb = a.get("relations") or {}, b.get("relations") or {}
    state = sorted((set(a.get("state", [])) | set(ra.get("accesses", []))) &
                   (set(b.get("state", [])) | set(rb.get("accesses", []))))
    if state:
        return f"share state {', '.join(state[:3])} (both proposals' functions access it)"
    for x, y, rx, ry in ((a, b, ra, rb), (b, a, rb, ra)):
        runs = set(ry.get("runs_in", []))
        for w in rx.get("waits", []):
            ctx = sorted(set(w.get("waits_on", [])) & runs)
            if ctx:
                via = f" (inside {w['via']})" if w.get("via") else ""
                return (f"join: {w['function']} waits on {ctx[0]} (`{w.get('call', '')}`, line {w.get('line')}{via}), "
                        f"and {ctx[0]} runs functions of {y['id']}")
    for x, y, rx in ((a, b, ra), (b, a, rb)):
        iy = _involved(y)
        for caller, callee, line in rx.get("calls", []):
            if callee in iy and caller in _involved(x):
                return f"call: {caller} (of {x['id']}) calls {callee} (of {y['id']}) at line {line}"
    return ""


def _refuse_unscreened(ranked, by_id, chosen, screen: dict[str, tuple[str, str]], depth) -> None:
    """Refuse unless the screen covers the top of each track with reasons, and every chosen
    proposal is a screened survivor (screen-then-model moves the examination cliff from 3 to 50;
    the budgeted default scales per track, top 10% floor 50). ``depth`` is a number (a full
    read's unbounded screen) or per-track depths."""
    def tag(x):
        return f"{x['track']} #{x['track_rank']} {x['id']}"
    top = (lambda x: depth) if not isinstance(depth, dict) else (
        lambda x: depth.get(x["track"], max(depth.values())))
    uncovered = [tag(x) for x in ranked if x["track_rank"] <= top(x) and x["id"] not in screen]
    unreasoned = [tag(by_id[k]) for k, (_, r) in screen.items() if not r]
    falsified = sorted(c for c in chosen if c in screen and screen[c][0] == "falsified")
    unscreened = sorted(c for c in chosen if c not in screen)
    parts = []
    for t in (SCORED, PATTERN, STRUCTURAL):
        marked = [x for x in ranked if x["track"] == t and x.get("floor")]
        need = min(FLOOR_QUOTA, len(marked))
        have = sum(1 for x in marked if x["id"] in screen and screen[x["id"]][1])
        if have < need:
            missing = [tag(x) for x in marked if not (x["id"] in screen and screen[x["id"]][1])]
            shown = ", ".join(missing[:5]) + (" ..." if len(missing) > 5 else "")
            parts.append(f"the coverage floor needs {need} screened of the {len(marked)} low-history "
                         f"{t}-track proposals, but only {have} carry verdicts (unexamined: {shown})")
    if uncovered:
        if not isinstance(depth, dict):
            cover = f"the top {depth} of each track"
        elif STRUCTURAL not in depth and depth[SCORED] == depth[PATTERN]:
            cover = "the top %s of each track" % depth[SCORED]
        elif STRUCTURAL not in depth:
            cover = f"the top {depth[SCORED]} scored / {depth[PATTERN]} pattern"
        else:
            cover = " / ".join(f"top {depth[t]} {t}" for t in (SCORED, PATTERN, STRUCTURAL)
                               if t in depth)
        parts.append(f"the screen covers {cover}, but these carry no verdict: "
                     f"{', '.join(uncovered)}")
    if unreasoned:
        parts.append(f"screen verdicts without a reason: {', '.join(unreasoned)}")
    if falsified:
        parts.append(f"chosen but falsified by the screen: {', '.join(falsified)}")
    if unscreened:
        parts.append(f"chosen without a screen verdict: {', '.join(unscreened)}")
    if parts:
        raise SliceChoiceRefused("; ".join(parts) + ". Depth choices must be screened survivors: screen each "
                                 "with a verdict and a reason (a falsified verdict with a reason counts as "
                                 "skipped)")


def _ratings(d: dict, what: str) -> tuple[int, int, int]:
    """A full read: a survivor's three ratings, each an integer 1-3."""
    vals = tuple(d.get(k) for k in RATINGS)
    if any(not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 3 for v in vals):
        raise SliceChoiceRefused(f"the ratings of {what} are {', '.join(RATINGS)}, each an integer 1-3 "
                                 f"({RATING_SCALES}); got {dict(zip(RATINGS, vals))}")
    return vals


def _judgement_key(r, rank: int) -> tuple:
    """A full read's judgement order: the rating product (high first), then plausibility, then the score rank; an unrated
    survivor (an integer screen) sorts after every rated one."""
    if r is None:
        return (1, 0, 0, rank)
    return (0, -(r[0] * r[1] * r[2]), -r[0], rank)


#: falsification phrases that assert an unchecked assumption instead of examined evidence.
UNGROUNDED = (re.compile(r"\blibrary code\b", re.I), re.compile(r"\bsingle-?threaded\b", re.I),
              re.compile(r"\bprobably\b", re.I), re.compile(r"\blikely\b", re.I),
              re.compile(r"\bpresumably\b", re.I), re.compile(r"\bassum(?:ed|ing)\b", re.I))


def _refuse_ungrounded(what: str, reason: str) -> None:
    """Refuse a falsified verdict whose reason hedges instead of citing what was examined."""
    for pat in UNGROUNDED:
        hit = pat.search(reason)
        if hit:
            raise SliceChoiceRefused(
                f"falsified {what}: {hit.group(0)!r} is an unchecked assumption, not examined evidence: "
                "say what was checked (a function, file, or line) or drop the claim")


def _run_stamp(root) -> dict:
    """``{"run_at": <entry.json at>}`` for a choice record made inside a begun run, else ``{}``.

    The owed feed tells runs apart by it, so its page turns once per run rather than once per record. An
    unreadable entry record does not block the choice: the record goes unstamped and the feed counts it as a
    run of its own (the feed itself refuses that entry record when it reads the boundary)."""
    from ..errors import StateTreeRefused
    from .refutations import run_started_at
    try:
        at = run_started_at(root)
    except StateTreeRefused:
        return {}
    return {} if at is None else {"run_at": at}


def choose_slices(root: str | Path, chosen: list[str], skipped: list[dict], own: list[dict] | None = None,
                  companions: list | None = None, over_budget_reason: str | None = None,
                  screened: list[dict] | None = None, below_screen_reason: str | None = None,
                  below_budget_reason: str | None = None, reserved_override_reason: str | None = None,
                  scope: str | None = None) -> dict:
    """Record the agent's choice. Refuses unless, in each track (race, pattern), every proposal ranked above
    the lowest-ranked chosen one of that track is chosen or skipped with a non-empty reason. Writes
    ``<id>.yaml`` per chosen slice and appends a record to ``choices.jsonl``.

    ``scope`` is ``"full"`` (the default) or ``"scoped"``: a scoped screen. Scoped keeps
    the two load-bearing rules — every chosen proposal is a screened survivor, and the floor quota (5
    screened low-history proposals per track) — and drops the top-of-track blanket, so screening costs
    verdicts for the choice plus the floor instead of the top 50/50/25. Everything else goes through the
    below-screen machinery and is recorded as scoped debt (``scoped: true`` beside ``below_screen: true``,
    and ``"scope": "scoped"`` on the record), for a later full read to collect. Screened survivors the
    choice does not model still need explicit skips (read and deferred is not unread debt). Scoped
    contradicts a full read (nothing is left below) and a disabled screen (nothing to scope).

    ``screened`` is the falsification screen (module docstring, "Screen"): ``{id, verdict, reason}`` per
    proposal, verdict ``survivor`` or ``falsified``. Every proposal in the top ``screen_slices`` of its track
    (the budgeted default 50 scales: top 10%, floor 50) must carry one with a non-empty reason; every chosen
    proposal must be a screened survivor; a falsified verdict with a reason counts as skipped.
    ``screen_slices: 0`` in the policy disables the screen.

    ``own`` adds slices the proposals do not contain, each ``{description, functions, property, reason}``:
    an agent's own reading can find fixes the proposer missed (and the reverse), so the proposer
    adds candidates and does not replace judgement. Own slices use budget, so the top scored-track proposals
    they displace (as many as the scored-track proposals chosen plus the own slices) must be chosen or skipped
    with a reason too.

    ``companions`` is a list of pairs ``[a, b]`` of linked proposals modelled in one spec (a shared function,
    writer or state item, or a join; module docstring, "Choosing"). Pairs may chain into one group. Every
    member is chosen; only the highest-ranked member of a group raises its track's bar.

    The budget (module docstring, "Budget"): a companion group is one slot. More slots than ``depth_slices``
    are refused unless ``over_budget_reason`` says why; the reason is recorded. The primary gate is
    eligibility: every depth-eligible proposal (score at/above ``depth_threshold``, or the
    discounted kin of an eligible one) must be chosen, skipped with a reason, or screened-falsified
    with a reason; a discounted kin may be skipped as ``kin of <representative id>`` (validated
    strictly); choosing a below-threshold proposal needs ``over_budget_reason``, unless it is a
    screened survivor (surviving falsification substitutes for score). A skip may name
    ``folded_into`` (a chosen proposal id, validated strictly): the claim that the chosen slice
    covers it, which the review later falsifies when its specs cite nothing of it.

    ``below_screen_reason`` is one reason for every depth-eligible
    scored- and pattern-track proposal below the screen (track rank over the effective ``screen_slices`` depth)
    that is not chosen, skipped or screened (the ones the gate asks for): each is recorded in
    ``skipped`` with that reason and ``below_screen: true``, so the debt stays per
    proposal. It never accounts for a proposal inside the screen and is not a screen verdict; it is refused when the
    screen is disabled, and when it is empty or cites kinship. (Otherwise readers end up writing thousands of such skips by script.)

    A full read (``screen_slices: all``) screens every
    scored- and pattern-track proposal, and then: every survivor carries ``plausibility``, ``consequence`` and
    ``exposure`` (1-3, ``RATING_SCALES``); the falsified verdicts first by the SHA-1 of their id
    (``SECOND_READ_SHARE`` of them, rounded up) each carry ``second: {verdict, reason}`` from another reader, and a
    second ``survivor`` (with its ratings) overturns the first; the bar applies to the survivors in judgement order
    (rating product, then plausibility, then rank) instead of track rank; and ``below_budget_reason`` is one reason
    for every unchosen survivor below that bar. With ``depth_fraction`` in the policy the budget is
    ``max(depth_slices, ceil(depth_fraction * survivors))``, capped by ``depth_max``. With policy
    ``reserved_severity_slot`` a full read reserves one slot for the most severe survivor (consequence
    desc, then product asc, the most severe survivor least likely chosen otherwise): the choice is refused
    unless it is chosen or ``reserved_override_reason`` says why its consequence rating is wrong (recorded)."""
    if scope not in (None, "full", "scoped"):
        raise SliceChoiceRefused(f"scope is 'full' (the default) or 'scoped' (a scoped screen); got {scope!r}")
    scoped = scope == "scoped"
    d = slices_dir(root)
    p = d / "proposals.json"
    if not p.exists():
        raise SliceChoiceRefused(f"no proposals at {p}: call propose_slices first")
    data = json.loads(p.read_text(errors="replace"))
    ranked = _tracked(data)
    whole = [x for x in _whole_tracks(data) if x["id"] not in {r["id"] for r in ranked}]
    by_id = {x["id"]: x for x in ranked + whole}
    chosen = list(chosen or [])
    own = list(own or [])
    for o in own:
        if not isinstance(o, dict) or not all(str(o.get(k) or "").strip() for k in ("description", "property",
                                                                                     "reason")) \
                or not o.get("functions"):
            raise SliceChoiceRefused("each own slice is {description, functions, property, reason}, all non-empty; "
                                     f"got {o!r}")
    pairs: list[list[str]] = []
    for c in companions or []:
        if not isinstance(c, (list, tuple)) or len(c) != 2 or not all(isinstance(x, str) for x in c) or c[0] == c[1]:
            raise SliceChoiceRefused(f"each companion entry is a pair [id_a, id_b] of two proposal ids; got {c!r}")
        pairs.append(list(c))
    for a, b in pairs:
        for x in (a, b):
            if x in by_id and x not in chosen:
                chosen.append(x)
    if not chosen and not own:
        raise SliceChoiceRefused("choose at least one slice")
    skips: dict[str, str] = {}
    folded: dict[str, str] = {}
    for s in skipped or []:
        if not isinstance(s, dict) or "id" not in s:
            raise SliceChoiceRefused(f"each skip is {{id, reason}}; got {s!r}")
        skips[s["id"]] = str(s.get("reason") or "").strip()
        if s.get("folded_into") is not None:
            tgt = str(s["folded_into"]).strip()
            if tgt not in by_id:
                raise SliceChoiceRefused(f"skip of {s['id']} folds into {tgt}, which is not a proposal id")
            if tgt not in chosen:
                raise SliceChoiceRefused(f"skip of {s['id']} folds into {tgt}, which is not chosen: "
                                         f"a fold-in claim needs a modelled target")
            folded[s["id"]] = tgt
    screen: dict[str, tuple[str, str]] = {}
    ratings: dict[str, tuple[int, int, int]] = {}
    seconds: dict[str, tuple] = {}
    for s in screened or []:
        if not isinstance(s, dict) or "id" not in s:
            raise SliceChoiceRefused(f"each screen verdict is {{id, verdict, reason}}; got {s!r}")
        verdict = str(s.get("verdict") or "").strip()
        if verdict not in ("survivor", "falsified"):
            raise SliceChoiceRefused(f"the screen verdict for {s['id']} is 'survivor' or 'falsified'; "
                                     f"got {s.get('verdict')!r}")
        reason = str(s.get("reason") or "").strip()
        if verdict == "falsified":
            _refuse_ungrounded(s["id"], reason)
        screen[s["id"]] = (verdict, reason)
        if any(k in s for k in RATINGS):
            ratings[s["id"]] = _ratings(s, s["id"])
        if s.get("second") is not None:
            sec = s["second"]
            sv = str(sec.get("verdict") or "").strip() if isinstance(sec, dict) else ""
            if sv not in ("survivor", "falsified") or not str(sec.get("reason") or "").strip():
                raise SliceChoiceRefused(f"the second read of {s['id']} is {{verdict, reason}}, verdict 'survivor' or "
                                         f"'falsified', reason non-empty; got {sec!r}")
            if sv == "falsified":
                _refuse_ungrounded(s["id"] + " (second read)", str(sec["reason"]).strip())
            seconds[s["id"]] = (sv, str(sec["reason"]).strip(),
                                _ratings(sec, s["id"] + " (second read)") if sv == "survivor" else None)
    unknown = sorted((set(chosen) | set(skips) | set(screen) | {x for pr in pairs for x in pr}) - set(by_id))
    if unknown:
        raise SliceChoiceRefused(f"unknown proposal ids {unknown}: they are not in {p}; propose again")
    both = sorted(set(chosen) & set(skips))
    if both:
        raise SliceChoiceRefused(f"{both} are both chosen and skipped")
    budget = data.get("budget") or _budget(Path(root))
    limit = budget.get("depth_slices")
    depth = budget.get("screen_slices")
    if depth is None:
        from .policy import Policy
        depth = Policy().screen_slices          # proposals written before the screen existed: the default screen
    full = depth == SCREEN_ALL
    if scoped and full:
        raise SliceChoiceRefused("a full read (screen_slices: all) screens every proposal: scope='scoped' does "
                                 "not apply (there is nothing below the screen to owe)")
    if scoped and not depth:
        raise SliceChoiceRefused("the screen is disabled (screen_slices=0): scope='scoped' does not apply "
                                 "(there is no screen to scope)")
    sizes = {t: sum(1 for x in ranked if x["track"] == t) for t in (SCORED, PATTERN)}
    depths = {t: _scaled_depth(depth, sizes[t]) for t in (SCORED, PATTERN)} if depth and not full else {}
    struct_all = [x for x in whole if x["track"] == STRUCTURAL]
    sraw = budget.get("structural_screen_slices", SCREEN_ALL)   # proposals predating scored structural: all
    sdepth = min(len(struct_all), STRUCTURAL_SCREEN_CAP) if sraw == SCREEN_ALL else (sraw or 0)
    if sdepth and not full:
        depths[STRUCTURAL] = sdepth
    if scoped:
        # a scoped screen: no top-of-track blanket (the floor quota and the chosen rule still apply in
        # _refuse_unscreened); every eligible proposal lands below it, into the below-screen blanket
        depths = {t: 0 for t in depths}
    if below_budget_reason is not None and not full:
        raise SliceChoiceRefused("below_budget_reason needs a full read (screen_slices: all); below the screen use "
                                 "below_screen_reason")
    if full and below_screen_reason is not None:
        raise SliceChoiceRefused("a full read (screen_slices: all) leaves nothing below the screen: below_screen_reason "
                                 "does not apply (below_budget_reason covers survivors below the judgement bar)")
    reserved_on = bool(full and budget.get("reserved_severity_slot"))
    if reserved_override_reason is not None and not reserved_on:
        raise SliceChoiceRefused("reserved_override_reason needs a full read with policy reserved_severity_slot: "
                                 "without the reserved slot there is nothing to override")
    overturned = []
    if full:
        falsified = sorted((k for k, (v, _) in screen.items() if v == "falsified"),
                           key=lambda k: hashlib.sha1(k.encode()).hexdigest())
        sample = falsified[:math.ceil(SECOND_READ_SHARE * len(falsified))]
        owed = [k for k in sample if k not in seconds]
        if owed:
            raise SliceChoiceRefused(f"a full read re-reads {len(sample)} of the {len(falsified)} falsified verdicts "
                                     f"(the first {SECOND_READ_SHARE:.0%} by the SHA-1 of their id) with another reader, "
                                     f"as screened[...].second = {{verdict, reason}} (a 'survivor' with its ratings: "
                                     f"{RATING_SCALES}); owed: {', '.join(owed)}")
        for k in sample:
            sv, sr, sratings = seconds[k]
            if sv == "survivor":                    # the false-positive ruling: a disagreement keeps the proposal
                screen[k] = ("survivor", f"{sr} (second read; the first read falsified it: {screen[k][1]})")
                ratings[k] = sratings
                overturned.append(k)
        unrated = sorted((k for k, (v, _) in screen.items() if v == "survivor" and k not in ratings),
                         key=lambda k: by_id[k]["rank"])
        if unrated:
            raise SliceChoiceRefused(f"a full read rates every survivor ({', '.join(RATINGS)}, each 1-3: "
                                     f"{RATING_SCALES}); unrated: {', '.join(unrated)}")
    survivors = sorted((k for k, (v, _) in screen.items() if v == "survivor"),
                       key=lambda k: _judgement_key(ratings.get(k), by_id[k]["rank"]))
    jplace = {k: i for i, k in enumerate(survivors, 1)}
    if budget.get("depth_fraction"):
        limit = max(limit or 0, math.ceil(budget["depth_fraction"] * len(survivors)))
        if budget.get("depth_max"):
            limit = min(limit, budget["depth_max"])
    threshold = _choice_threshold(data)
    elig = {x["id"]: (bool(x["eligible"]) if "eligible" in x else (x.get("score") or 0) >= threshold)
            for x in ranked + struct_all}
    reps = {x["id"] for x in ranked if elig[x["id"]]}   # snapshot: the exemption is one hop
    for x in ranked:      # kin exemption (flagged on new files; recomputed for old ones)
        if x["id"] in reps:
            for k in x.get("discounted_kin") or []:
                if k.get("id") in elig:
                    elig[k["id"]] = True
    blanket: list[str] = []
    if below_screen_reason is not None:
        why = str(below_screen_reason).strip()
        if not depth:
            raise SliceChoiceRefused("below_screen_reason needs the screen, and it is disabled (screen_slices=0): "
                                     "skip each proposal with its own reason")
        if not why or _KIN_CITE.match(why):
            raise SliceChoiceRefused("below_screen_reason is one non-empty reason for the proposals below the screen "
                                     "(not a 'kin of <id>' citation, which names one representative)")
        for x in ranked + struct_all:
            if (x["track"] in depths and x["track_rank"] > depths[x["track"]] and elig.get(x["id"])
                    and x["id"] not in chosen and x["id"] not in skips and x["id"] not in screen):
                skips[x["id"]] = why
                blanket.append(x["id"])
    if depth or STRUCTURAL in depths:
        _refuse_unscreened(ranked + struct_all, by_id, chosen, screen,
                           _screen_depth(depth) if full else depths)
    links: list[dict] = []
    uf = _UF()
    for a, b in pairs:
        how = _companion_link(by_id[a], by_id[b])
        if not how:
            raise SliceChoiceRefused(
                f"companions {a} and {b} are not linked: they share no function, writer or state item, neither "
                f"waits on (joins) a thread or context that runs the other's functions, and no function of one "
                f"calls a function of the other directly. Neither proposal's functions or writers, accesses "
                f"(including start-/process-shared), waits, or calls overlap; if a reader was linked after "
                f"this file was written, regenerate proposals; choose them separately")
        ta, tb = by_id[a]["track"], by_id[b]["track"]
        if (ta == STRUCTURAL) != (tb == STRUCTURAL):
            raise SliceChoiceRefused(
                f"companions {a} and {b} span the structural track and a temporal track: one spec cannot be "
                f"both Alloy and TLA+; choose them separately")
        links.append({"pair": [a, b], "how": how})
        uf.union(a, b)
    groups: dict[str, list[str]] = {}
    for x in sorted({x for pr in pairs for x in pr}, key=lambda x: by_id[x]["rank"]):
        groups.setdefault(uf.find(x), []).append(x)
    exempt: dict[str, str] = {}                     # every member but the highest-ranked -> that member
    for members in groups.values():
        for lo in members[1:]:
            exempt[lo] = members[0]
    counted = [c for c in chosen if c not in exempt]
    grouped = {x for ms in groups.values() for x in ms}
    slots = len(groups) + sum(1 for c in chosen if c not in grouped) + len(own)
    s_groups = [ms for ms in groups.values() if by_id[ms[0]]["track"] == STRUCTURAL]
    s_slots = len(s_groups) + sum(1 for c in chosen
                                  if c not in grouped and by_id[c]["track"] == STRUCTURAL)
    s_limit = budget.get("structural_depth_slices", 2)      # proposals predating scored structural
    reason = str(over_budget_reason or "").strip()
    over = isinstance(limit, int) and (slots - s_slots) > limit
    s_over = isinstance(s_limit, int) and s_slots > s_limit
    # the bar, per track: everything above the lowest counted choice of the track; in the scored track, at least
    # the top (scored-track proposals chosen + own slices) proposals
    bars: dict[str, int] = {}
    for t in (SCORED, PATTERN, SEQUENTIAL, STRUCTURAL):
        mine = [by_id[c]["track_rank"] for c in counted if by_id[c]["track"] == t]
        bar = max(mine, default=0)
        if t == SCORED and own:
            bar = max(bar, len(mine) + len(own) + 1)
        if t in (SCORED, PATTERN) or bar:
            bars[t] = bar
    jbar = 0
    budget_skips: list[str] = []
    if full:                     # a full read: the bar follows the judgement order, not the track rank
        mine = [jplace[c] for c in counted if c in jplace]
        jbar = max(max(mine, default=0), (len(mine) + len(own) + 1) if own else 0)
        bars = {t: 0 for t in bars}
        if below_budget_reason is not None:
            why = str(below_budget_reason).strip()
            if not why or _KIN_CITE.match(why):
                raise SliceChoiceRefused("below_budget_reason is one non-empty reason for the survivors below the "
                                         "judgement bar (not a 'kin of <id>' citation)")
            for k in survivors:
                if jplace[k] > jbar and k not in chosen and k not in skips:
                    skips[k] = why
                    budget_skips.append(k)
        above = [f"judgement #{jplace[k]} {k}" for k in survivors if jplace[k] < jbar and k not in chosen
                 and not skips.get(k)]
        if above:
            raise SliceChoiceRefused(f"a full read applies the bar in judgement order: these survivors rank above your "
                                     f"lowest chosen survivor (judgement #{jbar}) but are neither chosen nor skipped "
                                     f"with a reason: {', '.join(above)} (below_budget_reason never covers them)")
    reserved_pick, reserved_override = None, None
    if reserved_on:
        ordered = sorted(survivors, key=lambda k: (-ratings[k][1],
                                                  ratings[k][0] * ratings[k][1] * ratings[k][2],
                                                  ratings[k][0], by_id[k]["rank"]))
        reserved_pick = ordered[0] if ordered else None
        if reserved_pick is not None and reserved_pick not in chosen:
            why = str(reserved_override_reason or "").strip()
            if not why:
                p, c, e = ratings[reserved_pick]
                raise SliceChoiceRefused(
                    f"the reserved severity slot (policy reserved_severity_slot) goes to the most severe "
                    f"survivor: {reserved_pick} (consequence {c}, plausibility {p}, exposure {e}, judgement "
                    f"#{jplace[reserved_pick]}), which is not chosen. Choose it (swap within budget as usual), "
                    f"or pass reserved_override_reason saying why its consequence rating is wrong")
            reserved_override = why
    # a falsified screen verdict counts as skipped (an explicit skip entry wins over it)
    eff = {k: v for k, (verdict, v) in screen.items() if verdict == "falsified"}
    eff.update(skips)
    for sid, why in skips.items():          # a cluster-skip cites its representative strictly
        m = _KIN_CITE.match(why or "")
        if not m:
            continue
        rep = m.group(1)
        if rep not in by_id:
            raise SliceChoiceRefused(f"skip of {sid} cites kinship with {rep}, which is not a proposal id")
        if not elig.get(rep):
            raise SliceChoiceRefused(f"skip of {sid} cites kinship with {rep}, which is not depth-eligible: "
                                     f"a cluster-skip cites an eligible representative")
        if not any(k.get("id") == sid for k in by_id[rep].get("discounted_kin") or []):
            raise SliceChoiceRefused(f"skip of {sid} cites kinship with {rep}, but {rep} does not list it as "
                                     f"discounted kin: skip with a plain reason instead")
        if rep not in chosen and not eff.get(rep):
            raise SliceChoiceRefused(f"skip of {sid} cites kinship with {rep}, which is itself unaccounted: "
                                     f"choose {rep}, or skip it with a reason, too")
    survived = {k for k, (verdict, _v) in screen.items() if verdict == "survivor"}
    # screened survivors bypass the threshold: surviving falsification substitutes for score (b1)
    below = sorted(c for c in chosen if not elig.get(c) and c not in survived
                   and by_id[c]["track"] != SEQUENTIAL)  # scored tracks share the threshold; sequential stays unscored
    bypassed = sorted(c for c in chosen if not elig.get(c) and c in survived
                      and by_id[c]["track"] != SEQUENTIAL)

    missing, unexplained = [], []
    for x in ranked + whole:
        if x["id"] in chosen or (x["track_rank"] >= bars.get(x["track"], 0) and not elig.get(x["id"])):
            continue
        tag = f"{x['track']} #{x['track_rank']} {x['id']}"
        if x["track_rank"] >= bars.get(x["track"], 0):
            tag += " (depth-eligible)"
        if x["id"] not in eff:
            missing.append(tag)
        elif not eff[x["id"]]:
            unexplained.append(tag)
    lowest_proposal = max((by_id[c]["rank"] for c in chosen), default=None)
    lowest = bars[SCORED]
    need = []
    if over and not reason:
        need.append(_over_budget_text(slots - s_slots, limit, len(groups) - len(s_groups), len(own)))
    if s_over and not reason:
        need.append(f"{s_slots} structural slots chosen against structural_depth_slices = {s_limit} "
                    f"({len(s_groups)} companion group(s), one slot each; every other chosen structural "
                    f"proposal one each). Choose fewer, or pass over_budget_reason saying why this first "
                    f"look needs more structural depth; the reason is recorded")
    if below and not reason:
        need.append(_below_threshold_text(below, threshold))
    if need and not (missing or unexplained):
        raise SliceChoiceRefused("; ".join(need))
    if missing or unexplained:
        parts = []
        bar_tags = [t for t in missing if not t.endswith(" (depth-eligible)")]
        elig_tags = [t for t in missing if t.endswith(" (depth-eligible)")]
        if bar_tags:
            own_txt = (f"; {len(own)} own slice(s) displace scored-track proposals, so the scored track's top "
                       f"{bars[SCORED] - 1} must be accounted for" if own else "")
            struct_txt = (f", structural track #{bars[STRUCTURAL]}" if bars.get(STRUCTURAL) else "")
            parts.append(f"ranked above your lowest chosen proposal of its track (scored track #{bars[SCORED]}, "
                         f"pattern track #{bars['pattern']}{struct_txt}){own_txt}, but neither chosen nor skipped: "
                         f"{', '.join(bar_tags)}")
        if elig_tags:
            shown = ", ".join(elig_tags[:5])
            if len(elig_tags) > 5:
                shown += f", and {len(elig_tags) - 5} more"
            parts.append(f"eligible for depth (score >= {threshold}) below your lowest chosen proposal of "
                         f"their track, but neither chosen nor skipped: {shown}")
        if unexplained:
            parts.append(f"skipped without a reason: {', '.join(unexplained)}")
        parts.extend(need)
        raise SliceChoiceRefused("; ".join(parts) + ". Choose each, or skip it with a reason (the reason is "
                                 "recorded; a docstring's claim is something to test, not a reason to skip). The bar "
                                 "applies within each track; a proposal modelled in one spec with a chosen one can "
                                 "be named in companions instead; a discounted kin may be skipped as "
                                 "'kin of <representative id>'")
    loop_notes = _loop_skip_notes(by_id, eff)
    below_set = set(blanket)
    budget_set = set(budget_skips)
    written = []
    for cid in chosen:
        x = by_id[cid]
        doc = {"id": cid, "rank": x["rank"], "track": x["track"], "track_rank": x["track_rank"],
               **({"companion_of": exempt[cid]} if cid in exempt else {}),
               "score": x["score"], "why": x["why"],
               "properties": x["properties"], "meta_patterns": x.get("meta_patterns", []),
               "state": x["state"], "functions": x["functions"],
               "writers": x["writers"], "modules": x["modules"], "needs_composition": x["needs_composition"],
               "contexts": x["contexts"], "sharing_questions": x["sharing_questions"], "gil": x["gil"],
               "hints": x.get("hints", []), "structure": x.get("structure", {}),
               **({"readers": x["readers"]} if x.get("readers") else {}),
               **({"open_questions": x["open_questions"]} if x.get("open_questions") else {}),
               "signals": [{k: s[k] for k in ("kind", "source", "detail", "effect", "label")} for s in x["signals"]]}
        out = d / f"{cid}.yaml"
        out.write_text(yaml.safe_dump(doc, sort_keys=False, width=110))
        written.append(str(out))
    for i, o in enumerate(own, 1):
        oid = "own-" + hashlib.sha256(json.dumps(o, sort_keys=True).encode()).hexdigest()[:10]
        out = d / f"{oid}.yaml"
        out.write_text(yaml.safe_dump({"id": oid, "origin": "agent", **o}, sort_keys=False, width=110))
        written.append(str(out))
    record = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **_run_stamp(root),
              "proposals_written": data.get("written"),
              "chosen": [{"id": c, "rank": by_id[c]["rank"], "track": by_id[c]["track"],
                          "track_rank": by_id[c]["track_rank"]} for c in chosen],
              "skipped": [{"id": k, "rank": by_id[k]["rank"], "reason": v,
                           **({"below_screen": True} if k in below_set else {}),
                           **({"scoped": True} if scoped and k in below_set else {}),
                           **({"below_budget": True} if k in budget_set else {}),
                           **({"folded_into": folded[k]} if k in folded else {})}
                          for k, v in skips.items()],
              "screen": [{"id": k, "rank": by_id[k]["rank"], "track": by_id[k]["track"],
                          "track_rank": by_id[k]["track_rank"], "verdict": v, "reason": r,
                          **(dict(zip(RATINGS, ratings[k])) if k in ratings else {}),
                          **({"second": {"verdict": seconds[k][0], "reason": seconds[k][1]}} if k in seconds else {})}
                         for k, (v, r) in sorted(screen.items(), key=lambda kv: by_id[kv[0]]["rank"])],
              "own": own,
              # the code each screened proposal was read on, so a later run can tell whether it changed
              "code_hashes": {k: by_id[k]["code_hash"] for k in screen if by_id[k].get("code_hash")},
              # the lowest-ranked PROPOSAL chosen, by score rank (None when only own slices are chosen); own slices
              # are counted separately, and every scored-track proposal with a track rank above accounted_above_rank
              # needed a choice or a skip (the pattern track's bar is under "tracks")
              "lowest_chosen_rank": lowest_proposal, "own_slices": len(own),
              "accounted_above_rank": lowest,
              # per track: every proposal of the track ranked (track_rank) above this needed a choice or a skip
              "tracks": {t: {"accounted_above_track_rank": b} for t, b in bars.items()},
              "companions": [{"chosen": hi, "companion": lo} for lo, hi in exempt.items()],
              "companion_groups": [{"members": ms, "counted": ms[0], "slots": 1} for ms in groups.values()],
              "companion_links": links,
              "budget": {"depth_slices": limit, "depth_threshold": threshold, "screen_slices": depth,
                         "structural_depth_slices": s_limit,
                         "structural_screen_slices": budget.get("structural_screen_slices", SCREEN_ALL),
                         "floor_quota": FLOOR_QUOTA, "slots": slots, "counting": SLOT_RULE,
                         "eligible": sum(1 for e in elig.values() if e),
                         "eligible_accounted": sum(1 for i, e in elig.items()
                                                  if e and (i in chosen or (i in eff and eff[i]))),
                         "over_budget": over, "over_budget_reason": reason if over else None,
                         "structural_over_budget": s_over,
                         "structural_over_budget_reason": reason if s_over else None,
                         "below_threshold_chosen": below,
                         "below_threshold_reason": reason if below else None,
                         "below_threshold_survivors": bypassed}}
    if scoped:
        record["scope"] = "scoped"
    if blanket:
        record["below_screen"] = {"reason": skips[blanket[0]], "count": len(blanket)}
    if budget.get("depth_fraction") or full:
        record["budget"].update({"survivors": len(survivors), **{k: budget[k] for k in ("depth_fraction", "depth_max")
                                                                 if budget.get(k)}})
    if full or ratings:
        record["judgement"] = [{"id": k, "place": jplace[k], **(dict(zip(RATINGS, ratings[k])) if k in ratings else {})}
                               for k in survivors]
    if full:
        record["second_reads"] = {"sampled": sorted(k for k in seconds if k in screen),
                                  "agreed": sum(1 for x in seconds.values() if x[0] == "falsified"),
                                  "overturned": overturned}
    if reserved_on:
        record["budget"]["reserved_severity_slot"] = True
        if reserved_pick is not None:
            record["reserved_slot"] = {"pick": reserved_pick, "chosen": reserved_pick in chosen,
                                       "override_reason": reserved_override}
    if budget_skips:
        record["below_budget"] = {"reason": skips[budget_skips[0]], "count": len(budget_skips)}
    if loop_notes:
        record["loop_skip_notes"] = loop_notes
    with (d / "choices.jsonl").open("a") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    out = {"chosen": written, "record": record, "budget": record["budget"]}
    if loop_notes:
        out["notes"] = loop_notes
    return out


# a skip of a one-loop project-loop proposal whose reason is the item's sharing question
# or "ordering only" rests on a misreading: the sharing question gates the thread signals, and an ordering of whole
# callbacks on one loop is a bug class of its own. The skip is still accepted and recorded (the choice is the agent's);
# the result says why the reason does not rule the ordering out, so the report can say it was not examined
_ORDERING_ONLY = re.compile(r"ordering only|only (?:the |whole[- ]callback )?order|order(?:ing)? of whole callbacks|"
                            r"whole[- ]callback order|no suspension|ordering of whole", re.I)
_LOOP_LABEL = re.compile(r"one event loop: project loop (loop:\S+)")


def _loop_skip_notes(by_id: dict, skips: dict) -> list[str]:
    notes = []
    for k, reason in sorted(skips.items(), key=lambda kv: by_id[kv[0]]["rank"]):
        x = by_id[k]
        loops = sorted({m.group(1) for s in x.get("signals", []) for m in [_LOOP_LABEL.match(s.get("label") or "")]
                        if m})
        if not loops:
            continue
        own_q = {q.get("id") for q in x.get("sharing_questions", [])}
        cited = sorted(set(re.findall(r"\bQ\d+\b", reason)) & own_q)
        if not cited and not _ORDERING_ONLY.search(reason):
            continue
        why = (f"{', '.join(cited)} {'is' if len(cited) == 1 else 'are'} about two user threads (the thread signals) "
               f"and do{'es' if len(cited) == 1 else ''} not gate it" if cited else
               "an ordering of whole callbacks is the bug class itself, not a weaker race")
        notes.append(f"{k} (rank {x['rank']}) has a one-loop ordering signal on "
                     f"{', '.join(l[len('loop:'):] for l in loops)}: {why}. A callback running between two callbacks "
                     f"of one object (a timer, or another connection's) is a bug on one thread, modelled with "
                     f"`\\* @loop {loops[0][len('loop:'):]}: <threads>`. The skip is recorded; if it stands, the "
                     f"report should say this ordering was not examined.")
    return notes


def _choice_threshold(data: dict) -> float:
    """The depth threshold for this choice: the budget recorded with the proposals, else the default
    (proposals written before the threshold existed carry none: the default, like the screen default)."""
    t = (data.get("budget") or {}).get("depth_threshold")
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return DEPTH_THRESHOLD
    return float(t)


_KIN_CITE = re.compile(r"^\s*kin of\s+(sl-[0-9a-f]{10})\b", re.I)


def _below_threshold_text(below: list[str], threshold: float) -> str:
    shown = ", ".join(below[:5]) + (f", and {len(below) - 5} more" if len(below) > 5 else "")
    n = len(below)
    return (f"{n} chosen {'proposal' if n == 1 else 'proposals'} below the depth threshold "
            f"(score < {threshold}): {shown}. Choose at/above the threshold instead, or pass "
            f"over_budget_reason saying why this first look needs below-threshold depth; the reason "
            f"is recorded")


def _over_budget_text(slots: int, limit: int, groups: int, own: int) -> str:
    return (f"{slots} slots chosen against depth_slices = {limit} ({groups} companion group(s), one slot each; "
            f"{own} own slice(s), one each; every other chosen proposal one each). Choose fewer, or pass "
            f"over_budget_reason saying why this first look needs more; the reason is recorded")
