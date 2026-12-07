#!/usr/bin/env python3
"""EXAMPLE evolution-map drawer (V7). Lives in HIDDEN/setup/tools/ and is run by the verifier in the final
phase. It reads RUN/records (read-only) and HIDDEN/records/ledger.jsonl and writes the map into the run's
report directory outside RUN (reports/<run_id>/): the map shows hidden scores, so it never goes into RUN.

  kevo_graph.py --run RUN --out <reports_root>/evolution.html [--margin X]

Layout (v7.7): one column per lineage (in opening order, S last) holding only that lineage's events and
candidates, in order; run-wide events (manager notes, evaluator versions) as one list above; #n on a card is
its place in the completion order across lineages. Also writes <out>.json with the same data and copies
the stage summaries (evolve-summary.md, synthesis-summary.md) into the report directory.
"""
from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
from pathlib import Path

HIDDEN = Path(__file__).resolve().parents[2]  # v7.7: this file lives in HIDDEN/setup/tools/


def jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def build(run: Path, margin: float) -> dict:
    ev = jsonl(run / "records" / "events.jsonl")
    led = [r for r in jsonl(HIDDEN / "records" / "ledger.jsonl") if r.get("kind", "verify") == "verify"]
    fin = [r for r in jsonl(HIDDEN / "records" / "ledger.jsonl") if r.get("kind") == "final"]
    hid = {r["id"]: r["hidden"] for r in led if r.get("ok")}
    base_id = next((e["id"] for e in ev if e["event"] == "baseline_ref"), None)
    base = next((r["baseline"] for r in led if r["id"] == base_id), led[0]["baseline"] if led else None)
    hid["init"] = base
    # v7.5: what each candidate did, from its proposer's journal (decision), else its CHANGE.md
    did = {}
    for jf in sorted((run / "records" / "candidates").glob("*/journal.jsonl")):
        for j in jsonl(jf):
            c = str(j.get("call", ""))
            if c.startswith("propose "):
                did[c.split()[1]] = str(j.get("decision", ""))[:400]
    cands, cols, rows, champ = {}, [], [], {}
    nver = 0  # verdicts so far: events are placed "after verdict n"
    for e in ev:
        k = e["event"]
        if k == "add" and e["id"] != "init":
            cands[e["id"]] = {"id": e["id"], "claim": e.get("round"), "lineage": e.get("lineage"),
                              "mode": e.get("mode"), "parent": e.get("parent"), "insp": e.get("inspiration"),
                              "version": None, "eval": None, "read": e.get("read") or [],
                              "did": did.get(e["id"]) or change_line(run / "records" / "candidates" / e["id"] /
                                                                     "CHANGE.md")}
        elif k == "score" and e["id"] in cands and cands[e["id"]]["version"] is None:
            cands[e["id"]].update({"version": e.get("version"), "eval": e.get("score")})
        elif k == "lineage_open":
            cols.append(e["lineage"])
            champ[e["lineage"]] = e.get("from")
            rows.append({"banner": f"opened from {e.get('from')}: {e.get('direction', '')[:240]}", "kind": "open",
                         "lineage": e["lineage"], "after": nver})
        elif k == "lineage_close":
            rows.append({"banner": f"closed: {e.get('reason', '')[:160]}", "kind": "close", "lineage": e["lineage"],
                         "after": nver})
        elif k == "decision":
            rows.append({"banner": f"manager note {Path(e.get('file', '')).name}", "kind": "note", "after": nver})
        elif k == "evaluator_version" and e.get("version") != "e0":
            rows.append({"banner": f"evaluator {e['version']} published: {e.get('note', '')[:160]}", "kind": "eval",
                         "after": nver})
        elif k == "verdict" and e["id"] in cands:
            nver += 1
            c = cands[e["id"]]
            c["order"] = nver
            c["status"] = e["status"]
            h, ph = hid.get(c["id"]), hid.get(c["parent"])
            c["hidden"] = h
            if e["status"] == "accepted":
                c["cls"] = "up" if (h is not None and ph is not None and h > ph + margin) else "tie"
            else:
                c["cls"] = "rej" if e["status"] == "rejected" else "inv"
            c["note_parent"] = c["parent"] != champ.get(c["lineage"]) or c["mode"] in ("start", "synthesis")
            if e["status"] == "accepted":
                champ[c["lineage"]] = c["id"]
            rows.append({"cand": c})
    cols = [c for c in cols if c != "S"] + (["S"] if "S" in cols else [])
    best = None
    for n in cols:
        h = hid.get(champ.get(n))
        if h is not None and (best is None or h > best[1]):
            best = (champ[n], h, n)
    per = {n: {"candidates": 0, "accepted": 0, "rises": 0, "rejected": 0, "invalid": 0} for n in cols}
    for c in cands.values():
        if c.get("lineage") in per and c.get("status"):
            p = per[c["lineage"]]
            p["candidates"] += 1
            p["accepted"] += c["status"] == "accepted"
            p["rises"] += c.get("cls") == "up"
            p["rejected"] += c["status"] == "rejected"
            p["invalid"] += c["status"] == "invalid"
    def summary(stage):  # v7.5 synthesis, v7.8 evolve (the regular stage): the manager's stage summaries
        sp = run / "records" / "reports" / f"{stage}-summary.md"
        return sp.read_text(encoding="utf-8", errors="replace")[:20000] if sp.exists() else None
    return {"columns": cols, "rows": rows, "baseline": base, "champions": {n: champ.get(n) for n in cols},
            "best": best, "per_lineage": per, "final": fin[-1] if fin else None, "margin": margin,
            "evolve_summary": summary("evolve"), "synthesis_summary": summary("synthesis")}


