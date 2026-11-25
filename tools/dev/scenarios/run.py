"""Run the change-at-a-distance scenarios (tools/dev/scenarios/README.md) through deixon's MCP tools, in-process.

    python3 tools/dev/scenarios/run.py OUT [ID ...]

OUT (a new directory) receives, per scenario, ``<id>/base`` and ``<id>/head`` (the trees), ``<id>/out/*.json`` (each
tool's full result) and ``<id>/summary.json``, and ``summary.json`` for all. Static only.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "src"))

from deixon_engine.mcp.server import build_server   # noqa: E402
from deixon_engine.review.lazy import classify        # noqa: E402

POM = ("<project><modelVersion>4.0.0</modelVersion><groupId>scenario</groupId><artifactId>{id}</artifactId>"
       "<version>0</version></project>\n")
TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools


def tool(out: Path, tag: str, name: str, **kw):
    res = TOOLS[name].fn(**kw)
    (out / f"{tag}.json").write_text(json.dumps(res, indent=1, default=str))
    return res


def tree(src: Path, dst: Path, sid: str, overlay: Path | None = None) -> None:
    shutil.copytree(src, dst)
    if overlay is not None and overlay.exists():
        shutil.copytree(overlay, dst, dirs_exist_ok=True)
    (dst / "pom.xml").write_text(POM.format(id=sid))


def specs(sc: Path, side: str) -> dict[str, Path]:
    """The spec files for one side: ``specs/<side>/`` over ``specs/both/``."""
    out = {}
    for part in ("both", side):
        d = sc / "specs" / part
        if d.exists():
            out.update({p.name: p for p in d.iterdir()})
    return out


def place(files: dict[str, Path], root: Path) -> None:
    (root / ".deixon").mkdir(exist_ok=True)
    for name, p in files.items():
        shutil.copy(p, root / ".deixon" / name)


def proposals(d: dict) -> list:
    return [{"id": p["id"], "track": p["track"], "state": p["state"]}
            for k in ("scored_proposals", "pattern_proposals", "sequential_proposals", "structural_proposals")
            for p in d.get(k, [])]


def review_summary(rv: dict) -> dict:
    tp = rv.get("touched_proposals", {})
    mods = rv.get("modules", [])
    return {"touched": rv.get("touched", {}).get("symbols", []),
            "touched_proposals": tp.get("note"),
            "flags": [{"state": f["state"], "how": f["how"], "touched_by": f["touched_by"]} for f in tp.get("proposals", [])],
            "drift": rv.get("drift", []), "unmodelled": rv.get("unmodelled", []),
            "rechecked": {k: (m["base_checks"].get(k, {}).get("outcome"), v.get("outcome") or v.get("refused"))
                          for m in mods for k, v in m["checks"].items()},
            "model_diffs": {k: v for m in mods for k, v in m["specs"].items() if v},
            "restores": rv.get("restores", []), "breaks": rv.get("breaks", [])}


def verdict_summary(c: dict) -> dict:
    conf = c.get("confirmation") or {}
    return {"verdict": conf.get("verdict"), "evidence": c.get("evidence"), "id": conf.get("id"),
            "reasons": (conf.get("reasons") or [])[:3], "depends_on": (conf.get("depends_on") or [])[:2],
            "refused": c.get("refused"), "reason": (c.get("reason") or "")[:400]}


def run(sc: Path, top: Path) -> dict:
    sid = sc.name
    meta = json.loads((sc / "scenario.json").read_text())
    d = top / sid
    out = d / "out"
    out.mkdir(parents=True)
    base, head = d / "base", d / "head"
    tree(sc / "base", base, sid)
    tree(sc / "base", head, sid, sc / "head")
    s: dict = {"meta": meta}
    s["proposals_base"] = proposals(tool(out, "01-props-base", "propose_slices", root=str(base), limit=None))
    s["proposals_head"] = proposals(tool(out, "02-props-head", "propose_slices", root=str(head), limit=None))
    if meta["kind"] == "structural":
        place({f"{meta['model']}.als": specs(sc, "base")[f"{meta['model']}.als"]}, base)
        place({f"{meta['model']}.als": specs(sc, "base")[f"{meta['model']}.als"]}, head)
    s["review"] = review_summary(tool(out, "03-review", "review_diff", base_root=str(base), head_root=str(head),
                                      service=sid, profile="library"))
    lz = tool(out, "04-lazy", "lazy_check", base_root=str(base), head_root=str(head))
    s["lazy"] = {"note": lz.get("touched"), "slices": [(x["id"], x.get("module"), x.get("how")) for x in lz.get("slices", [])]}
    if meta["kind"] == "temporal":
        bs, hs = specs(sc, "base"), specs(sc, "head")
        name = meta["spec"]
        if (sc / "specs" / "head").exists():             # the change edits the modelled function: one spec per side
            place(bs, base)
            place(hs, head)
            sides = {}
            for side, root in (("base", base), ("head", head)):
                sides[side] = verdict_summary(tool(out, f"05-confirm-{side}", "confirm_counterexample", root=str(root),
                                                   bundle=sid.split("-")[0], module=name, cfg=f"{name}.cfg",
                                                   profile="library"))
            s["confirm"] = {"class": classify(sides["head"]["verdict"], sides["base"]["verdict"]), **sides,
                            "how": "one spec per side (the change edits the modelled function)"}
        elif meta.get("deadlock"):                       # the deadlock needs the change's acquisition: head only
            place(hs, head)
            s["confirm"] = {"head": verdict_summary(tool(out, "05-confirm-head", "confirm_counterexample",
                                                         root=str(head), bundle=sid.split("-")[0], module=name,
                                                         cfg=f"{name}.cfg", profile="library")),
                            "how": "head only: the base code has no second acquisition to model"}
        else:
            place(hs, head)
            both = tool(out, "05-confirm-both", "confirm_on_both", base_root=str(base), head_root=str(head),
                        bundle=sid.split("-")[0], spec=f".deixon/{name}.tla", cfg=f".deixon/{name}.cfg")
            s["confirm"] = {"class": both.get("class"), "head": both.get("head"), "base": both.get("base"),
                            "how": "one spec, confirmed on both trees"}
        chk = tool(out, "06-check-head", "module_check", root=str(head), bundle=sid.split("-")[0], module=name,
                   cfg=f"{name}.cfg", profile="library")
        s["check_head"] = {"outcome": chk.get("outcome"), "violated": chk.get("violated"),
                           "trace": chk.get("trace"), "refused": chk.get("refused"), "reason": chk.get("reason")}
    else:
        sk = tool(out, "05-skeleton", "generate_alloy_skeleton", root=str(head), class_ref=meta["class"],
                  pattern=meta["pattern"])
        s["skeleton"] = {k: sk.get(k) for k in ("fields", "operations", "refused", "reason")}
        model = f"{meta['model']}.als"
        ab = tool(out, "06-alloy-base", "alloy_check", model=str(base / ".deixon" / model), mode="code")
        place({model: specs(sc, "head")[model]}, head)
        ah = tool(out, "07-alloy-head", "alloy_check", model=str(head / ".deixon" / model), mode="code")
        s["alloy"] = {"base": {k: ab.get(k) for k in ("outcome", "violated", "refused", "reason")},
                      "head": {k: ah.get(k) for k in ("outcome", "violated", "refused", "reason")},
                      "counterexample": next(iter((ah.get("counterexample") or {}).values()), {}).get("lines")}
        s["review_with_model"] = review_summary(tool(out, "08-review-model", "review_diff", base_root=str(base),
                                                     head_root=str(head), service=sid, profile="library"))
    (d / "summary.json").write_text(json.dumps(s, indent=1, default=str))
    return s


def main() -> None:
    top = Path(sys.argv[1])
    top.mkdir(parents=True)
    ids = sys.argv[2:] or sorted(p.name for p in HERE.iterdir() if (p / "scenario.json").exists())
    allsum = {}
    for sid in ids:
        print(f"== {sid}", flush=True)
        allsum[sid] = run(HERE / sid, top)
    (top / "summary.json").write_text(json.dumps(allsum, indent=1, default=str))


if __name__ == "__main__":
    main()
