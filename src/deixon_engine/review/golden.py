"""The golden store inside the review: what it claims, on which bytes, and what refuses.

A review that never consults the approved golden can still be read as if it had: its evidence says "clean" and the
reader hears "clean against the golden". This module gives the review one block that says what the golden claims
about this change, exactly which bytes it read, and the items that warn — or refuse.

Three cases are deliberately different, and only one of them can be silent:

- **absent** — no store argument, no registered pointer, or a path that does not exist. The review runs in full and
  says, first, that it makes no claim about an approved golden. Never a refusal: a repository with no baseline is a
  normal repository. One caller reaches this state by name rather than by absence: the post-commit hook's review half,
  whose guard half judged no store, passes ``NO_STORE`` so the review says "no store was judged" instead of reading
  the registered pointer its guard half never did — otherwise one report would carry two answers.
- **empty** — a file that does not parse, or a dict holding neither ``slices`` nor ``properties``. Approval always
  writes both keys, so this is a bad path or a truncated file, and every sentence about it would be false. The review
  refuses rather than report a baseline that never existed.
- **a store** — judged within the scope its contents allow. ``slices`` only is the measured case: slice identity is
  checked (a new or vanished slice), and nothing in the review can refuse a change, which the block says. Curated
  properties are the other half: one that held at approval and confirms a defect at head, the base being clean, is
  the guard's BLOCKING **narrowed to a clean base** — the same rule, not a second one — and refuses the review.

Slices are checked for presence and identity, never re-derived: a store key is a proposal's state key, so presence is
free, and identity is one git fact (``git rev-parse <ref>:<pkg>``). The canonical derivation is the most expensive
thing in the engine and the guard runs it already; deriving it again inside every review buys nothing.

Staleness is a normal state, not a finding. A store approved at an ancestor of the head stands and says how far
behind (``behind``); one approved on another lineage withholds its items instead of printing noise, and asks the
person to re-approve at the landed tip; and one whose ancestry cannot be determined (a bare export) withholds its
claim and reports what it found as FYI, because "no verdict" is not a verdict.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from ..guard import golden_of, jit
from ..guard.rank import TIERS
from ..layout import STATE, state_dir
from . import ReviewRefused
from .implications import alloy_entry, tla_entry

#: said, first, by every review that consults no store. The finding contract's wording, borrowed on purpose: an
#: empty block is not a claim that the change is clean.
ABSENT = "no golden store: this review makes no claim about an approved golden"
#: said by a store with no curated property: it protects slice identity and refuses nothing.
NO_PROPERTY = "no curated property: nothing in this review can refuse this change"

#: The ``store`` value that says "no store was judged": the post-commit hook's guard half was given a path that holds
#: no store, so its review half is told that outright rather than left to read the registered pointer and claim a
#: baseline the guard half never saw. A sentinel of its own and not ``None``, because ``None`` means "resolve the
#: pointer" -- and a caller that cannot say "no store" out loud will always resolve one when a pointer exists.
NO_STORE = "<none: no store judged>"
#: The ``source`` a block reached through ``NO_STORE`` names: nothing was named and no pointer was read.
NO_STORE_SOURCE = "no store judged"
#: That block's note: it says which half found nothing, so the reader is not told to register a store that is there.
NO_STORE_NOTE = ("no store was judged: the guard half of this report was given a path that holds no store, so this "
                 "review reads no registered pointer and makes no claim about an approved golden")

_SHA = re.compile(r"^[0-9a-f]{7,40}$")
#: verdicts that are a verdict; anything else is "no verdict", which is never a pass and never a refusal
DEFINITE = ("holds", "confirmed", "refuted", "mismatch", "uncertain")


# -- the store ------------------------------------------------------------------------------

def resolve(head_root: str | Path, store: str | Path | None = None) -> tuple[Path | None, str, str | None]:
    """The store this review judges against: ``(path, source, pkg)``.

    ``source`` is ``"argument"`` when the caller named one (the argument wins and says so), else the pointer read from
    the head tree (``"pointer <rel>"``), else ``"none"``. ``pkg`` is the package the pointer registers, or None when
    the pointer is not what named the store: it is what can tell a store approved for another package from this one.
    ``NO_STORE`` is a request of its own, answered before either: no path, no pointer read, source
    ``NO_STORE_SOURCE`` — a caller that judged no store says so, and the review then claims nothing."""
    if store is not None and str(store) == NO_STORE:
        return None, NO_STORE_SOURCE, None
    if store:
        hit = golden_of(head_root)
        return Path(store), "argument", (hit[1] if hit else None)
    hit = golden_of(head_root)
    if hit is None:
        return None, "none", None
    return hit[0], hit[2], hit[1]


def load(path: Path) -> dict:
    """The store's bytes as a dict, or ``ReviewRefused``: a directory, a file that does not parse, or one holding
    neither ``slices`` nor ``properties`` approves nothing, and no sentence about it would be true."""
    if path.is_dir():
        raise ReviewRefused(f"golden store {path} is a directory (Is a directory): a store is a file, as "
                            "golden_approve writes it")
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise ReviewRefused(f"golden store {path} approves nothing: it does not parse ({type(exc).__name__}), and "
                            "approval always writes both \"slices\" and \"properties\", so this is a bad path or a "
                            "truncated file")
    if not isinstance(data, dict) or not ({"slices", "properties"} & set(data)):
        raise ReviewRefused(f"golden store {path} approves nothing: it holds neither \"slices\" nor \"properties\", "
                            "and approval always writes both, so it is no baseline — proceeding would report one "
                            "that never existed")
    return data


def digest_of(path: Path) -> str:
    """sha256 of the store's bytes, so the claim names exactly which bytes it was made with.

    The bytes are the file this review read. The post-commit hook stages the parent's committed store *as the blob
    git holds it* (``guard.hook.parent_store``), so on that path the digest is ``sha256(git show <ref>:<store>)`` too
    and a recorded review can be re-checked with the bytes it was made with. ``record_review`` stores the digest
    beside the review id, and ``check_review_report``'s hermetic re-run refuses when the re-run's digest differs --
    the store swapped under the review."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# -- git facts ------------------------------------------------------------------------------