def change_line(p: Path) -> str:
    # first text line of CHANGE.md after the Read line and section headings (Learned; v7.15 Why / What / How)
    if not p.exists():
        return ""
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip().lstrip("#-* ").strip()
        if s and not s.lower().startswith(("read:", "learned")) and s.lower().rstrip(":") not in (
                "why", "what", "how", "not checked"):
            return s[:400]
    return ""


CSS = """
:root{--bg:#fff;--fg:#1b1f24;--mut:#6b7280;--card:#f6f8fa;--bd:#d0d7de;--ok:#1a7f37;--bad:#cf222e;--acc:#0969da;--warn:#9a6700}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--mut:#8b949e;--card:#161b22;--bd:#30363d;
--ok:#3fb950;--bad:#f85149;--acc:#58a6ff;--warn:#d29922}}
body{background:var(--bg);color:var(--fg);font:12px/1.4 system-ui,sans-serif;margin:16px}
table{border-collapse:separate;border-spacing:4px}th{text-align:left;padding:4px}
td{vertical-align:top;min-width:120px}.n{color:var(--mut);min-width:28px}
.c{background:var(--card);border-radius:5px;padding:4px 6px}.up{border:2px solid var(--ok)}
.tie{border:1px solid var(--bd);color:var(--mut)}.rej{border:1px dashed var(--bad)}.inv{border:1px dotted var(--warn);color:var(--mut)}
.b{color:var(--mut);font-size:11px;padding:2px 6px;border-left:3px solid var(--bd)}.b.open{border-color:var(--acc)}
.b.close{border-color:var(--bad)}.b.eval{border-color:var(--warn)}.best{outline:2px solid var(--acc)}
.m{color:var(--mut);font-size:11px}
.grid{display:grid;gap:8px;align-items:start}.col{display:flex;flex-direction:column;gap:4px;min-width:0}
.col .c,.col .b{overflow-wrap:anywhere}.h{font-weight:600;padding:2px 0}
.ev{display:flex;flex-wrap:wrap;gap:4px 12px;margin:6px 0 10px}
"""


def r4(x) -> str:
    return "-" if x is None else f"{x:.4f}"


