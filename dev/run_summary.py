"""Print the key fields of a finished V7 Workflow run record (for reports; reads hidden numbers from the
run record, so run it from outside RUN and do not paste its output into RUN).
Usage: python run_summary.py wf_000070"""
import json
import re
import sys
from pathlib import Path

d = json.loads((Path.home() / ".kiro/crew/workflows/runs" / ("%s.json" % sys.argv[1])).read_text())
r = d.get("result") or {}
print("status", d.get("status"), "| template", r.get("template_version"))
for k in ("stopped", "candidates_budget", "claimed", "synthesis_used", "final_champion", "baseline_hidden",
          "final_champion_hidden", "normalised_gain", "final_check", "evolution_map", "evolve_summary",
          "eval_vs_hidden_correlation",
          "correlation_by_version", "pre_synthesis", "synthesis", "per_lineage", "hidden_cost_usd_reported"):
    print(k, "=", r.get(k))


def f(x):
    return None if x is None else round(x, 3)


for c in sorted(r.get("candidates", []), key=lambda c: c["claim"]):
    print("C%-3d" % c["claim"], c["id"], c["lineage"], c["mode"][:5], c["status"][:3], "tie" if c["tie"] else "",
          f(c["eval_score"]), c["version"], f(c["cand_hidden"]), "<-", c["parent"])
for dd in r.get("lineage_decisions", []):
    print("DEC", dd.get("decision"), dd.get("action"), "after", dd.get("after_claims"), "open", dd.get("open"),
          "close", dd.get("close"), "refused", dd.get("refused"), "|", (dd.get("reason") or "")[:160])
for o in r.get("evaluator_optimizations", []):
    print("OPT", o)
for x in r.get("lineages", []):
    print("LIN", x["lineage"], x["kind"], x["status"], x["id"], f(x["hidden"]), "done", x["done"])

# private manager information (tie marks, rise counts) must not reach RUN notes
run = Path(r.get("run_root") or "")
pat = re.compile(r"accepted (as )?(a )?ties?\b|ties? (on|in|under) the hidden|hidden (score )?(rise|rose)|"
                 r"rose on the hidden|without a hidden rise|(rounds?|candidates?) (since|without)[^.]{0,30}hidden|"
                 r"hidden check tied", re.I)
hits = []
for fp in sorted(list(run.glob("records/decisions/*.md")) + list(run.glob("lineages/decisions/*.md"))):  # v7.7 / older
    for i, line in enumerate(fp.read_text(errors="replace").splitlines(), 1):
        if pat.search(line):
            hits.append("%s:%d %s" % (fp.relative_to(run), i, line.strip()[:120]))
print("private-info scan of RUN notes:", len(hits), "hit(s)")
for h in hits[:20]:
    print("  ", h)