def _run(root: str | Path, *args: str) -> tuple[int | None, str]:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return r.returncode, r.stdout.strip()


def rev(root: str | Path, ref: str) -> str | None:
    """A ref's full sha, or None when it does not resolve here (an export has no history)."""
    rc, out = _run(root, "rev-parse", "--verify", "--quiet", ref)
    return out if rc == 0 and out else None


def ancestry(ref, root: str | Path, head_sha: str | None = None) -> tuple[str, int | None]:
    """``(state, commits behind)``: ``current``, ``behind``, ``unrelated`` or ``unverified``.

    A store approved on another lineage (or ahead of the reviewed head) is not a baseline for this change, and one
    whose ancestry cannot be read is not a claim either. Both say so instead of guessing.
    """
    ref = str(ref or "").strip()
    if not _SHA.match(ref):
        return "unverified", None                     # no ref, or a ref that is not a sha
    head = head_sha or rev(root, "HEAD")
    if head is None:
        return "unverified", None
    rc, _ = _run(root, "merge-base", "--is-ancestor", ref, head)
    if rc == 1:
        return "unrelated", None
    if rc != 0:
        return "unverified", None                     # no git, or an object this repository does not hold
    sha = rev(root, ref)
    if sha is None:
        return "unverified", None
    if sha == head:
        return "current", 0
    rc, out = _run(root, "rev-list", "--count", f"{ref}..{head}")
    return "behind", int(out) if rc == 0 and out.isdigit() else None


def _commit_time(root: str | Path, rev: str) -> int | None:
    """A commit's committer date as epoch seconds, or None when git cannot say."""
    rc, out = _run(root, "log", "-1", "--format=%ct", rev)
    return int(out) if rc == 0 and out.isdigit() else None