def render(d: dict, title: str) -> str:
    cols = d["columns"]
    best = d["best"][0] if d["best"] else None
    # v7.7: compact layout. One column per lineage holding only its own events and candidates, in order;
    # columns share the page width. Run-wide events (manager notes, evaluator versions) are one list above.
    # "#n" on a card is its place in the completion order across all lineages.
    out = [f"<!doctype html><meta charset='utf-8'><title>{html.escape(title)}</title><style>{CSS}</style>",
           f"<h2>{html.escape(title)}</h2>",
           f"<p class='m'>baseline (init) hidden {r4(d['baseline'])}; rise margin {d['margin']}; "
           "green = accepted with a rise beyond the margin, grey = accepted tie or rise within the margin, "
           "red dashed = rejected, dotted = invalid; #n = completion order across lineages.</p>"]
    run_ev = [r for r in d["rows"] if "banner" in r and not r.get("lineage")]
    if run_ev:
        out.append("<div class='ev'>" + "".join(
            f"<span class='b {r['kind']}'>after #{r['after']}: {html.escape(r['banner'])}</span>" for r in run_ev)
            + "</div>")
    out.append(f"<div class='grid' style='grid-template-columns:repeat({max(1, len(cols))},minmax(0,1fr))'>")
    for col in cols:
        items = [f"<div class='h'>{html.escape(col)}</div>"]
        for r in d["rows"]:
            if "banner" in r:
                if r.get("lineage") == col:
                    items.append(f"<div class='b {r['kind']}'>{html.escape(r['banner'])}</div>")
                continue
            c = r["cand"]
            if c["lineage"] != col:
                continue
            extra = []
            if c.get("note_parent"):
                extra.append("&larr; " + html.escape(str(c["parent"])))
            if c.get("insp"):
                extra.append("insp " + html.escape(str(c["insp"])))
            if c.get("mode") == "synthesis" and c.get("read"):
                extra.append("read " + html.escape(", ".join(c["read"][:8])))
            did = ("<br>" + html.escape(c["did"][:240])) if c.get("did") else ""
            cls = c.get("cls", "inv") + (" best" if c["id"] == best else "")
            items.append(f"<div class='c {cls}'><b>{html.escape(c['id'])}</b> {html.escape(str(c['mode']))}"
                         f"<span class='m'> #{c.get('order', '-')}</span><br>{c.get('status')} {r4(c.get('hidden'))}"
                         f"<span class='m'> eval {r4(c.get('eval'))} ({c.get('version') or '-'})</span>"
                         + (f"<br><span class='m'>{' · '.join(extra)}</span>" if extra else "")
                         + (f"<span class='m'>{did}</span>" if did else "") + "</div>")
        out.append("<div class='col'>" + "".join(items) + "</div>")
    out.append("</div><h3>Per lineage</h3><table><tr><th>lineage</th><th>champion</th><th>candidates</th>"
               "<th>accepted</th><th>rises</th><th>rejected</th><th>invalid</th></tr>")
    for n in cols:
        p = d["per_lineage"][n]
        out.append(f"<tr><td>{n}</td><td>{html.escape(str(d['champions'][n]))}</td><td>{p['candidates']}</td>"
                   f"<td>{p['accepted']}</td><td>{p['rises']}</td><td>{p['rejected']}</td><td>{p['invalid']}</td></tr>")
    out.append("</table>")
    if d.get("evolve_summary"):
        out.append("<h3>Regular stage summary (lineage manager)</h3><pre style='white-space:pre-wrap'>" +
                   html.escape(d["evolve_summary"]) + "</pre>")
    if d.get("synthesis_summary"):
        out.append("<h3>Synthesis stage summary (lineage manager)</h3><pre style='white-space:pre-wrap'>" +
                   html.escape(d["synthesis_summary"]) + "</pre>")
    if d["best"]:
        f = d["final"]
        out.append(f"<p>Best champion <b>{html.escape(d['best'][0])}</b> ({d['best'][2]}), hidden {r4(d['best'][1])}" +
                   (f"; final check {html.escape(str(f.get('id')))}: {r4(f.get('hidden'))} (baseline "
                    f"{r4(f.get('baseline'))})" if f else "") + "</p>")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--margin", type=float, default=0.0)
    a = ap.parse_args(argv)
    run = Path(a.run).resolve()
    out = Path(a.out).resolve()  # v7.7: the run's report directory, outside RUN (reports/<run_id>/)
    if run in out.parents or out == run:
        print(json.dumps({"ok": False, "error": "the map holds hidden scores and must not be written under RUN"}))
        return 1
    d = build(run, a.margin)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(d, "Kiro Evolve evolution map: " + run.name), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(d, indent=1, default=str), encoding="utf-8")
    for stage in ("evolve", "synthesis"):  # the report directory collects what the person reads
        sp = run / "records" / "reports" / f"{stage}-summary.md"
        if sp.exists():
            shutil.copyfile(sp, out.parent / sp.name)
    n = sum(1 for r in d["rows"] if "cand" in r)
    print(json.dumps({"ok": True, "path": str(out),
                      "summary": f"{n} candidates in {len(d['columns'])} lineages; best "
                                 f"{d['best'][0] if d['best'] else '-'}"}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
