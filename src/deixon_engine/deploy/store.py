"""Deployment models on disk, and the two writes only a person may make.

``record_answer`` (a person answers one open dimension) and ``confirm`` (a person
confirms the whole model) refuse anything that did not arrive by MCP elicitation. There is
no parameter through which an agent's own answer is accepted.

Layout: ``<root>/.deixon/deployment/<service>/<profile>.json``.

A library needs no proposed model: the first answer ``record_answer`` stores under the profile
``library`` (or its alias ``none``) creates the library's model (``DeploymentModel.library``),
so the runtime and usage questions can be asked when no deployment file exists. The answer
still comes only by elicitation.
"""

from __future__ import annotations

import time
from pathlib import Path

from ..errors import Refusal
from .answers import ANSWERS_FILE
from .model import DIMENSIONS, GREENFIELD_DIMENSIONS, LIBRARY_DIMENSIONS, LIBRARY_PROFILES, PYTHON_ONLY, \
    DeploymentModel, Value, canonical_profile
from ..layout import state_path


class ApprovalRefused(Refusal):
    """A person's approval was claimed without the elicitation that proves it."""


def _require_elicitation(via: str, elicitation: dict | None, what: str) -> None:
    """An answer counts only from the person: by MCP elicitation, from the person's headless answers file
    (``.deixon/answers.yaml``, ``deploy/answers.py``), whose record names its client and file, or from a
    verified driver envelope (``driver/envelope.py``), whose record names its driver, key and file. In pinned
    driver mode only the last."""
    from ..driver.backing import pinned
    if pinned() is not None and via != "driver-envelope":
        raise ApprovalRefused(f"{what}: pinned driver mode takes answers only from the signed driver envelope; "
                              f"got via={via!r}")
    if via in ("answers-file", "driver-envelope") and elicitation and elicitation.get("action") == "accept" \
            and elicitation.get("via") == via and elicitation.get("client") and elicitation.get("file"):
        return
    if via != "elicitation" or not elicitation or elicitation.get("action") != "accept":
        raise ApprovalRefused(f"{what} must come from the person by MCP elicitation; "
                              f"got via={via!r}")


def file_source(client: str) -> str:
    """The source of a value the answers file gave (``DeploymentModel.label`` names its client)."""
    return f"answered by {client} ({ANSWERS_FILE})"


def driver_source(client: str) -> str:
    """The source of a value the driver envelope gave (``DeploymentModel.label`` names its driver)."""
    return f"answered by {client} (driver.json)"


def corrects(old: Value, new: str) -> bool:
    """A new value for a dimension the engine inferred (or found not applicable) that differs from it: a correction,
    not an answer to an open question."""
    return old.status in ("inferred", "not-applicable") and old.value.strip().lower() != new.strip().lower()


def correction_source(who: str, old: Value, via: str = "elicitation") -> str:
    """The source of a corrected value: who corrected it, and what was inferred (``DeploymentModel.label`` names
    the corrector). ``who`` is the answers file's client, the driver, or "a person (elicitation <id>)"."""
    suffix = f" ({ANSWERS_FILE})" if via == "answers-file" else (" (driver.json)" if via == "driver-envelope" else "")
    return f"corrected by {who}, was {old.value or '(none)'} [{old.status}: {old.source}]" + suffix