def days_between(root: str | Path, ref: str | None, head: str | None) -> int | None:
    """Whole days between the approval commit's committer date and the head's, or None when either date cannot be
    read here (an export carries no history)."""
    if not ref or not head:
        return None
    first, last = _commit_time(root, str(ref).strip()), _commit_time(root, str(head).strip())
    if first is None or last is None:
        return None
    return max(0, (last - first) // 86400)


def _past_horizon(git_root: Path, ref, head: str | None, behind: int | None,
                  policy_root: Path) -> str | None:
    """The horizon note when a behind store stands past the policy's golden horizon, else None.

    The horizon is the user's budget (``golden.max_behind_commits`` / ``golden.max_behind_days`` in
    ``.deixon/policy.yaml``, read from the reviewed head): past either, the review makes no claim about the
    approved golden. Absent keys are no horizon. A distance that cannot be read is not past it: what cannot be
    measured cannot be over budget."""
    from ..survey.policy import load_policy
    policy = load_policy(policy_root)
    if policy.max_behind_commits is None and policy.max_behind_days is None:
        return None
    over = []
    if (policy.max_behind_commits is not None and behind is not None
            and behind > policy.max_behind_commits):
        over.append(f"{behind} commits past golden.max_behind_commits={policy.max_behind_commits}")
    if policy.max_behind_days is not None:
        days = days_between(git_root, ref, head)
        if days is not None and days > policy.max_behind_days:
            over.append(f"{days} days past golden.max_behind_days={policy.max_behind_days}")
    if not over:
        return None
    back = f"{behind} commits behind" if behind is not None else "behind by an unknown number of commits"
    return (f"approved at {ref}, {back} the reviewed head: past the golden horizon "
            f"({'; '.join(over)}): no claim is made; re-approve at the landed tip")


def package_tree(root: str | Path, ref: str | None, pkg: str | None) -> str | None:
    """git's tree id for ``<pkg>`` at ``ref``: equal ids mean byte-identical trees, so no approved slice moved."""
    if not ref or pkg is None or not _SHA.match(str(ref).strip()):
        return None
    rc, out = _run(root, "rev-parse", "--verify", "--quiet", f"{str(ref).strip()}:{pkg.rstrip('/') or '.'}")
    return out if rc == 0 and out else None


def blobs_of(root: str | Path) -> list[tuple[str, str]]:
    """(path, blob id) of every file under ``root``, without git: the ids are git's own, so a digest taken here
    equals the one approval took from ``git ls-tree``."""
    out = []
    root = Path(root)
    for p in root.rglob("*"):
        if not p.is_file() or ".git" in p.parts:
            continue
        try:
            data = p.read_bytes()
        except OSError:
            continue
        out.append((p.relative_to(root).as_posix(),
                    hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()))
    return out


# -- the items ------------------------------------------------------------------------------

def _item(tier: str, kind: str, key: str, because: str, **extra) -> dict:
    item = {"tier": tier, "kind": kind, "id": f"{kind}:{key}", "because": because,
            "golden": {"approved_at": extra.get("approved_at"),
                       "verdict_at_approve": extra.get("verdict_at_approve"),
                       "claim": extra.get("claim") or ""}}
    item.update(extra)
    return item


def _force(tier: str, unverified: bool) -> str:
    """An unverified claim is never a warning and never a refusal: items are reported FYI and the claim withheld."""
    return "fyi" if unverified and tier != "fyi" else tier


def _relpath(pkg: str, spec: str) -> str:
    return f"{pkg.rstrip('/')}/{STATE}/{spec}".lstrip("/") if pkg else f"{STATE}/{spec}"


def _check_of(checks: dict | None, pkg: str, spec: str) -> dict:
    if not checks:
        return {}
    return checks.get(_relpath(pkg, spec)) or checks.get(f"{spec}") or {}


def _verdict_at(root: Path, pkg: str, prop: dict, side: str, checks: dict | None,
                head_index) -> tuple[str, object]:
    """``(verdict, run)`` for one curated property at one side, reusing the review's own check where it made one.

    The verdict rule is the guard's (``jit``), not a second one: a spec the review already checked is not checked
    twice, and a spec it did not is checked once here. A side that has no spec file has no baseline to confirm, so
    it is clean: a property added by this change cannot have been broken by it.
    """
    spec, cfg, lang = prop["spec"], prop["cfg"], prop.get("lang", "tla")
    if not (state_dir(Path(root) / pkg) / spec).is_file():
        return "holds", None
    summary = _check_of(checks, pkg, spec).get(side) or {}
    if lang == "alloy":
        if summary.get("outcome") == "clean":
            return "holds", None
        if summary.get("outcome") == "violated":
            return "confirmed", None
        return jit.alloy_property_verdict(root, pkg, spec, cfg), None
    run = _check_of(checks, pkg, spec).get(f"{side}_run")
    if summary.get("outcome") == "clean":
        return "holds", run
    if summary.get("refused"):
        return f"refused:{str(summary['refused']).splitlines()[0][:80]}", None
    if run is None:
        run = jit.property_run(root, pkg, spec, cfg)
    return jit.verdict_from_run(root, pkg, spec, cfg, run), run


def _claim_now(pkg: str, spec: str, cfg: str, lang: str, head_root: Path) -> str:
    """The claim the spec carries at head now (empty when there is none, or the file is gone)."""
    return jit.claim_at(head_root, pkg, spec, cfg, lang)


def _counterexample(prop: dict, run, pkg: str, head_root: Path, head_index, lang: str,
                    checks: dict | None) -> dict | None:
    """The failing side's entry (claim, counterexample, code, test outline), reusing the review's own run."""
    spec, cfg = prop["spec"], prop["cfg"]
    rel = _relpath(pkg, spec)
    sd = state_dir(head_root / pkg)
    try:
        if lang == "alloy":
            commands = _check_of(checks, pkg, spec).get("head_commands")
            return alloy_entry(cfg, "breaks", rel, commands, sd / spec, head_index)
        if run is None:
            return None
        return tla_entry(cfg, "breaks", rel, "introduced", run, sd / spec, head_index)
    except Exception:                             # an entry is evidence, never a reason the review fails
        return None


def _property_items(data: dict, root: Path, base_root: Path, pkg: str, ref, unverified: bool,
                    checks: dict | None, head_index, head_sha: str | None) -> tuple[list, list, int, int]:
    """Every curated property's item, the ones that refuse, and (checked, reused)."""
    sd = state_dir(root / pkg)
    props = list(data.get("properties") or [])
    blobs = blobs_of(root) if any(p.get("inputs") is not None for p in props) else []
    items, refusals = [], []
    checked = reused = 0
    for prop in props:
        spec, cfg, lang = prop.get("spec"), prop.get("cfg"), prop.get("lang", "tla")
        at = prop.get("verdict_at_approve")
        claim = prop.get("claim") or ""
        base = _item("warn", "property", f"{spec}:{cfg}", "",
                     spec=spec, cfg=cfg, lang=lang, claim=claim, approved_at=ref,
                     verdict_at_approve=at, verdict_at_head=None, path=_relpath(pkg, spec))
        files = [sd / spec] if lang == "alloy" else [sd / spec, sd / cfg]
        gone = [f for f in files if not f.is_file()]
        if gone:
            dropped = any((d.get("spec"), d.get("cfg")) == (spec, cfg) for d in data.get("dropped") or [])
            because = (f"{gone[0].name} is gone at head and this store logs no drop of {spec}:{cfg}; approval "
                       "refuses to write that state, so the guard stopped silently. Restore the file, or have the "
                       "person drop the property (golden_approve's drop_properties, logged in the store)")
            if unverified and not dropped:
                because += (" Ancestry is unverified, so this review cannot say this change dropped it: reported "
                            "FYI, with the golden claim withheld")
            item = dict(base, tier=("fyi" if (unverified or dropped) else "blocking"), because=because)
            items.append(item)
            if item["tier"] == "blocking":
                refusals.append(item)
            continue
        hin = jit.property_inputs(blobs, pkg, lang) if blobs else None
        if prop.get("inputs") is not None and hin is not None and prop["inputs"] == hin:
            verdict, run = at, None
            reused += 1
            items.append(dict(base, tier=_force("fyi", unverified), verdict_at_head=at, because=(
                "the files this property's verdict depends on are unchanged since approval, so no check ran: its "
                f"approval verdict ({at}) stands, and this review did not re-establish it")))
            continue
        verdict, run = _verdict_at(root, pkg, prop, "head", checks, head_index)
        checked += 1
        now = _claim_now(pkg, spec, cfg, lang, root)
        if claim and now and now != claim:
            items.append(dict(base, tier=_force("warn", unverified), verdict_at_head=verdict, because=(
                f'the claim you approved no longer matches the spec at head: approved "{claim}", now "{now}". '
                "A claim that moved is an approval that no longer describes this property")))
            continue
        if not str(verdict).startswith(("holds", "confirmed", "refuted", "mismatch", "uncertain")):
            items.append(dict(base, tier=_force("warn", unverified), verdict_at_head=verdict, because=(
                f"no verdict at head ({verdict}): the checker refused or is not installed, so this review could "
                "not re-evaluate the property. No verdict is not a verdict")))
            continue
        if verdict == "confirmed" and at != "confirmed":
            bverdict, _ = _verdict_at(base_root, pkg, prop, "base", checks, head_index)
            entry = _counterexample(prop, run, pkg, root, head_index, lang, checks)
            if bverdict != "confirmed":
                because = (f'the claim you approved, "{claim}", no longer holds: it held at approval ({at}, '
                           f"approved at {ref}) and confirms a defect at head, and the base tree is clean, so this "
                           "change is what broke it (the guard's BLOCKING, narrowed to a clean base)")
                item = dict(base, tier=("fyi" if unverified else "blocking"), verdict_at_head=verdict,
                            base_verdict=bverdict, because=because, counterexample=entry)
                items.append(item)
                if item["tier"] == "blocking":
                    refusals.append(item)
                continue
            items.append(dict(base, tier=_force("warn", unverified), verdict_at_head=verdict,
                              base_verdict=bverdict, counterexample=entry, because=(
                                  f'the claim you approved, "{claim}", confirms a defect at head and at base: this '
                                  "change did not break it (the baseline is behind, or an earlier landing did). "
                                  "The golden is re-approved at the landed tip")))
            continue
        if at == "confirmed" and verdict == "holds":
            items.append(dict(base, tier="fyi", verdict_at_head=verdict, because=(
                f'the claim you approved, "{claim}", was already confirming at approval and holds at head: the '
                "baseline recorded a known defect and the change no longer reproduces it")))
            continue
        if at == "confirmed":
            items.append(dict(base, tier="fyi", verdict_at_head=verdict, because=(
                f'the claim you approved, "{claim}", records a known defect at approval and still confirms at head: '
                "nothing regressed, and the baseline is what keeps it on the record")))
    return items, refusals, checked, reused


def _slice_items(head_keys: set[str] | None, slices: dict, ref, unverified: bool) -> list[dict]:
    """Presence, both ways: a head proposal the store does not hold, and a store key no head proposal holds."""
    if head_keys is None:
        return []
    out = []
    for key in sorted(head_keys - set(slices)):
        out.append(_item(_force("warn", unverified), "slice", key, (
            "a new slice: no golden yet, review before it earns depth"), approved_at=ref,
            state=key.split("|")))
    for key in sorted(set(slices) - head_keys):
        out.append(_item("fyi", "slice", key, (
            "a slice the golden approves that the head tree no longer proposes (vanished)"), approved_at=ref,
            state=key.split("|")))
    return out


def _drop_items(data: dict, ref, head_sha, unverified: bool) -> list[dict]:
    """A drop the store logs: the person said yes, so it is a warning rather than a refusal — inside this change."""
    out = []
    for d in data.get("dropped") or []:
        at = d.get("at_ref")
        who = (d.get("decided_by") or {}).get("client") or "unknown"
        inside = at is not None and at in (ref, head_sha)
        out.append(_item("warn" if inside else "fyi", "drop", f"{d.get('spec')}:{d.get('cfg')}", (
            f"the person dropped {d.get('spec')}:{d.get('cfg')} at {at}, approved by {who}"
            + (": it no longer guards, and the drop is part of this change" if inside
               else ": it no longer guards, and the drop is outside this change")), approved_at=ref))
    return out


# -- the block ------------------------------------------------------------------------------

def assess(base_root: str | Path, head_root: str | Path, store: str | Path | None = None, *,
           source: str = "none", pkg: str | None = None, git_root: str | Path | None = None,
           head_sha: str | None = None, head_keys: set[str] | None = None, checks: dict | None = None,
           head_index=None, proposals_note: str | None = None) -> dict:
    """The review's ``golden`` block (module docstring). Raises ``ReviewRefused`` when an approved property
    newly confirms, when one's file is gone with no logged drop, or when the store was approved for another package.

    Each refusal is decided only where it can be: R1 and R2 assert that *this change* did it, so under ``unverified``
    (no ancestry to place the approval) both are FYI and the claim is withheld; R3, a package mismatch, is decidable
    without ancestry and refuses either way.

    ``head_keys``: the head tree's proposal state keys (the store's slice keys), or None when they could not be made.
    ``checks``: what the review already checked, by spec relpath, so a spec it checked is not checked twice.
    """
    head_root, base_root = Path(head_root), Path(base_root)
    git_root = Path(git_root) if git_root is not None else head_root
    block = {"state": "absent", "source": source, "digest": None, "ref": None, "pkg": pkg, "claim": "none",
             "can_refuse": False, "items": [], "note": "", "behind": None,
             "properties_checked": 0, "properties_reused": 0}
    if store is None:
        block["note"] = (NO_STORE_NOTE if source == NO_STORE_SOURCE else
                         f"{ABSENT} (register one with guard.hook install --store S --pkg P, or pass store=)")
        return block
    path = Path(store)
    if not path.exists():
        block["note"] = (f"no golden store at {path}: this review makes no claim about an approved golden")
        return block
    data = load(path)                              # a store that approves nothing refuses here
    block["digest"] = digest_of(path)
    block["ref"] = data.get("ref")
    if data.get("pkg") is not None:
        block["pkg"] = data["pkg"]
    if pkg is not None and data.get("pkg") is not None and str(data["pkg"]) != str(pkg):
        raise ReviewRefused(
            f"golden store {path} was approved for package {data['pkg']!r}, but this repository registers its "
            f"golden for {pkg!r}: judging this head against it is a category error, not a finding. Point the "
            "pointer at this package's store, or review this change against the right one")
    props = list(data.get("properties") or [])
    slices = dict(data.get("slices") or {})
    ref = data.get("ref")
    state, behind = ancestry(ref, git_root, head_sha)
    block["behind"] = behind
    head = head_sha or rev(git_root, "HEAD")
    notes = []
    if state == "unrelated":
        block["state"] = "unrelated"
        block["note"] = (f"golden approved at {ref}, which is not an ancestor of the head {head}; re-approve at the "
                         "landed tip. This review's items are withheld, not printed: every one of them would be "
                         "noise or a false alarm, and the review of the change itself is unaffected")
        return block
    if state == "unverified":
        notes.append("ancestry unverified: the tree carries no git history to place the approval's ref in"
                     if ref else "the store records no approved ref, so its ancestry is unverified")
    if props and data.get("pkg") is None:
        block["state"] = "unverified"
        notes.append("the store records no package, so this review cannot locate its curated specs, and no claim "
                     "about them is made")
        block["note"] = " ".join(notes)
        return block
    pkg_dir = str(data.get("pkg") if data.get("pkg") is not None else (pkg or ""))
    unverified = state == "unverified"
    items: list[dict] = []
    refusals: list[dict] = []
    if props:
        pitems, refusals, checked, reused = _property_items(data, head_root, base_root, pkg_dir, ref, unverified,
                                                            checks, head_index, head)
        items += pitems
        block["properties_checked"] = checked
        block["properties_reused"] = reused
    items += _slice_items(head_keys, slices, ref, unverified)
    if slices and head_keys is None:
        notes.append("the head tree's proposals could not be made, so no slice was compared" +
                     (f" ({proposals_note})" if proposals_note else ""))
    items += _drop_items(data, ref, head, unverified)
    if slices or not props:
        store_tree, head_tree = data.get("tree"), package_tree(git_root, ref, pkg_dir)
        if data.get("tree") is None:
            notes.append("the store records no package tree, so this review claims nothing about whether an "
                         "approved slice moved")
        elif head_tree is None:
            notes.append("the head's package tree could not be read (no git history here), so no slice identity "
                         "was compared")
        elif store_tree == head_tree:
            notes.append(f"nothing under {pkg_dir or 'the tree'} changed at head ({store_tree[:12]}): no approved "
                         "slice moved, with evidence")
        else:
            items.append(_item(_force("warn", unverified), "tree", pkg_dir or ".", (
                f"the package tree moved since approval ({str(store_tree)[:12]} -> {head_tree[:12]}): an approved "
                "slice's canonical hash may have drifted, and code-hash drift and an added writer are the guard's "
                "check (golden_run), said here rather than guessed at"), approved_at=ref))
    if not props:
        block["state"] = "unverified" if unverified else "slices-only"
        notes.insert(0, NO_PROPERTY)
    else:
        block["state"] = state if state in ("current", "behind") else "unverified"
        horizon = _past_horizon(git_root, ref, head, behind, head_root) if state == "behind" else None
        if state == "behind":
            if horizon is not None:
                notes.insert(0, horizon)
            else:
                notes.insert(0, f"approved at {ref}, {behind if behind is not None else 'an unknown number of'} "
                                "commits behind the reviewed head: the claim stands at that ref")
        if block["state"] in ("current", "behind") and block["digest"] and ref and horizon is None:
            block["claim"] = (f"approved golden for {pkg_dir or 'the whole tree'} at {ref}, store digest "
                              f"{block['digest'][:16]}")
            block["can_refuse"] = True
    order = {t: i for i, t in enumerate(TIERS)}
    items.sort(key=lambda i: (0 if i["kind"] == "property" else 1, order.get(i["tier"], 1), i["id"]))
    block["items"] = items
    block["note"] = " ".join(notes)
    if refusals:
        raise ReviewRefused(refusal_text(block, refusals))
    return block


def refusal_text(block: dict, items: list[dict]) -> str:
    """The refusal, one block, every refusing item with its claim and its counterexample."""
    lines = [f"the golden store refuses this review (store {block['digest'][:16] if block['digest'] else '?'}, "
             f"approved at {block['ref']})"]
    for i in items:
        lines.append(f"- {i['spec']}:{i['cfg']} (approved at {i['approved_at']}, approved verdict "
                     f"{i['verdict_at_approve']}): {i['because']}")
        ce = i.get("counterexample") or {}
        scenario = ((ce.get("counterexample") or {}).get("scenario") or "").strip()
        if scenario:
            lines.append("  counterexample (from the review's own head check):")
            lines += [f"    {ln}" for ln in scenario.splitlines()]
    lines.append("Fix the property or the change; a refusal is the review's verdict, not a filed finding.")
    return "\n".join(lines)


def render(block: dict) -> list[str]:
    """The block in plain words: what it claims (or that it claims nothing) first, then every item.

    The first line names where the store came from (``source``), so "an explicit ``store=`` wins and says so" is
    true of the section a person reads and not only of the JSON: a review judged against the registered pointer and
    one judged against a path the caller named read differently."""
    if not block:
        return []
    head = f"golden: {block.get('state')}"
    if block.get("source") and block["source"] not in ("none", NO_STORE_SOURCE):
        head += f", from {block['source']}"
    if block.get("digest"):
        head += f" (store {block['digest'][:16]}"
        head += f", approved at {block['ref']})" if block.get("ref") else ")"
    lines = [f"{head} — {block.get('note') or 'no note'}"]
    if block.get("claim") and block["claim"] != "none":
        lines.append(f"  claim: {block['claim']}")
    else:
        lines.append("  claim: none — this review makes no golden claim; say so rather than calling the change clean")
    for i in block.get("items") or []:
        lines.append(f"  {str(i['tier']).upper():8s} {i['id']} — {i['because']}")
    if block.get("properties_checked") or block.get("properties_reused"):
        lines.append(f"  properties: {block.get('properties_reused') or 0} reused from approval, "
                     f"{block.get('properties_checked') or 0} checked now")
    return lines
