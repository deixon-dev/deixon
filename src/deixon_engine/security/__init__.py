"""Security slices: what an admission needs before any security category may be claimed.

A temporal finding reaches a CWE category only through six binary admission gates (design: the security
support page's §5). Five of them are facts about the pinned input, the reachable peer path, the
confirmed fault and the controls; the sixth is wording. **6/6 admits the category claim; anything less
is reported as temporal-only, with no category.** The rule is enforced here, not in a document: an
admission that misses one gate returns ``temporal-only`` and no sentence naming a CWE, whatever the
evidence it did gather.

What ships:

- ``profile`` — the admitted shape of a slice: the facts it must establish (obligations), the controls it
  must hold against, the property it violates, and the exact sentence a 6/6 admission allows.
- ``facts`` — reads the obligations off the tree (static only, no execution).
- ``manifest`` — the security manifest: one append-only record per slice, with a stated contract for
  what may be written, by whom, and in what order (a reviewer's reading is recorded before its
  verdict is shown).
- ``controls`` — the control set as cfg variants of the slice's own spec, run through the product's
  checker (``gates.check_tla``), each with the outcome polarity that makes it a control.
- ``gates`` — the six gates and the admission verdict.
"""
from __future__ import annotations

from .profile import PROFILE_PEER_KEX_RACE, PROFILES, Control, Obligation, Profile

__all__ = ["PROFILES", "PROFILE_PEER_KEX_RACE", "Control", "Obligation", "Profile"]
