"""The project-loop ordering signal's weight.

A project-loop ordering candidate (two callbacks of one structurally detected loop) used to be scored like an asyncio
one-loop candidate with no window: 3.0 x 0.5 ("no-window") x same-code x S. Callbacks are synchronous, so they never
have a window; the missing window is what makes the pair an ordering bug, not a reason to doubt it. The signal is now
3.0 x same-code x S. Asyncio one-loop candidates keep their factors. Fixtures are written to ``tmp_path`` and read
statically, never run.

Reverted: a counterfactual measurement showed the change gained 2-3 places for targets inside loop
slices and cost 6-13 for targets outside them, and did not change what users chose; the no-window factor is back,
and this test now pins it."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey import slices
from deixon_engine.survey.slices import propose_slices

from test_project_loops_204a import HUB, TRANSPORT

SAME = "every conflicting pair is the same code reached from two contexts"


def _run(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    index = build_index(str(root))
    facts = concurrency_facts(index)
    return facts, propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)


def _signal(props, source):
    return next(s for p in props for s in p.signals if s.source == source)


def test_a_project_loop_ordering_signal_keeps_the_no_window_factor(tmp_path):
    facts, props = _run(tmp_path, {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/transport/__init__.py": "",
                                   "pkg/loop/hub.py": HUB, "pkg/transport/redis.py": TRANSPORT})
    (c,) = [c for c in facts.loop_candidates if c.state.endswith("Poller._fd_to_chan")]
    assert c.gil == "no-window"                       # the factor that no longer applies
    s = slices._Structure(facts).of(c.state, c)["factor"]
    same = slices.SAME_CODE_FACTOR if SAME in c.notes else 1.0
    sig = _signal(props, f"concurrency_facts project-loop ordering {c.state}")
    # the no-window factor is restored; it stays at BORROWED_HALF for the
    # loop site while GIL no-window verdicts go to 1.0
    assert sig.contribution == round(3.0 * slices.BORROWED_HALF * same * s, 4)


# two asyncio tasks on one loop write ``_state``, and no access is followed by a write in the same function: a
# one-loop candidate judged "no-window" by the asyncio rules
ASYNCIO = """\
    import asyncio


    class Worker:
        def __init__(self):
            self._state = {}
            self._t1 = asyncio.ensure_future(self._a())
            self._t2 = asyncio.ensure_future(self._b())

        async def _a(self):
            while True:
                await asyncio.sleep(1)
                self._state = {"k": 1}

        async def _b(self):
            while True:
                await asyncio.sleep(1)
                self._state = {}
"""


def test_an_asyncio_one_loop_no_window_signal_is_unchanged(tmp_path):
    facts, props = _run(tmp_path, {"pkg/__init__.py": "", "pkg/w.py": ASYNCIO})
    (c,) = [c for c in facts.candidates if c.state.endswith("Worker._state")]
    assert c.one_loop and c.gil == "no-window" and not facts.loop_candidates
    base = slices.W_RACE_CROSS if c.kind == "cross-context" else slices.W_RACE_CALLER
    s = slices._Structure(facts).of(c.state, c)["factor"]
    same = slices.SAME_CODE_FACTOR if SAME in c.notes else 1.0
    sig = _signal(props, f"concurrency_facts candidate {c.state}")
    # the loop's no-window factor stays 0.5 while threads verdicts go to 1.0
    assert sig.contribution == round(base * slices.ONE_LOOP_NOWINDOW * same * s, 4)
