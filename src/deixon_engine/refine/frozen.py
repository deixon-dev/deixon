"""The answers file as it stood when the run began.

An answers file the agent writes could clear every unaccepted scenario and every owed NFR assumption.
So the design is to:
- **freeze NFR:** an NFR assumption counts as answered from the answers file only when the file is byte for byte
  the one ``begin_run`` found when the run began (the person's file, written before the run);
- **audit scenarios:** scenario acceptance through the file keeps working (for clients
  without elicitation), but ``refine_done`` lists every acceptance that came from the file and flags those from a
  file that changed after the run began, and the skill must show that list to the person.

``begin_run`` records the file's sha256 (or that there was none) in ``.deixon/answers-frozen.json`` once, at the
first start of a run. A later ``begin_run`` does not record it again — except ``fresh=true`` with the person's
elicited yes (``refreeze``), the one path that replaces a record, so the agent cannot re-freeze a file it has
written; the yes is bound to the digest of the bytes the question showed, never to the file as it is later. ``recovery`` names the recovery action for each ``why_not`` case, in this module's one home.

The code mode reads the
file only when it counts (``file_counts``), through ``deploy.answers.load_answers_file``. The freeze is ``begin_run``'s,
or a harness's: a harness placing the file calls ``freeze`` directly. A read of the file before any freeze records
a non-counting entry (``first_read``), so a later ``begin_run`` cannot freeze a file the agent wrote first.
``why_not`` says why a present file is not read.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..errors import Refusal
from ..layout import require_state_dir, state_path


def _store(root: str | Path) -> Path:
    return state_path(root, "answers-frozen.json")


def file_sha(root: str | Path) -> str | None:
    from ..deploy.answers import answers_path
    p = answers_path(root)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def record(root: str | Path) -> dict | None:
    p = _store(root)
    return json.loads(p.read_text()) if p.exists() else None


#: the record a read before any freeze leaves; the file never counts under it
FIRST_READ = "first-read"


def freeze(root: str | Path, source: str = "begin_run") -> dict:
    """Record the answers file's hash at the run's first start; an existing record is kept, never replaced
    here (only ``refreeze``, with the person's elicitation record, replaces one).
    ``source``: ``begin_run``, or ``person`` for a harness-placed file."""
    require_state_dir(root)
    rec = record(root)
    if rec is not None:
        return rec
    rec = {"sha256": file_sha(root), "at": time.time(), "source": source}
    p = _store(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return rec


class RefreezeBytesMoved(Refusal):
    """The person's yes to a re-freeze was for bytes other than the file's at write time."""


def refreeze(root: str | Path, *, evidence: dict | None, asked_sha: str | None) -> dict:
    """Replace the freeze record with the bytes the person was asked about, blessed by them: the only path
    that replaces a record. ``evidence`` is the elicitation record of their yes (``begin_run`` asks);
    without it the bytes stay unblessed and the call is refused — an agent that wrote the file cannot
    bless it. ``asked_sha`` is the digest of the bytes the question showed: the yes is bound to it, so a
    file rewritten while the question was open (or since) is refused with the record unchanged
    (``RefreezeBytesMoved``), and the person is asked again about the bytes as they are then."""
    if not evidence:
        raise Refusal("re-freezing the answers file needs the person's elicitation record: never re-freeze "
                      "on an agent's say-so")
    now = file_sha(root)
    if asked_sha is None or now != asked_sha:
        raise RefreezeBytesMoved(
            f"the answers file changed while the person was asked (asked about sha256 "
            f"{(asked_sha or 'none')[:12]}, the file is now {(now or 'absent')[:12]}): their yes was for other "
            "bytes, so the freeze is unchanged; begin_run fresh=true asks them again about the file as it is now")
    require_state_dir(root)
    old = record(root)
    rec = {"sha256": asked_sha, "previous_sha256": (old or {}).get("sha256"),
           "at": time.time(), "source": "person", "evidence": dict(evidence)}
    p = _store(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return rec


def first_read(root: str | Path) -> None:
    """A read of a present file before any freeze records a non-counting entry, kept like any other."""
    if record(root) is None and file_sha(root) is not None:
        freeze(root, source=FIRST_READ)


def file_counts(root: str | Path) -> bool:
    """Whether the answers file may answer (NFR assumptions; every code-mode answer): it is the file the
    run began with, frozen by ``begin_run`` or the person."""
    rec = record(root)
    return (rec is not None and rec.get("source") != FIRST_READ and rec.get("sha256") is not None
            and file_sha(root) == rec["sha256"])


def why_not(root: str | Path) -> str | None:
    """Why a present answers file is not read, or None: no file, or it counts."""
    if file_sha(root) is None or file_counts(root):
        return None
    rec = record(root)
    if rec is None:
        return ("not frozen when the run began: call begin_run before any other tool (a harness placing "
                "the file calls refine.frozen.freeze directly)")
    if rec.get("source") == FIRST_READ:
        return ("deixon read it before any freeze (no begin_run, no freeze command), so it is not the file the "
                "run began with")
    if rec.get("sha256") is None:
        return "written after the run began with no answers file"
    return "changed since the run began (its bytes differ from those frozen)"


def recovery(root: str | Path) -> str | None:
    """The recovery action for ``why_not``'s case, or None when the file counts (or there is none): the one
    home ``begin_run`` and the first-look report read. Only the person can bless other bytes than the frozen
    ones, through ``begin_run`` with ``fresh=true``: their yes is bound to the digest the question shows."""
    if why_not(root) is None:
        return None
    if record(root) is None:
        return "call begin_run before any other tool: it freezes the answers file as it is now"
    return ("ask the person to confirm the file as it is now: begin_run fresh=true asks them to re-freeze "
            "it")


def no_way_out(root: str | Path) -> str:
    """After the person says no to a re-freeze, the ways forward: asking again only repeats the question.
    Restoring the frozen bytes makes the file count again, unless the record is a first read (those bytes
    never count) or the run began with no file; removing the file always ends the warning."""
    rec = record(root) or {}
    sha = rec.get("sha256")
    if sha and rec.get("source") != FIRST_READ:
        return (f"to have the file count, restore the bytes frozen when the run began (sha256 {sha[:12]}); to "
                "stop the warning, remove the file; either way the questions can be answered by elicitation")
    return ("no bytes of this file can count without the person's yes: remove the file to stop the warning, and "
            "answer the questions by elicitation")


def late(root: str | Path, provenance: dict | None) -> bool | None:
    """Whether an answer from the file came from bytes other than those the run began with; None when no run start
    was recorded."""
    rec = record(root)
    if rec is None:
        return None
    return (provenance or {}).get("sha256") != rec.get("sha256") or rec.get("sha256") is None
