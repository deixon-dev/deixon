"""The Java first-user walkthrough (docs/user-manual/java-first-user-walkthrough.md): build the hypothetical `tix`
project commit by commit and run every journey through deixon's MCP tools, in-process, saving each result.

    python3 tools/dev/walkthrough/tix.py OUT

OUT (a new directory, for example ../work/walkthrough-v2) receives:
- ``tix/``, the project's git repository, one commit per step;
- ``trees/<journey>-{base,head}/``, the two trees each review compares (``git archive`` exports);
- ``out/NN-<step>.json``, each tool's full result;
- ``summary.json``, the lines the walkthrough quotes.

Static only: nothing in ``tix`` is built or run. The agent's part (choosing, refining specs) is played by the files
under ``specs/``, which the script copies in at the step where the agent writes them.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "src"))

from deixon_engine.mcp.server import build_server   # noqa: E402

PKG = "src/main/java/com/example/tix"
BUNDLE = "com.example.tix"
POM = """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>com.example</groupId>
  <artifactId>tix</artifactId>
  <version>0.1.0</version>
  <properties><maven.compiler.release>17</maven.compiler.release></properties>
</project>
"""
TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools
SUMMARY: dict = {}


def tool(name: str, out: Path, tag: str, **kw):
    res = TOOLS[name].fn(**kw)
    (out / f"{tag}.json").write_text(json.dumps(res, indent=1, default=str))
    return res


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def commit(repo: Path, msg: str) -> str:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=walkthrough", "-c", "user.email=walkthrough@example.com", "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "--short", "HEAD").strip()


def java(repo: Path, src: str, name: str | None = None) -> None:
    dst = repo / PKG / (name or src.split(".")[0] + ".java")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "java" / src, dst)


def spec(root: Path, src: str, name: str) -> None:
    (root / ".deixon").mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "specs" / src, root / ".deixon" / name)


def trees(repo: Path, top: Path, j: str) -> tuple[Path, Path]:
    b, h = top / "trees" / f"{j}-base", top / "trees" / f"{j}-head"
    for d, ref in ((b, "HEAD~1"), (h, "HEAD")):
        d.mkdir(parents=True)
        subprocess.run(f"git -C {repo} archive {ref} | tar -x -C {d}", shell=True, check=True)
    return b, h


def proposals(d: dict) -> list:
    return [(p["id"], p["track"], p["track_rank"], p["state"], p.get("writers"))
            for k in ("scored_proposals", "pattern_proposals", "sequential_proposals",
                      "structural_proposals") for p in d.get(k, [])]


def confirmation(root: Path, cid: str) -> dict:
    for line in (root / ".deixon" / "confirmations.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r.get("id") == cid:
            return r
    return {}


def main(top: Path) -> None:
    top.mkdir(parents=True)
    out = top / "out"
    out.mkdir()
    repo = top / "tix"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "pom.xml").write_text(POM)
    for f in ("SeatMap.v1", "BookingService.v1", "AuditLog.v1", "Venue.v1", "TierTree.v1", "Promotions.v1"):
        java(repo, f + ".java")
    SUMMARY["c1"] = commit(repo, "tix 0.1: booking, audit log, venue layout, price tiers")
    r = str(repo)

    # journey 3: the first check
    SUMMARY["prerequisites"] = tool("prerequisites", out, "01-prerequisites")
    dep = tool("propose_deployment_model", out, "02-deployment", root=r, service="tix")
    SUMMARY["deployment"] = {"profiles": dep["profiles"], "questions": dep["questions"]}
    cen = tool("census_report", out, "03-census", root=r, service="tix")
    SUMMARY["census_size"] = cen["boundary"]["size"]
    SUMMARY["census"] = {"counts": {k: cen["counts"][k] for k in ("modules", "files", "lock_sites", "workers",
                                                                 "check_then_act", "multi_writer_attributes")},
                         "concurrency": cen["concurrency"], "not_detected": cen.get("not_detected"),
                         "check_then_act": [x["target"] for x in cen["sites"]["check-then-act"]]}
    ps = tool("propose_slices", out, "04-proposals", root=r, limit=None)
    SUMMARY["j3_proposals"] = proposals(ps)
    sid = ps["scored_proposals"][0]["id"]
    struct_ids = [p["id"] for p in ps["structural_proposals"]]
    tool("choose_slices", out, "05-choose", root=r, chosen=[sid], screened=[
        {"id": sid, "verdict": "survivor",
         "reason": "reserve checks containsKey then puts on a plain HashMap, and BookingService.book runs it on an "
                   "8-thread pool: two requests for one seat can both see it free"},
        *[{"id": x, "verdict": "survivor",
            "reason": "a structural slice: its class states an invariant over its fields; modelled in its own "
                      "journey, after the race is checked"} for x in struct_ids]],
        skipped=[{"id": x, "reason": "structural; modelled in its own journey, not in this check"}
                 for x in struct_ids])
    sk = tool("generate_skeleton", out, "06-skeleton", root=r, bundle=BUNDLE, slice=sid, write=True)
    SUMMARY["j3_skeleton"] = {"module": sk["module"], "coverage": sk["coverage"]["verdict"], "text": sk["text"]}
    spec(repo, "SeatMapHolder.bug.tla", "SeatMapHolder.tla")
    spec(repo, "SeatMapHolder.cfg", "SeatMapHolder.cfg")
    chk = tool("module_check", out, "07-check", root=r, bundle=BUNDLE, module="SeatMapHolder",
               cfg="SeatMapHolder.cfg", profile="library")
    SUMMARY["j3_check"] = {"outcome": chk["outcome"], "violated": chk["violated"], "trace": chk.get("trace")}
    con = tool("confirm_counterexample", out, "08-confirm", root=r, bundle=BUNDLE, module="SeatMapHolder",
               cfg="SeatMapHolder.cfg", profile="library")
    c = con["confirmation"]
    SUMMARY["j3_confirm"] = {"id": c["id"], "verdict": c["verdict"], "evidence": con["evidence"],
                             "reasons": c.get("reasons"), "assumptions": c.get("assumptions")}
    args = dict(root=r, title="Two bookings can both get one seat", subject="com.example.tix.SeatMap.reserve",
                property="a seat is granted to at most one customer (OneHolder)", catalogue="mutual-exclusion",
                confirmation_id=c["id"], profile="library")
    fnd = tool("report_finding", out, "09-finding", status="bug" if c["verdict"] == "confirmed" else
               "model-level finding", **args)
    if fnd.get("refused"):                              # the level the record supports, and why the other was refused
        SUMMARY["j3_bug_refused"] = fnd.get("reason")
        fnd = tool("report_finding", out, "09b-finding", status="model-level finding", **args)
    SUMMARY["j3_finding"] = {k: fnd.get(k) for k in ("title", "status", "evidence", "confirmation_verdict")}
    SUMMARY["c2"] = commit(repo, "deixon first look: SeatMap.holder slice, spec, finding")

    # journey 4: fix the temporal bug
    java(repo, "SeatMap.v2.java", "SeatMap.java")
    SUMMARY["c3"] = commit(repo, "Fix double booking: reserve and holderOf are synchronized")
    b, h = trees(repo, top, "j4")
    rv = tool("review_diff", out, "10-review-fix", base_root=str(b), head_root=str(h), service="tix",
              profile="library")
    SUMMARY["j4_review"] = {k: rv.get(k) for k in ("touched", "drift", "unmodelled", "touched_proposals")}
    SUMMARY["j4_review"]["checks"] = rv["modules"][0]["checks"]
    both = tool("confirm_on_both", out, "11-both-fix", base_root=str(b), head_root=str(h), bundle=BUNDLE,
                spec=".deixon/SeatMapHolder.tla", cfg=".deixon/SeatMapHolder.cfg", proposal=sid)
    SUMMARY["j4_both"] = {"class": both["class"], "head": both["head"], "base": both["base"]}
    spec(repo, "SeatMapHolder.fixed.tla", "SeatMapHolder.tla")
    chk = tool("module_check", out, "12-check-fixed", root=r, bundle=BUNDLE, module="SeatMapHolder",
               cfg="SeatMapHolder.cfg", profile="library")
    SUMMARY["j4_check"] = {"outcome": chk["outcome"], "falsified": chk.get("falsified")}
    SUMMARY["c4"] = commit(repo, "Spec follows the fix: reserve holds SeatMap's monitor; OneHolder holds")

    # journey 5: fix the structural bug
    ask = tool("generate_alloy_skeleton", out, "13a-alloy-skeleton", root=r, class_ref="com.example.tix.Venue",
               pattern="consistency-coherence")
    SUMMARY["j5_skeleton"] = {"fields": ask["fields"], "operations": ask["operations"], "text": ask["text"]}
    spec(repo, "VenueStruct.bug.als", "VenueStruct.als")
    al = tool("alloy_check", out, "13-alloy-bug", model=str(repo / ".deixon/VenueStruct.als"), mode="code")
    SUMMARY["j5_alloy_bug"] = {"outcome": al["outcome"], "violated": al["violated"],
                               "counterexample": al.get("counterexample", {}).get("NoDangling", {}).get("lines")}
    fnd = tool("report_finding", out, "14-finding-venue", root=r, title="A moved seat stays in its old section",
               status="model-level finding", subject="com.example.tix.Venue.moveSeat",
               property="every seat is in exactly one section, and sectionOf agrees with seatsIn (NoDangling)",
               catalogue="consistency-coherence", profile="library")
    SUMMARY["j5_finding"] = {k: fnd.get(k) for k in ("title", "status", "evidence")}
    SUMMARY["c5"] = commit(repo, "deixon: Venue structural model, model-level finding")
    java(repo, "Venue.v2.java", "Venue.java")
    spec(repo, "VenueStruct.fixed.als", "VenueStruct.als")
    al = tool("alloy_check", out, "15-alloy-fixed", model=str(repo / ".deixon/VenueStruct.als"),
              mode="code")
    SUMMARY["j5_alloy_fixed"] = {"outcome": al["outcome"], "falsified": al.get("falsified")}
    SUMMARY["c6"] = commit(repo, "Fix moveSeat: the seat leaves its old section; model follows")
    b, h = trees(repo, top, "j5")
    rv = tool("review_diff", out, "16-review-venue", base_root=str(b), head_root=str(h), service="tix",
              profile="library")
    SUMMARY["j5_review"] = {k: rv.get(k) for k in ("touched", "drift", "unmodelled", "touched_proposals")}
    m5 = rv["modules"][0]
    SUMMARY["j5_review"]["specs_rechecked"] = {k: (m5["base_checks"].get(k, {}).get("outcome"), v.get("outcome"))
                                               for k, v in m5["checks"].items()}
    SUMMARY["j5_review"]["model_diff"] = m5["specs"].get(".deixon/VenueStruct.als")
    SUMMARY["j5_review"]["restores"] = rv["restores"]

    # journey 6: a feature that adds a temporal bug to existing code
    java(repo, "RefundService.java")
    SUMMARY["c7"] = commit(repo, "Feature: refunds, recorded in the audit log")
    SUMMARY["j6_diffstat"] = git(repo, "diff", "--stat", "HEAD~1", "HEAD").strip()
    b, h = trees(repo, top, "j6")
    SUMMARY["j6_base_proposals"] = proposals(tool("propose_slices", out, "17-props-base", root=str(b), limit=None))
    hp = tool("propose_slices", out, "18-props-head", root=str(h), limit=None)
    SUMMARY["j6_head_proposals"] = proposals(hp)
    rv = tool("review_diff", out, "19-review-refund", base_root=str(b), head_root=str(h), service="tix",
              profile="library")
    SUMMARY["j6_review"] = {k: rv.get(k) for k in ("touched", "drift", "unmodelled", "touched_proposals")}
    lz = tool("lazy_check", out, "20-lazy-refund", base_root=str(b), head_root=str(h))
    SUMMARY["j6_lazy"] = {"slices": [(x["id"], x.get("module"), x["how"]) for x in lz["slices"]],
                          "touched": lz["touched"]}
    ids = {p["state"][0].rsplit(".", 1)[-1]: p["id"] for p in hp["scored_proposals"]}
    lz = tool("lazy_check", out, "20b-lazy-refund-named", base_root=str(b), head_root=str(h), proposal=ids["entries"])
    SUMMARY["j6_lazy_named"] = {"proposal": ids["entries"], "slices": [(x["id"], x["how"]) for x in lz["slices"]]}
    struct_j6 = [p["id"] for p in hp["structural_proposals"]]
    tool("choose_slices", out, "21-choose-refund", root=str(h), chosen=[ids["count"]],
         companions=[[ids["count"], ids["entries"]]], screened=[
             {"id": ids["count"], "verdict": "survivor",
              "reason": "count = count + 1 in append, from the audit thread and the refund pool"},
             {"id": ids["entries"], "verdict": "survivor",
              "reason": "append adds to a plain ArrayList, from the audit thread and the refund pool"},
             *[{"id": x, "verdict": "survivor",
                 "reason": "a structural slice the refund feature does not touch; modelled in its own journey"}
                for x in struct_j6]],
         skipped=[{"id": x, "reason": "structural; the refund feature does not touch it"} for x in struct_j6])
    for f in ("AuditLogCount.tla", "AuditLogCount.cfg", "AuditLogCountControl.tla", "AuditLogCountControl.cfg"):
        spec(h, f, f)
    both = tool("confirm_on_both", out, "22-both-refund", base_root=str(b), head_root=str(h), bundle=BUNDLE,
                spec=".deixon/AuditLogCount.tla", cfg=".deixon/AuditLogCount.cfg", proposal=ids["count"])
    hc = confirmation(h, both["head"]["id"])
    SUMMARY["j6_both"] = {"class": both["class"], "head": both["head"], "base": both["base"],
                          "head_contexts": [ck["reason"] for p in hc.get("preemptions", [])[:1]
                                            for ck in p["checks"]],
                          "depends_on": hc.get("depends_on")}
    ctl = tool("module_check", out, "23-control-refund", root=str(h), bundle=BUNDLE, module="AuditLogCountControl",
               cfg="AuditLogCountControl.cfg", profile="library")
    SUMMARY["j6_control"] = {"outcome": ctl["outcome"]}
    java(repo, "AuditLog.v2.java", "AuditLog.java")
    SUMMARY["c8"] = commit(repo, "Fix the audit log race: append and count are synchronized")

    # journey 7: a feature that adds a structural bug to existing code
    java(repo, "TierImporter.java")
    SUMMARY["c9"] = commit(repo, "Feature: apply the pricing team's tier moves")
    SUMMARY["j7_diffstat"] = git(repo, "diff", "--stat", "HEAD~1", "HEAD").strip()
    b, h = trees(repo, top, "j7")
    SUMMARY["j7_base_proposals"] = proposals(tool("propose_slices", out, "24-props-base", root=str(b), limit=None))
    SUMMARY["j7_head_proposals"] = proposals(tool("propose_slices", out, "25-props-head", root=str(h), limit=None))
    rv = tool("review_diff", out, "26-review-import", base_root=str(b), head_root=str(h), service="tix",
              profile="library")
    SUMMARY["j7_review"] = {k: rv.get(k) for k in ("touched", "drift", "unmodelled", "touched_proposals")}
    lz = tool("lazy_check", out, "27-lazy-import", base_root=str(b), head_root=str(h))
    SUMMARY["j7_lazy"] = {"slices": [(x["id"], x["how"]) for x in lz["slices"]], "touched": lz["touched"]}
    spec(b, "TierTreeStruct.base.als", "TierTreeStruct.als")
    spec(h, "TierTreeStruct.head.als", "TierTreeStruct.als")
    ab = tool("alloy_check", out, "28-alloy-tier-base", model=str(b / ".deixon/TierTreeStruct.als"),
              mode="code")
    ah = tool("alloy_check", out, "29-alloy-tier-head", model=str(h / ".deixon/TierTreeStruct.als"),
              mode="code")
    SUMMARY["j7_alloy"] = {"base": {"outcome": ab["outcome"], "violated": ab.get("violated")},
                           "head": {"outcome": ah["outcome"], "violated": ah.get("violated"),
                                    "counterexample": ah.get("counterexample", {}).get("ProperTree", {}).get("lines")}}
    hp7 = tool("propose_slices", out, "25b-props-head", root=str(h), limit=None)
    tier_sid = next(p["id"] for p in hp7["structural_proposals"]
                    if "com.example.tix.TierTree.parentOf" in p["state"])
    aob = tool("alloy_on_both", out, "30-alloy-on-both", base_root=str(b), head_root=str(h),
               base_model=".deixon/TierTreeStruct.als", head_model=".deixon/TierTreeStruct.als",
               proposal=tier_sid)
    SUMMARY["j7_alloy"]["class"] = aob.get("class")
    rv2 = tool("review_diff", out, "31-review-import-again", base_root=str(b), head_root=str(h), service="tix",
               profile="library")
    SUMMARY["j7_lazy_status"] = [(f["id"], f.get("status")) for f in
                                 rv2["touched_proposals"]["proposals"]]
    SUMMARY["log"] = git(repo, "log", "--oneline").strip().splitlines()
    (top / "summary.json").write_text(json.dumps(SUMMARY, indent=1, default=str))
    print(json.dumps({k: v for k, v in SUMMARY.items() if not k.endswith("skeleton")}, indent=1, default=str)[:12000])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
