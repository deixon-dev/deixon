"""What happens when an outside input is unavailable (requirements mode).

The existing question kinds read behaviour the model has: instances it allows, steps it forbids, traces it
produces. An outside value modelled as always available (a database connection that always opens, a payment that
always goes through) is a branch the model lacks, so none of them points at it. Which steps depend on an outside outcome is judgement, so the agent tags them
(``@input name: words``); the mechanism asks and checks:

- an ``@input`` with no answered question is an ``unknown-input`` finding that gives the exact question and choices.
  The question's id is fixed by its text (``question_id``), so the answer is found from the tag alone, and a
  reworded question stays open;
- an answer of Stop or Wait (or the person's own words) needs a step tagged ``@unknown name`` that fires in a
  checked run; its acceptance scenario is exported like every ``@req`` action's, so the person reads what it does;
- an answer of Go ahead needs no step, and a spec that has one says more than the person did.

Answers come as every refine question's do: elicitation, or the driver envelope (pinned: backed only).

Step 3: agents can read the tag's instruction and write none, and
the gate cannot see a missing tag. So a spec whose Next has ``@req`` steps must either tag
an ``@input`` or declare ``@inputs none: <why>`` on Next; until then ``inputs-undeclared`` holds ``done``, and its
text puts the question to the agent step by step. A "none" is reported (``summary``) so the person sees the claim.

Step 4: agents can write wrong "none"s that nobody sees. So any declaration, a "none" or the list of tagged inputs, is put to the person as an ``inputs-confirm``
question, and ``done`` holds until they confirm it; any other answer goes back to the agent to tag.

Step 5: agents can pass with one summary "none" the
driver confirms, without weighing each step. So every ``@req`` step of Next says for itself: ``@input``,
``@unknown``, ``@local: <why>`` or ``@actor <who>``; until each does, ``inputs-undeclared`` holds ``done``
and names the steps left. Actor steps draw no ``unknown-input`` question: one ``inputs-confirm`` covers
every actor's claim instead.

Agents can hide an input in an ``@local`` why the
confirm never quotes, so the driver confirms "Nothing else" without seeing it. So each ``@local`` step's claim is
put to the person as its own ``inputs-confirm`` question, and ``done`` holds until each is confirmed; a "No" goes
back to the agent to tag that step ``@input``.

Step 7: durations and timing words in the requirements ("within 3 days", "promptly") name no clock, so no step
depends on one and nothing asks who measures them. So a prose scan over the requirement sentences emits one
``unknown-input`` per timed document while no ``@input`` names a clock or timer; the agent asks who measures the
times, then tags the clock or timer, whose unavailability draws its own ``unknown-input`` question.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from .analysis import RefineFinding, _sentences
from .questions import FORM_LIMIT, QuestionLog, question_id

KIND = "unknown-input"
UNDECLARED = "inputs-undeclared"
OUTSIDE = "a database, a service, a device, a person or system elsewhere, a lookup or a payment"
STOP, WAIT, PROCEED = "Stop and tell the caller", "Wait until it is back", "Go ahead anyway"
DISCUSS = "None — I need to discuss"
CHOICES = [STOP, WAIT, PROCEED, DISCUSS]
DESCRIPTION_LIMIT = 60                # the form stays within FORM_LIMIT at this length


def question_text(words: str) -> str:
    return f"If {words} is unavailable or fails, what should happen?"


def input_question_id(words: str) -> str:
    return question_id(KIND, question_text(words))


def answer_class(answer: str | None) -> str:
    """``stop``, ``wait``, ``proceed`` or ``other`` (the person's own words, which a step must still model)."""
    a = (answer or "").strip()
    return {STOP: "stop", WAIT: "wait", PROCEED: "proceed"}.get(a, "other")


def inputs(mod) -> list[tuple[str, str, list[str], list[str]]]:
    """(name, words, actions, their @req ids) per ``@input`` name, in definition order. One input may guard several
    steps (a role looked up by both approve and reject): same name, same words, one question."""
    out: dict[str, tuple[str, list[str], list[str]]] = {}
    for a, d in mod.definitions.items():
        for n, w in d.tags.input:
            words, actions, ids = out.setdefault(n, (w, [], []))
            actions.append(a)
            ids.extend(r for r in d.tags.req if r not in ids)
    return [(n, w, acts, ids) for n, (w, acts, ids) in out.items()]


def branches(mod, name: str) -> list[str]:
    return [a for a, d in mod.definitions.items() if name in d.tags.unknown]


def actors(mod) -> list[tuple[str, list[str], list[str]]]:
    """(who, actions, their @req ids) per ``@actor`` name, in definition order. One actor
    may start several steps: same who on each, one confirmation."""
    out: dict[str, tuple[list[str], list[str]]] = {}
    for a, d in mod.definitions.items():
        for w in d.tags.actor:
            actions, ids = out.setdefault(w, ([], []))
            actions.append(a)
            ids.extend(r for r in d.tags.req if r not in ids)
    return [(w, acts, ids) for w, (acts, ids) in out.items()]


def findings(mod, reqs, root: str | Path | None, fires: Callable[[str], bool | None]) -> list[RefineFinding]:
    """The ``unknown-input`` findings of a module. ``fires(action)`` says whether a complete checked run fired the
    action (None: no complete run to tell). Without ``root`` no answer can be read, so every input is asked."""
    asked = QuestionLog(root).questions() if root is not None else {}
    out = []
    for name, words, actions, ids in inputs(mod):
        action = " and ".join(actions)
        if not words:
            continue                                  # the lint refuses it; there is nothing to ask
        text = question_text(words)
        q = asked.get(question_id(KIND, text))
        steps = branches(mod, name)
        element = f"input {name}"
        if q is None or q.status != "answered":
            out.append(RefineFinding(KIND, ids, _sentences(reqs, ids),
                                    f"{action} {'depend' if len(actions) > 1 else 'depends'} on {words}, and nothing says what happens when it is "
                                    f"unavailable: ask the person with ask_user, kind {KIND!r}, question "
                                    f"{text!r}, choices {CHOICES!r}, requirement_ids {ids!r}", [], element))
            continue
        cls = answer_class(q.answer)
        if cls == "proceed":
            if steps:
                out.append(RefineFinding(KIND, ids, _sentences(reqs, ids),
                                        f"the person answered {q.answer!r} ({q.id}), but {', '.join(steps)} "
                                        f"models {words} being unavailable: remove the @unknown {name} step, or "
                                        "ask again", [], element))
            continue
        if not steps:
            out.append(RefineFinding(KIND, ids, _sentences(reqs, ids),
                                    f"the person answered {q.answer!r} ({q.id}), but no step models it: add an "
                                    f"action tagged '@unknown {name}' (with @req) to Next for {words} being "
                                    "unavailable", [], element))
            continue
        shown = [fires(s) for s in steps]
        if not any(shown):
            why = ("never fires in a checked run" if all(f is False for f in shown)
                   else "could not be shown to fire (no complete checked run)")
            out.append(RefineFinding(KIND, ids, _sentences(reqs, ids),
                                    f"the person answered {q.answer!r} ({q.id}), but the @unknown {name} step "
                                    f"({', '.join(steps)}) {why}", [], element))
    return out


CLOCK_QUESTION = "what measures these times, and who must meet them?"
# No bare "after": "re-established after a restart" is event sequencing, not a measured time, and a trigger
# nothing causes already draws its own gap finding — so "after" here would only double-ask. Do not re-add it.
# "within" needs a duration complement for the same reason: "operates within the building" names no time.
_TIMING = re.compile(r"\bwithin\s+(?:\d+|an?)\s+(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?)\b|"
                     r"\bfor\s+\d+\s+(?:hours?|days?)\b|\bpromptly\b|\binstantly\b|\bimmediately\b",
                     re.IGNORECASE)
_CLOCK = re.compile(r"\bclocks?\b|\btimers?\b", re.IGNORECASE)


def timed_requirements(reqs) -> list[str]:
    """Ids, in document order, whose sentences carry a duration or timing word."""
    return [i for i, r in reqs.items.items() if _TIMING.search(r.sentence)]


def clock_tagged(mod) -> bool:
    """Whether any tagged input names a clock or timer (its own ``unknown-input`` covers it)."""
    return any(_CLOCK.search(n) or (w and _CLOCK.search(w)) for n, w, _, _ in inputs(mod))


def clock_question(mod, reqs, root: str | Path | None) -> RefineFinding | None:
    """Step 7: one ``unknown-input`` when timed requirements name no clock or timer input. A prose scan only:
    no new tags, no new question kinds, no solver. One finding per timed document; an ``@actor`` step or an
    outside party in the sentence changes nothing (timing only — "the service answers instantly" asks about
    the clock, not the service). Like every sibling flow, a recorded answer clears it: without ``root`` no
    answer can be read, so every timed document is asked."""
    ids = timed_requirements(reqs)
    if not ids or clock_tagged(mod):
        return None
    if root is not None:
        q = QuestionLog(root).questions().get(question_id(KIND, CLOCK_QUESTION))
        if q is not None and q.status == "answered":
            return None
    words = sorted({_TIMING.search(reqs.items[i].sentence).group(0).lower() for i in ids})
    return RefineFinding(KIND, ids, _sentences(reqs, ids),
                        f"requirements {', '.join(ids)} carry timing words ({', '.join(words)}), and no step "
                        f"tags a clock or timer input: ask the person with ask_user, kind {KIND!r}, question "
                        f"{CLOCK_QUESTION!r}, requirement_ids {ids!r} (no choices: an open question). Their "
                        "recorded answer clears this question; if it names a clock or timer, tag it '@input "
                        "<name>: <words>' on the step that depends on it (its unavailability draws its own "
                        "unknown-input question)", [], "inputs")


def declared_none(mod) -> str | None:
    """The why of the module's ``@inputs none`` (the lint checks its place and words), or None."""
    for d in mod.definitions.values():
        for word, why in d.tags.inputs:
            if word == "none":
                return why
    return None


def req_steps(mod, cfg) -> list[str]:
    """The Next actions that carry ``@req``, in Next's order."""
    from ..lints.tla import next_actions
    from ..tla.text import identifiers
    out = []
    for a in next_actions(mod, cfg):
        for i in identifiers(a):
            d = mod.definitions.get(i)
            if d is not None and d.tags.req and i not in out:
                out.append(i)
    return out


def uncovered(mod, cfg) -> list[str]:
    """Step 5: the ``@req`` steps of Next that carry none of ``@input``, ``@unknown`` (it models an input failing),
    ``@local`` and ``@actor``, in Next's order."""
    out = []
    for s_ in req_steps(mod, cfg):
        t = mod.definitions[s_].tags
        if not (t.input or t.unknown or t.local or t.actor):
            out.append(s_)
    return out


def local(mod, cfg) -> dict[str, str]:
    """Step 5: each ``@req`` step of Next that says ``@local``, with its why."""
    return {s_: mod.definitions[s_].tags.local[0] for s_ in req_steps(mod, cfg) if mod.definitions[s_].tags.local}


def undeclared(mod, cfg, reqs) -> RefineFinding | None:
    """``inputs-undeclared`` when Next has ``@req`` steps and either the module neither tags an ``@input`` nor
    declares ``@inputs none`` (step 3), or some ``@req`` step says nothing for itself (step 5). Its text asks the agent about each step by name."""
    steps = req_steps(mod, cfg)
    if not steps:
        return None
    declared = bool(inputs(mod)) or declared_none(mod) is not None or bool(actors(mod))
    left = uncovered(mod, cfg)
    if declared and not left:
        return None
    named = left or steps
    ids = []
    for s_ in named:
        ids.extend(r for r in mod.definitions[s_].tags.req if r not in ids)
    tail = ("" if declared else " Then, if no step uses anything from outside, also write '@inputs none: <why>' on "
            "Next, and show the person that line")
    return RefineFinding(UNDECLARED, ids, _sentences(reqs, ids),
                        f"{'these steps do' if len(named) > 1 else 'this step does'} not say whether "
                        f"{'they depend' if len(named) > 1 else 'it depends'} on something outside the system. "
                        f"For each of {', '.join(named)}, on its own: does it use an outcome from {OUTSIDE}? Tag "
                        "each one that does with '@input <name>: <words>' (or '@actor <who>' if an outside party "
                        "only starts it), and each one that does not with "
                        "'@local: <why this step uses nothing from outside>', a different why per step." + tail,
                        [], "inputs")


CONFIRM = "inputs-confirm"
NONE_YES, NONE_NO = "Yes, nothing outside", "No, something is (say what)"
LIST_YES, LIST_NO = "Nothing else", "Something else is (say what)"
LOCAL_YES, LOCAL_NO = "Yes, local", "No, it uses outside (say what)"
ACTOR_YES, ACTOR_NO = "Yes, outsiders start them", "No, the system starts some (say which)"
OUTSIDE_SHORT = "a database, lookup or payment"      # short: a 60-character why still fits FORM_LIMIT


def confirm_question(mod) -> tuple[str, list[str]] | None:
    """Step 4: the question that puts the spec's claim about
    outside inputs to the person, and its choices; None when the spec declares nothing. The text carries the claim
    (the why, or the inputs' words), so its id changes with the claim and a changed claim is asked again."""
    from .questions import question_form
    tagged = inputs(mod)
    if tagged:
        lists = ["; ".join(w for _, w, _, _ in tagged), "; ".join(n for n, _, _, _ in tagged),
                 f"the {len(tagged)} inputs the spec tags"]
        for listed in lists:
            text = f"The spec says only these come from outside, like {OUTSIDE_SHORT}: {listed}. Anything else?"
            if len(question_form(text, "", None, [LIST_YES, LIST_NO])) <= FORM_LIMIT:
                break
        return text, [LIST_YES, LIST_NO]
    why = declared_none(mod)
    if why is None:
        return None
    return (f"The spec says nothing here comes from outside, like {OUTSIDE_SHORT}: \"{why}\". Right?",
            [NONE_YES, NONE_NO])


def confirm_finding(mod, cfg, reqs, root: str | Path | None) -> RefineFinding | None:
    """``inputs-confirm`` while the person has not confirmed the spec's claim: ask them (the exact call), or, after
    any answer but the confirming one, act on what they said. Only for a Next with ``@req`` steps, as
    ``inputs-undeclared``."""
    asked = confirm_question(mod)
    steps = req_steps(mod, cfg)
    if asked is None or not steps:
        return None
    text, choices = asked
    ids = []
    for s_ in steps:
        ids.extend(r for r in mod.definitions[s_].tags.req if r not in ids)
    q = (QuestionLog(root).questions() if root is not None else {}).get(question_id(CONFIRM, text))
    if q is None or q.status != "answered":
        return RefineFinding(CONFIRM, ids, _sentences(reqs, ids),
                            f"the person has not confirmed what the spec says about outside inputs: ask them with "
                            f"ask_user, kind {CONFIRM!r}, question {text!r}, choices {choices!r}, requirement_ids "
                            f"{ids!r}", [], "inputs")
    if q.answer in (NONE_YES, LIST_YES):
        return None
    fix = "and remove the '@inputs none' line" if declared_none(mod) is not None else "with its own name and words"
    return RefineFinding(CONFIRM, ids, _sentences(reqs, ids),
                        f"the person answered {q.answer!r} ({q.id}): find the step that uses what they named (ask "
                        f"them if the answer does not say), tag it '@input <name>: <words>' {fix}", [], "inputs")


def step_confirm_question(step: str, why: str) -> tuple[str, list[str]]:
    """Step 6: the question that puts one ``@local`` step's claim to the person. One question per step: a
    280-character form cannot quote several 60-character whys. The text carries the claim, so its id changes with
    the why and a reworded claim is asked again."""
    return (f"{step} says it uses nothing outside: \"{why}\". Right?", [LOCAL_YES, LOCAL_NO])


def local_confirm_findings(mod, cfg, reqs, root: str | Path | None) -> list:
    """Step 6: ``inputs-confirm``, one finding per ``@local`` step the person has not confirmed. Same kind as the
    list question (``confirm_finding``), so the done gate, the driver and the skill flows are unchanged; the texts
    (and so the ids) differ per step. A "No" goes back to the agent to tag that step ``@input``."""
    found = []
    for step, why in local(mod, cfg).items():
        text, choices = step_confirm_question(step, why)
        ids = list(mod.definitions[step].tags.req)
        q = (QuestionLog(root).questions() if root is not None else {}).get(question_id(CONFIRM, text))
        if q is None or q.status != "answered":
            found.append(RefineFinding(CONFIRM, ids, _sentences(reqs, ids),
                                      f"the person has not confirmed {step}'s claim that it uses nothing outside: "
                                      f"ask them with ask_user, kind {CONFIRM!r}, question {text!r}, choices "
                                      f"{choices!r}, requirement_ids {ids!r}", [], "inputs"))
        elif q.answer != LOCAL_YES:
            found.append(RefineFinding(CONFIRM, ids, _sentences(reqs, ids),
                                      f"the person answered {q.answer!r} ({q.id}): {step} uses something outside; "
                                      f"tag it '@input <name>: <words>' with its own name and words", [], "inputs"))
    return found


def confirmed(mod, root: str | Path | None) -> dict | None:
    """The person's answer to the confirm question for the spec's current claim, or None."""
    asked = confirm_question(mod)
    if asked is None or root is None:
        return None
    q = QuestionLog(root).questions().get(question_id(CONFIRM, asked[0]))
    return {"id": q.id, "answer": q.answer} if q is not None and q.status == "answered" else None


def actor_confirmed(mod, root: str | Path | None) -> dict | None:
    """The person's answer to the actor question for the spec's current claim, or None."""
    asked = actor_question(mod)
    if asked is None or root is None:
        return None
    q = QuestionLog(root).questions().get(question_id(CONFIRM, asked[0]))
    return {"id": q.id, "answer": q.answer} if q is not None and q.status == "answered" else None


def actor_question(mod) -> tuple[str, list[str]] | None:
    """The one question that puts the spec's actor claim to the person, and its choices;
    None when no step carries ``@actor``. The text carries the claim (who starts which
    steps), so its id changes with the claim and a changed claim is asked again."""
    from .questions import question_form
    tagged = actors(mod)
    if not tagged:
        return None
    lists = ["; ".join(f"{', '.join(acts)} ({who})" for who, acts, _ in tagged),
             "; ".join(who for who, _, _ in tagged),
             f"{sum(len(acts) for _, acts, _ in tagged)} steps started from outside"]
    for listed in lists:
        text = f"An outside party starts these steps: {listed}. Right?"
        if len(question_form(text, "", None, [ACTOR_YES, ACTOR_NO])) <= FORM_LIMIT:
            break
    return text, [ACTOR_YES, ACTOR_NO]


def actor_confirm_finding(mod, cfg, reqs, root: str | Path | None) -> RefineFinding | None:
    """``inputs-confirm`` while the person has not confirmed the spec's actor claim: ask them
    (the exact call), or, after any answer but the confirming one, act on what they said. Same
    kind as the list question, so the done gate, the driver and the skill flows are unchanged;
    one finding covers every actor step. Only for a Next with ``@req`` steps."""
    steps = req_steps(mod, cfg)
    if not steps:
        return None
    asked = actor_question(mod)
    if asked is None:
        return None
    text, choices = asked
    ids = []
    for _, acts, _ in actors(mod):
        for s_ in acts:
            ids.extend(r for r in mod.definitions[s_].tags.req if r not in ids)
    q = (QuestionLog(root).questions() if root is not None else {}).get(question_id(CONFIRM, text))
    if q is None or q.status != "answered":
        return RefineFinding(CONFIRM, ids, _sentences(reqs, ids),
                            f"the person has not confirmed that outsiders start these steps: ask them with "
                            f"ask_user, kind {CONFIRM!r}, question {text!r}, choices {choices!r}, requirement_ids "
                            f"{ids!r}", [], "inputs")
    if q.answer == ACTOR_YES:
        return None
    return RefineFinding(CONFIRM, ids, _sentences(reqs, ids),
                        f"the person answered {q.answer!r} ({q.id}): if they named who starts the steps, update "
                        f"the '@actor' tags to match (a changed claim is asked again); otherwise find the steps "
                        f"the system starts itself and tag each '@local: <why>'", [], "inputs")


def summary(mod, root: str | Path | None, cfg=None) -> dict:
    """What the spec says about outside inputs, for the person: each ``@input`` with its question's status, the
    ``@inputs none`` reason, or the ``@actor`` claim with its confirmation, or none of those (``{}``); with
    ``cfg``, also each step's ``@local`` why (step 5)."""
    out = _summary(mod, root)
    if cfg is not None and (loc := local(mod, cfg)):
        out["local"] = loc
    return out


def _summary(mod, root: str | Path | None) -> dict:
    tagged = inputs(mod)
    if tagged:
        asked = QuestionLog(root).questions() if root is not None else {}
        out = []
        for name, words, actions, ids in tagged:
            q = asked.get(question_id(KIND, question_text(words))) if words else None
            out.append({"name": name, "words": words, "steps": actions, "requirement_ids": ids,
                        "status": q.status if q else "not asked", "answer": q.answer if q else None,
                        "modelled_by": branches(mod, name)})
        return {"inputs": out, "confirmed": confirmed(mod, root)}
    why = declared_none(mod)
    if why is not None:
        return {"none": why, "confirmed": confirmed(mod, root)}
    act = actors(mod)
    if act:
        return {"actors": [{"who": w, "steps": steps, "requirement_ids": ids} for w, steps, ids in act],
                "confirmed": actor_confirmed(mod, root)}
    return {}