def apply_answers_file(m: DeploymentModel, root: str | Path, *, with_file: bool = True) -> DeploymentModel:
    """``m`` with the headless answers file's deployment answers for its profile (and service, when the file names
    one) filled into its unknown dimensions, and confirmed when the file says ``confirm: true`` and no dimension is
    left unknown. A file value for a dimension the engine *inferred* (or found not applicable) that differs from it
    corrects it: labelled "corrected by <client>", the inferred value kept in the source. A person's elicited answer
    is never overridden. Nothing is written; ``m`` is returned unchanged when the file has nothing for it.
    ``with_file`` False (a file the run did not begin with) applies the driver envelope's answers only. A
    malformed file is ignored, never fatal: the envelope's answers still apply."""
    from .answers import AnswersFileError, load_answers_file, provenance
    from ..driver.envelope import union_answers
    try:
        af = load_answers_file(root) if with_file else None
    except AnswersFileError:
        af = None     # a malformed file must not veto the envelope's answers (typed-path parity)
    merged, sources = union_answers(root, af)
    dep = (merged or {}).get("deployment")
    if not dep or canonical_profile(str(dep.get("profile", ""))) != canonical_profile(m.profile):
        return m
    if dep.get("service") and str(dep["service"]) != m.service:
        return m
    fprov = provenance(af) if af else None
    for d, v in (dep.get("dimensions") or {}).items():
        prov = sources.get(f"dimension:{d}", fprov)
        src = (driver_source if prov["via"] == "driver-envelope" else file_source)(prov["client"])
        if d in m.dimensions() and m.values[d].status == "unknown" and str(v).strip():
            m.values[d] = Value(str(v).strip(), src, "answered")
        elif d in m.dimensions() and str(v).strip() and corrects(m.values[d], str(v)) and not (
                m.kind == "library" and d not in m.library_dimensions()):
            m.values[d] = Value(str(v).strip(), correction_source(prov["client"], m.values[d], prov["via"]),
                                "answered")
    if dep.get("confirm") is True and not m.unknown() and m.confirmation is None:
        m.confirmation = {"shown": m.text_for_confirmation(), **sources.get("confirm", fprov)}
    return m


def elicited(m: DeploymentModel) -> bool:
    """Whether a person answered or confirmed anything in ``m`` by elicitation (not through the answers file)."""
    if m.confirmation is not None and (m.confirmation or {}).get("via") not in ("answers-file",
                                                                                       "driver-envelope"):
        return True
    return any(v.status == "answered" and v.source.startswith(("answered by a person", "corrected by a person"))
               for v in m.values.values())


def file_profile(root: str | Path, service: str | None, profile: str, *, with_file: bool = True) -> dict | None:
    """The answers file's ``deployment.profile`` when it differs from ``profile`` (a proposed one) and so
    corrects it: ``{"profile": <the file's>, "was": <profile>, "client": ..., "label": "corrected by <client>"}``.
    None when neither a readable file nor the envelope names a correcting profile, it names another service,
    or a person answered or confirmed the stored ``profile`` model by elicitation (the person's choice wins over
    the file). A malformed file is ignored, never fatal: the envelope's profile still corrects."""
    from .answers import AnswersFileError, load_answers_file, provenance
    from ..driver.envelope import union_answers
    try:
        af = load_answers_file(root) if with_file else None
    except AnswersFileError:
        af = None     # a malformed file must not veto the envelope's profile (typed-path parity)
    merged, sources = union_answers(root, af)
    dep = (merged or {}).get("deployment") or {}
    fp = str(dep.get("profile") or "").strip()
    if not fp or canonical_profile(fp) == canonical_profile(profile):
        return None
    if dep.get("service") and service and str(dep["service"]) != service:
        return None
    proposed = False
    if service:
        st = DeploymentStore(root)
        if st.path(service, profile).exists():
            if elicited(st.load_stored(service, profile)):
                return None
            proposed = True
    dprov = sources.get("profile")
    client = (dprov or provenance(af))["client"]
    where = "driver.json" if dprov else ANSWERS_FILE
    was = canonical_profile(profile) + (" (proposed)" if proposed else "")
    return {"profile": canonical_profile(fp), "was": canonical_profile(profile), "client": client,
            "label": f"profile corrected by {client}, was {was} ({where})"}


