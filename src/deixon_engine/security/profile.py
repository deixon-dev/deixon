"""The admitted shape of a security slice.

A security slice is a temporal slice plus three things the temporal slice alone never establishes: an
adversary (a hostile actor drives the schedule), a security invariant (the state the actor must not
reach) and a consequence at that actor's boundary. The profile states those as *obligations* — facts
about the pinned code that a person can check one by one — and as *controls* — variants of the same model
the property must distinguish. A slice that meets them all is admitted for its category; one that meets
some is reported temporal-only.

The sentence the profile mints is one exact text, with the tree pin and the fault site filled in.
Since the 2026-12-29 downgrade it is not a category claim (C-SEC-1 is Experimental): it says the
pipeline can re-confirm the temporal defect, cites the confirmation, and says the category admission
is refused, so no CWE category is attributed. It claims no CVE identifier either way rather than saying
"no CVE exists". Everything the sentence does not say is in ``limits`` and must survive into any public
restatement, so the admission hands the two out as one value (``gates.ClaimWithLimits``) rather than as
a sentence a caller could print alone.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Obligation:
    """One fact the slice must establish, and the static evidence that answers it.

    ``source`` names what in the engine answers it; the answer is computed by ``security.facts`` and
    recorded in the manifest, so a reader can see which fact failed rather than a summary verdict.
    """
    id: str
    question: str
    source: str


@dataclass(frozen=True)
class Control:
    """One negative control: a variant of the slice's own model, and the outcome that makes it a control.

    ``expect`` is the outcome the variant must have for the control to hold: ``clean`` for a variant that
    removes the window (the property must then hold), ``violated`` for the main model and for the
    temporal-only variant. A control whose outcome is the same as the main model's proves nothing and
    fails G4.
    """
    id: str
    change: str
    expect: str
    why: str
    #: a property to declare instead of the main cfg's (the temporal-only control checks the temporal one)
    property_name: str | None = None


@dataclass(frozen=True)
class Profile:
    name: str
    title: str
    cwe: str
    resultant: str
    property: str
    #: the actions the violation must pass through, for the non-vacuity control
    actions: tuple[str, ...]
    obligations: tuple[Obligation, ...]
    #: the abort fact G3 needs beside the confirmation: the fault leaves the handler and the session closes
    abort: Obligation
    controls: tuple[Control, ...]
    #: the exact sentence the profile mints; {tree}, {sha} and {sink} are filled from the manifest.
    #: Since the 2026-12-29 downgrade it is not a category claim: it re-confirms the temporal defect
    #: and says the category admission is refused.
    claim: str
    #: what the sentence does not say, and what no public restatement may add
    limits: tuple[str, ...]

    def sentence(self, *, tree: str, sha: str, sink: str) -> str:
        return self.claim.format(tree=tree, sha=sha, sink=sink, cwe=self.cwe, resultant=self.resultant)


PROFILE_PEER_KEX_RACE = Profile(
    name="peer-kex-race",
    title="an inbound peer message racing a deferred completion listener, before the exchange it drives is assigned",
    cwe="CWE-362",
    resultant="CWE-476",
    property="SafeRemoteKex",
    actions=("StartKex", "ReceivePeerKexMessage"),
    obligations=(
        Obligation(
            "peer-origin",
            "the message the slice races is the peer's: the function the manifest pins as the peer-message entry "
            "reaches the fault site over calls the extractor resolved to code inside the project's own tree (calls "
            "out of the project, into libraries, the JDK and the network framework, are not followed); that the "
            "transport calls that entry "
            "is the manifest's pin, which the facts do not show",
            "facts.functions call graph: the pinned entry, its resolved call chain to the sink (at most six calls; "
            "the entry is not checked to be public), and the sink's read of the racing field at the fault line"),
        Obligation(
            "async-transport",
            "the assignment runs later, on a completion callback: the writer of the racing field is a listener "
            "registered on a future, and nothing the registering function does at or after that registration is "
            "recorded as a wait — it makes no call and touches no state there, or, on a tree that names blocking "
            "calls, none of the calls it makes there is one of them",
            "facts: the writer is the target of a lambda argument to an addListener call in the publisher; the "
            "publisher's blocking calls and its calls into callees the tree records as blocking (both with the "
            "publisher's own line), and the state it accesses at or after the registration — the registration's own "
            "read of its receiver aside. A publisher that makes any call "
            "after the registration on a tree whose extractor records no blocking fact cannot be decided, and is "
            "refused rather than passed on the extractor's silence; one that works on any state there is refused "
            "too, because a wait that is not a call is not in the facts"),
        Obligation(
            "publish-before-assign",
            "the state the reader validates is published before the field exists: a write to that state on a line "
            "before the listener registration, reached by a call the publisher itself makes before it — a write "
            "reached only through the registration is not one, because that body runs when the callback does — which "
            "the path to the fault site reads before the use, and which is not the field the fault line reads: the "
            "assignment to that field is the window itself, not a publication before it. A write the facts record on "
            "the registration's own line is not one either: they carry a line per access and no order within a line, "
            "so it is counted closed rather than placed before the window",
            "facts accesses: the write's line < the addListener line, where a write in a callee is placed at the "
            "line of the publisher's own call that reaches it and a body handed to another call is not the "
            "publisher's own; the write's state read on the path to the sink before the step toward the use (a "
            "caller's read before its own call toward the sink); and that state distinct from the field read at the "
            "fault line"),
        Obligation(
            "null-sink",
            "the read at the fault line is unguarded: nothing between the sink's entry and the use tests the field "
            "for null, so the use is the null dereference",
            "facts accesses plus the source lines of the sink's region: the field read at the fault line, and no "
            "null test of it before that line"),
    ),
    abort=Obligation(
        "abort-path",
        "the fault is not swallowed: the throwable leaves the message handler, an exception handler takes it, and "
        "that handler closes the session",
        "facts: the entry's caller hands the throwable on (a wrapping exception, exceptionCaught or close), and a "
        "function named exceptionCaught reaches close over resolved calls; or the pinned dispatch shapes H2/H3: the "
        "manifest pins an in-tree exceptionCaught that reaches close, and every catch in the entry's caller region "
        "rethrows or closes"),
    controls=(
        Control("causal", "the main model: ReceivePeerKexMessage runs after StartKex has set the slice's "
                "key-exchange state value to RUN (the value the reader's guard requires; RUN is the literal the "
                "modelled slice's kexState carries, not a universal engine constant) and before the exchange object "
                "is assigned",
                "violated", "the violation itself, confirmed against the code; a control run alone proves nothing"),
        Control("synchronised", "the exchange object is assigned in the same step that sets the slice's "
                "key-exchange state value to RUN (Listener = serialized), so the state is never RUN while the "
                "exchange is unset", "clean",
                "removes the window: the same reader, the same write, no interval between them"),
        Control("sync-transport", "the write completes inline, so the listener has already run before the message",
                "clean", "removes the window on the transport axis alone; a control that still violates means the "
                         "model's window is not the transport's"),
        Control("patched", "the reader waits for a prepared exchange before using it (the upstream fix's shape)",
                "clean", "the real fix must close the model's window, or the model is not modelling the defect"),
        Control("temporal-only", "a local caller drives the same path, with no remote actor", "violated",
                "with a local caller instead of a remote peer the null exchange still happens (NoNullExchange is "
                "violated): the race itself is a temporal defect on its own, and the security category is the same "
                "null-exchange condition restricted to the remote-peer actor — the category depends on the remote "
                "actor, not on the race alone",
                property_name="NoNullExchange"),
        Control("non-vacuous", "the violation's trace must pass through both actors' actions", "violated",
                "the property must be false on a reachable run that uses the real actions, not because a guard was "
                "dropped or an action is dead"),
    ),
    claim=("On this pinned {tree} tree ({sha}), this temporal pipeline, extended with explicit remote-peer and "
           "readiness semantics, can re-confirm the {cwe} key-exchange race to a null exchange ({resultant}) "
           "statically at {sink} (confirmation cd1743ebe68e); the category admission is refused under the "
           "hardened G4, so no CWE category is attributed."),
    limits=(
        "not a general CWE-362 detector: one tree, one slice, one property",
        "not a claim either way about authentication bypass, or about exposure of a secret or key: the admission "
        "neither asserts nor excludes either, and no admission gate tests for them",
        "not a verification of the SSH protocol's security; key-exchange scheduling is not cryptographic proof",
        "no CVE identifier is claimed or checked either way: this pipeline links the defect to no CVE identifier "
        "and does not look one up, so it neither asserts nor denies that a CVE exists now or is issued later for "
        "the same defect",
        "no severity or CVSS is implied, and no exploit was run",
        "no coverage claim: the tree's other modules were not examined for this category",
    ),
)

PROFILES: dict[str, Profile] = {PROFILE_PEER_KEX_RACE.name: PROFILE_PEER_KEX_RACE}


def get(name: str) -> Profile:
    try:
        return PROFILES[name]
    except KeyError:
        raise KeyError(f"unknown security profile {name!r}; known: {', '.join(sorted(PROFILES))}") from None