class DeploymentStore:
    def __init__(self, root: str | Path):
        self.dir = state_path(root, "deployment")

    def path(self, service: str, profile: str) -> Path:
        return self.dir / service / f"{canonical_profile(profile)}.json"

    def save_proposal(self, model: DeploymentModel) -> Path:
        """Store an inferred model. A proposal never carries a confirmation, and replacing a
        confirmed model with a different one drops its confirmation."""
        p = self.path(model.service, model.profile)
        if p.exists():
            old = DeploymentModel.from_json(p.read_text())
            # answers a person gave survive re-inference, and so do their corrections; the greenfield dims ride
            # along only when the old model has them (service/library files never do: zero behavior change there)
            for d in list(DIMENSIONS) + [x for x in GREENFIELD_DIMENSIONS if x in old.values]:
                if old.values[d].status == "answered" and (model.values[d].status in ("unknown", "answered") or
                                                           old.values[d].source.startswith("corrected by ")):
                    model.values[d] = old.values[d]
            same = {k: (v.value, v.status) for k, v in old.values.items()} == \
                   {k: (v.value, v.status) for k, v in model.values.items()}
            model.confirmation = old.confirmation if same else None
        else:
            model.confirmation = None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(model.to_json())
        return p

    def load_stored(self, service: str, profile: str) -> DeploymentModel:
        """The model as stored, without the answers file's answers (what writes start from)."""
        p = self.path(service, profile)
        if not p.exists():
            raise Refusal(f"no deployment model for {service}/{profile}; propose one first")
        m = DeploymentModel.from_json(p.read_text())
        from ..driver.backing import confirm_backed, dimension_backed, pinned
        if pinned() is not None:          # answers and the confirmation count only when an envelope backs them
            root = self.dir.parent.parent
            for d, v in list(m.values.items()):
                if v.status == "answered" and not dimension_backed(root, d, v.value, v.elicitation):
                    m.values[d] = Value("", "unbacked: no signed driver envelope says this (pinned driver mode)",
                                        "unknown")
            if m.confirmation is not None and not confirm_backed(root, m.confirmation):
                m.confirmation = None
        return m

    def load(self, service: str, profile: str) -> DeploymentModel:
        """The stored model, with the person's headless answers file applied (``apply_answers_file``)."""
        return apply_answers_file(self.load_stored(service, profile), self.dir.parent.parent)

    def profiles(self, service: str) -> list[str]:
        d = self.dir / service
        return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []

    def record_answer(self, service: str, profile: str, dimension: str, answer: str, *,
                      via: str, elicitation: dict | None) -> DeploymentModel:
        _require_elicitation(via, elicitation, f"an answer about {dimension}")
        if profile in LIBRARY_PROFILES and not self.path(service, profile).exists():
            m = DeploymentModel.library(service, self.dir.parent.parent)
        else:
            m = self.load_stored(service, profile)
        if dimension not in m.dimensions() or (m.language == "java" and dimension in PYTHON_ONLY):
            raise Refusal(f"unknown deployment dimension {dimension!r} for {service}/{m.profile}"
                          + (f" (a library's questions: {', '.join(m.library_dimensions())})" if m.kind == "library"
                             else "") + (" (a Java tree's model has no Python runtime)" if m.language == "java"
                                         and dimension in PYTHON_ONLY else ""))
        self.path(service, profile).parent.mkdir(parents=True, exist_ok=True)
        if via == "answers-file":
            src = file_source(elicitation["client"])
        elif via == "driver-envelope":
            src = driver_source(elicitation["client"])
        else:
            src = f"answered by a person (elicitation {elicitation.get('request_id')})"
        if corrects(m.values[dimension], answer):
            # an inferred value the person corrects (confirm_deployment_model's corrections, or the answers file)
            src = correction_source(elicitation["client"] if via in ("answers-file", "driver-envelope") else
                                    f"a person (elicitation {elicitation.get('request_id')})", m.values[dimension],
                                    via)
        m.values[dimension] = Value(answer.strip(), src, "answered", elicitation=dict(elicitation))
        m.confirmation = None          # the model changed: what was confirmed is no longer what is stored
        self.path(service, profile).write_text(m.to_json())
        return m

    def confirm(self, service: str, profile: str, *, shown: str, via: str, elicitation: dict | None) -> DeploymentModel:
        _require_elicitation(via, elicitation, "confirming a deployment model")
        m = self.load_stored(service, profile)
        if m.unknown():
            raise ApprovalRefused(f"{service}/{profile} still has unanswered dimensions ({', '.join(m.unknown())}); "
                                  "each must be answered, or answered 'worst case', before confirmation")
        if shown != m.text_for_confirmation():
            raise ApprovalRefused("the text the person confirmed is not the model now stored; show it again")
        m.confirmation = {"shown": shown, "at": time.time(), **elicitation}
        self.path(service, profile).write_text(m.to_json())
        return m
