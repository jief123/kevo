#!/usr/bin/env python3
"""EXAMPLE run report tool (v7.14). Lives in HIDDEN/setup/tools/ and is run by the reporter agent at the very end
of a run, after the evolution map. Two commands:

  kevo_report.py outline --run RUN --reports DIR
      prints the run's stages in workflow order (setup, plan, regular segments, each manage and optimize call,
      evolve summary, synthesis decisions and batches, synthesis summary, final) with their facts and the files
      to read, and saves the section list to DIR/report-outline.json.
  kevo_report.py render --run RUN --reports DIR
      checks DIR/report.zh.md and DIR/report.en.md against the outline (every section heading, in order, with
      its three parts) and writes DIR/report.html: language switch, stage navigation, report, evolution map.

The report holds hidden scores, so DIR must be outside RUN (the run's report directory).
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HIDDEN = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kevo_graph  # noqa: E402  (same directory)

PARTS = {"zh": ("**为什么**", "**做了什么**", "**怎么做**", "**结果**"), "en": ("**Why**", "**What**", "**How**", "**Result**")}
# The template's STRATEGY texts (fixed since v7.17: the template runs unchanged for every scenario).
MODE_DEFAULT = {
    "start": "START: make the lineage direction the core of your change; do not repeat other lineages' work.",
    "refine": "REFINE: fix the weakness that most limits the parent on unseen items (its EVAL.md, the rejected attempts); keep what made it win.",
    "recombine": "RECOMBINE: bring the most useful idea of the inspiration into the parent; merge only that part.",
    "explore": "EXPLORE: change a different component than this lineage's recent attempts changed.",
    "bold": "BOLD: design a substantially different approach within the direction, from the parent or the initial program (candidate init); avoid rejected directions.",
    "synthesis": "SYNTHESIS: you start from the run's best program and are the first to read all lineages; combine what held up, avoid what was rejected anywhere."}
FOCUS_DEFAULT = ["Combine: bring in another lineage champion's mechanism that fixes a weakness in the parent's EVAL.md.", "Repair: fix the failure that recurs across lineages with the smallest change that removes its cause."]
TITLES = {"overview": ("总览", "Overview"), "setup": ("准备", "Setup"), "plan": ("规划 d0", "Plan d0"),
          "evolve-summary": ("常规阶段小结", "Regular stage summary"),
          "synthesis-summary": ("综合阶段小结", "Synthesis stage summary"), "final": ("最终结果", "Final result")}


def jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def r4(x) -> str:
    return "-" if x is None else f"{x:.4f}"


def collect(run: Path) -> dict:
    rec = run / "records"
    ev = jsonl(rec / "events.jsonl")
    led = jsonl(HIDDEN / "records" / "ledger.jsonl")
    hid = {r["id"]: r.get("hidden") for r in led if r.get("kind", "verify") == "verify"}
    final = [r for r in led if r.get("kind") == "final"]
    dec_kind = {}  # d<n> -> manage / synthesis / plan, from the manager's journal
    for j in jsonl(rec / "decisions" / "journal.jsonl"):
        m = re.match(r"(manage|synthesis) d(\d+)$", str(j.get("call", "")))
        if m:
            dec_kind[int(m.group(2))] = m.group(1)
    opts, seen = [], set()  # v7.20: one section per optimize call, also for runs that recorded a call twice
    for j in jsonl(rec / "evaluator" / "journal.jsonl"):
        if str(j.get("call", "")).startswith("optimize ") and j["call"] not in seen:
            seen.add(j["call"])
            opts.append(j)
    cands, first_brief, refused = {}, {}, {}
    for e in ev:
        if e["event"] == "add_refused":  # v7.20: a registration the store refused (any rule)
            refused.setdefault(e["id"], []).append(str(e.get("reason", ""))[:200])
        if e["event"] == "brief" and e.get("id") and e["id"] not in first_brief:
            first_brief[e["id"]] = e["ts"]
        if e["event"] == "add" and e["id"] != "init":
            cands[e["id"]] = {"id": e["id"], "lineage": e.get("lineage"), "mode": e.get("mode"),
                              "parent": e.get("parent"), "insp": e.get("inspiration"), "added": e["ts"]}
        if e["event"] == "score" and e["id"] in cands and "score" not in cands[e["id"]]:
            cands[e["id"]].update({"score": e.get("score"), "version": e.get("version")})
    base = next((r.get("baseline") for r in led if r.get("kind", "verify") == "verify"), None)
    return {"ev": ev, "hid": hid, "final": final[-1] if final else None, "dec_kind": dec_kind, "opts": opts,
            "cands": cands, "first_brief": first_brief, "base": base, "refused": refused}


def cand_line(c: dict, d: dict, dirs: dict) -> str:
    h, ph = d["hid"].get(c["id"]), d["hid"].get(c.get("champ_before"))
    tie = c.get("status") == "accepted" and h is not None and ph is not None and abs(h - ph) < 1e-12
    dur = ""
    if c["id"] in d["first_brief"]:
        dur = f", proposal {ts(c['added']) - ts(d['first_brief'][c['id']]):.0f} s"
    return (f"  - {c['id']} lineage {c['lineage']}, mode {c['mode']}, parent {c['parent']}"
            + (f", inspiration {c['insp']}" if c.get("insp") else "")
            + f": public {r4(c.get('score'))} ({c.get('version') or '-'}), hidden {r4(h)}"
            f" (lineage champion before it: {c.get('champ_before')} {r4(ph)}), verdict {c.get('status')}"
            + (" (tie)" if tie else "") + dur
            + (f"\n    refused registrations with this id (before or after it was stored): {len(d['refused'][c['id']])} "
               f"({'; '.join(d['refused'][c['id']])})" if d.get("refused", {}).get(c["id"]) else "")
            + f"\n    assignment: lineage direction at its brief: {(c.get('dir') or dirs.get(c['lineage'], '-'))[:400]}"
            + f"\n    mode instruction (template default): {MODE_DEFAULT.get(c['mode'], c['mode'])}"
            + (f"\n    synthesis focus (template default): {FOCUS_DEFAULT[(int(c['id'][1:]) - 1) % 2]}"
               if c["mode"] == "synthesis" and c["id"][1:].isdigit() else "")
            + f"\n    read: records/candidates/{c['id']}/CHANGE.md (Why / What / How sections, or Learned in older runs), EVAL.md, journal.jsonl; the parent's EVAL.md")


def sections(run: Path) -> list[dict]:
    d = collect(run)
    ev = d["ev"]
    out = [{"id": "overview", "facts": ["The run's main results and conclusions, written last, from the sections "
                                         "below. No section of its own to read."]}]
    nref = sum(len(v) for v in d["refused"].values())  # v7.20: every refused add of the run, stored or not
    out[0]["facts"].append(f"refused registrations (add_refused events): {nref}" + (
        " -- " + "; ".join(f"{i}: {'; '.join(v)}" for i, v in sorted(d["refused"].items())) if nref else ""))
    la = HIDDEN / "setup" / "launch_args.json"
    args = json.loads(la.read_text(encoding="utf-8")) if la.exists() else {}
    keep = {k: args[k] for k in ("candidates", "lineages", "max_lineages", "synthesis", "synthesis_max",
                                 "eval_evidence", "rise_margin") if k in args}
    init_s = next((e for e in ev if e["event"] == "score" and e["id"] == "init"), {})
    nag = len((HIDDEN / "setup" / "agents.sha256").read_text().splitlines()) if (
        HIDDEN / "setup" / "agents.sha256").exists() else 0
    out.append({"id": "setup", "facts": [
        f"started {ev[0]['ts'] if ev else '-'}; launch parameters {json.dumps(keep)}",
        f"init public {r4(init_s.get('score'))} (e0), hidden baseline {r4(d['base'])}",
        f"{nag} role agents built at launch (HIDDEN/setup/agents.sha256)",
        "read: RUN/setup/scenario.json (task, guidance), RUN/records/evaluator/versions/e0, "
        "RUN/work/evaluator/notes.md (first lines)"]})
    # pass 1 (event order): direction in force at each candidate's brief, champion before it at its verdict
    dirs, champ = {}, {}
    for e in ev:
        k = e["event"]
        if k == "lineage_open":
            champ[e["lineage"]] = e.get("from")
            dirs[e["lineage"]] = str(e.get("direction", ""))
        elif k == "lineage_direct":
            dirs[e["lineage"]] = str(e.get("direction", ""))
        elif k == "brief" and e.get("role") == "proposer" and e.get("id") in d["cands"]:
            d["cands"][e["id"]].setdefault("dir", dirs.get(e.get("lineage"), ""))
        elif k == "verdict" and e["id"] in d["cands"]:
            c = d["cands"][e["id"]]
            c["status"], c["champ_before"] = e["status"], champ.get(c["lineage"])
            if e["status"] == "accepted":
                champ[c["lineage"]] = c["id"]
    # pass 2 (time order): segments are cut only by the manager's recorded decisions and the stage summaries
    items = [(e["ts"], "ev", e) for e in ev] + [(j["ts"], "opt", j) for j in d["opts"]]
    items.sort(key=lambda x: x[0])
    plan = {"id": "plan", "facts": []}
    out.append(plan)
    seg, opt_wait, pending, vers, since_dec, since_opt = [], [], [], [], [], []
    n_seg = {"r": 0, "s": 0}
    last = "d0"
    segs = []

    def flush(nxt, nxt_zh=None):
        nonlocal seg, opt_wait
        nxt_zh = nxt_zh or nxt
        if seg:
            seg.sort(key=lambda c: (d["cands"][c]["lineage"], int(re.sub(r"\D", "", c) or 0)))
            syn = d["cands"][seg[0]]["lineage"] == "S"
            p_ = "s" if syn else "r"
            n_seg[p_] += 1
            kind_zh, kind_en = ("综合候选", "Synthesis candidates") if syn else ("常规候选", "Regular candidates")
            sec = {"id": f"{p_}{n_seg[p_]}", "zh": f"{kind_zh}：{last} 之后、{nxt_zh} 之前开始",
                   "en": f"{kind_en} started after {last}, before {nxt}",
                   "facts": [f"candidates whose brief was issued after {last} was recorded and before {nxt} was: "
                             "they worked with the directions and notes of " + last + "; listed by lineage, then by candidate number"]
                   + [cand_line(d["cands"][c], d, dirs) for c in seg], "cands": list(seg)}
            out.append(sec)
            segs.append((last, sec))
        out.extend(opt_wait)
        seg, opt_wait = [], []

    for t, kind, e in items:
        if kind == "opt":
            o = str(e["call"]).split()[1]
            opt_wait.append({"id": o, "zh": f"评估器优化 {o}", "en": f"Evaluator optimization {o}",
                             "facts": vers + ["verdicts since the previous optimize call (what it had to judge): "
                                              + (", ".join(since_opt) or "none"),
                                              f"call ended {t}: {str(e.get('summary', ''))[:300]}",
                                              "read: RUN/records/evaluator/journal.jsonl (this call), "
                                              "RUN/work/evaluator/notes.md, RUN/records/evaluator/versions/<new "
                                              "version>/CHANGE.md if one was published"]})
            vers, since_opt = [], []
            continue
        k = e["event"]
        if k == "lineage_open":
            # the store writes a decision's lineage events just before the decision itself: held until then
            pending.append(f"opened {e['lineage']} from {e.get('from')} at {t}: {str(e.get('direction', ''))[:300]}")
        elif k in ("lineage_close", "lineage_direct"):
            pending.append(f"{k.split('_')[1]} {e['lineage']} at {t}: "
                           f"{str(e.get('reason') or e.get('direction') or '')[:300]}")
        elif k == "brief" and e.get("role") == "proposer" and e.get("id") in d["cands"] and e["id"] not in seg \
                and not any(e["id"] in x[1]["cands"] for x in segs):
            seg.append(e["id"])
        elif k == "decision":
            n = int(re.search(r"d(\d+)\.md", e["file"]).group(1))
            if n == 0:
                plan["facts"] += pending + [f"d0 written at {t}; read: RUN/records/decisions/d0.md and its journal "
                                            "entry ('plan lineages')"]
                pending = []
                continue
            flush(f"d{n}")
            kd = d["dec_kind"].get(n, "manage")
            out.append({"id": f"d{n}", "zh": ("综合安排" if kd == "synthesis" else "谱系管理") + f" d{n}",
                        "en": ("Synthesis plan" if kd == "synthesis" else "Lineage management") + f" d{n}",
                        "facts": ["verdicts recorded since the previous decision (what it could see): "
                                  + (", ".join(since_dec) or "none")] + pending +
                                 [f"recorded at {t}; read: RUN/records/decisions/d{n}.md and its journal "
                                  f"entry ('{kd} d{n}')"]})
            pending, since_dec, last = [], [], f"d{n}"
        elif k == "evaluator_version" and e.get("version") != "e0":
            vers.append(f"evaluator {e['version']} published at {t}: {str(e.get('note', ''))[:200]}")
        elif k == "stage_summary":
            sid = "evolve-summary" if e["stage"] == "evolve" else "synthesis-summary"
            flush("the " + ("regular" if sid == "evolve-summary" else "synthesis") + " stage summary",
                  "常规阶段小结" if sid == "evolve-summary" else "综合阶段小结")
            out.append({"id": sid, "facts": [f"read: RUN/{e['file']} (the manager's own summary; judge it against "
                                             "the sections above, do not only copy it)"]})
        elif k == "verdict" and e["id"] in d["cands"]:
            since_dec.append(f"{e['id']} {e['status']}")
            since_opt.append(f"{e['id']} {e['status']}")
    flush("the end of the run", "运行结束")
    for dn, sec in segs:  # each decision names the first candidates that received it
        dsec = next((x for x in out if x["id"] == dn), None)
        if dsec is not None:
            dsec["facts"].append("first candidates briefed after it (they received this decision): "
                                 + ", ".join(sec["cands"]))
    best = max(((n, champ[n], d["hid"].get(champ[n])) for n in champ if d["hid"].get(champ[n]) is not None),
               key=lambda x: x[2], default=None)
    fin = [f"ended {ev[-1]['ts'] if ev else '-'}; lineage champions: " +
           ", ".join(f"{n} {c} {r4(d['hid'].get(c))}" for n, c in champ.items()),
           f"best (hidden): {best[1]} in {best[0]} {r4(best[2])}; on equal hidden scores the earlier lineage wins"
           if best else "no champion",
           f"baseline hidden {r4(d['base'])}"]
    if d["final"]:
        f = d["final"]
        fin.append(f"final check of {f.get('id')}: {r4(f.get('hidden'))} (baseline {r4(f.get('baseline'))})")
    out.append({"id": "final", "facts": fin + ["read: the evolution map data <reports>/evolution.json if needed"]})
    for s in out:
        s.setdefault("zh", TITLES.get(s["id"], (s["id"], s["id"]))[0])
        s.setdefault("en", TITLES.get(s["id"], (s["id"], s["id"]))[1])
    return out


def inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)


def md(text: str) -> str:
    """The Markdown subset the reporter writes: #/##/### headings, paragraphs, - and 1. lists, | tables, **, `."""
    out, para, lst, tbl = [], [], None, []

    def flush():
        nonlocal para, lst, tbl
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
        if lst:
            out.append(f"<{lst[0]}>" + "".join(f"<li>{inline(x)}</li>" for x in lst[1]) + f"</{lst[0]}>")
        if tbl:
            rows = [r for r in tbl if not re.fullmatch(r"\|?[\s:|-]+\|?", r)]
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            out.append("<table>" + "".join(
                "<tr>" + "".join(f"<{'th' if i == 0 else 'td'}>{inline(c)}</{'th' if i == 0 else 'td'}>" for c in r)
                + "</tr>" for i, r in enumerate(cells)) + "</table>")
        para, lst, tbl = [], None, []

    for line in text.splitlines():
        s = line.rstrip()
        h = re.match(r"(#{1,4})\s+(.*)", s)
        li = re.match(r"\s*(?:([-*])|(\d+)\.)\s+(.*)", s)
        if not s.strip():
            flush()
        elif h:
            flush()
            lv = len(h.group(1)) + (1 if len(h.group(1)) == 1 else 0)
            m = re.match(r"\[([\w-]+)\]\s*(.*)", h.group(2))
            sid = f" id='sec-{m.group(1)}'" if m and lv == 2 else ""
            out.append(f"<h{lv}{sid}>{inline(m.group(2) if m else h.group(2))}</h{lv}>")
        elif s.lstrip().startswith("|"):
            if para or lst:
                flush()
            tbl.append(s)
        elif li:
            kind = "ul" if li.group(1) else "ol"
            if para or tbl or (lst and lst[0] != kind):
                flush()
            lst = lst or (kind, [])
            lst[1].append(li.group(3))
        elif lst and line.startswith("  "):
            lst[1][-1] += " " + s.strip()
        else:
            if lst or tbl:
                flush()
            para.append(s.strip())
    flush()
    return "\n".join(out)


def check(text: str, lang: str, secs: list[dict]) -> list[str]:
    errs, heads = [], re.findall(r"^##\s+\[([\w-]+)\]", text, re.M)
    want = [s["id"] for s in secs]
    if heads != want:
        errs.append(f"{lang}: section headings must be exactly, in order: {want}; found {heads}")
    for sec in secs:
        sid = sec["id"]
        m = re.search(rf"^##\s+\[{re.escape(sid)}\].*?(?=^##\s+\[|\Z)", text, re.M | re.S)
        if not m or sid == "overview":
            continue
        body = m.group(0)
        if sec.get("cands"):  # v7.15: one ### subsection per candidate, each a decision with all four parts
            for cid in sec["cands"]:
                sm = re.search(rf"^###\s+`?{re.escape(cid)}`?\b.*?(?=^###\s|\Z)", body, re.M | re.S)
                if not sm:
                    errs.append(f"{lang}: section [{sid}] has no '### {cid}' subsection")
                    continue
                miss = [p for p in PARTS[lang] if p not in sm.group(0)]
                if miss:
                    errs.append(f"{lang}: [{sid}] {cid} lacks {', '.join(miss)}")
            continue
        miss = [p for p in PARTS[lang] if p not in body]
        if miss:
            errs.append(f"{lang}: section [{sid}] lacks {', '.join(miss)}")
    return errs


CSS = """
.rep{max-width:1100px;font:14px/1.65 system-ui,'PingFang SC','Noto Sans CJK SC',sans-serif}
.rep h1{font-size:22px}.rep h2{font-size:18px;margin-top:28px;padding-bottom:4px;border-bottom:1px solid var(--bd)}
.rep h3{font-size:15px}.rep table{border-collapse:collapse;margin:8px 0}.rep th,.rep td{border:1px solid var(--bd);
padding:4px 8px;text-align:left;min-width:0}.rep th{background:var(--card)}.rep code{background:var(--card);
padding:0 3px;border-radius:3px}.top{position:sticky;top:0;background:var(--bg);padding:6px 0;z-index:2;
border-bottom:1px solid var(--bd);display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.top button{background:var(--card);color:var(--fg);border:1px solid var(--bd);border-radius:4px;padding:2px 10px;cursor:pointer}
.top button.on{border-color:var(--acc);color:var(--acc)}.nav a{color:var(--acc);font-size:12px;margin-right:8px;text-decoration:none}
.rep p>b:first-child{color:var(--acc);font-weight:700}
.lang{display:none}.lang.on{display:block}.map{margin-top:32px;border-top:2px solid var(--bd);padding-top:8px}
"""

JS = """<script>function L(x){for(const e of document.querySelectorAll('.lang'))e.classList.toggle('on',e.dataset.l==x);
for(const b of document.querySelectorAll('.top button'))b.classList.toggle('on',b.dataset.l==x);}</script>"""


def cmd_outline(run: Path, rep: Path) -> int:
    secs = sections(run)
    (rep / "report-outline.json").write_text(json.dumps(secs, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"RUN = {run}\nREPORTS = {rep}\nSections of the report, in workflow order. Write each file with exactly "
          "these level-2 headings, in this order (the bracketed id first):")
    for s in secs:
        print(f"\n## [{s['id']}] {s['zh']}  |  ## [{s['id']}] {s['en']}")
        for f in s["facts"]:
            print(("" if f.startswith("  ") else "  ") + f)
    print("\n" + json.dumps({"ok": True, "sections": len(secs), "outline": str(rep / "report-outline.json")}))
    return 0


def cmd_render(run: Path, rep: Path) -> int:
    op = rep / "report-outline.json"
    secs = json.loads(op.read_text(encoding="utf-8")) if op.exists() else sections(run)
    errs, body = [], {}
    for lang in ("zh", "en"):
        p = rep / f"report.{lang}.md"
        if not p.exists():
            errs.append(f"missing {p}")
            continue
        text = p.read_text(encoding="utf-8")
        errs += check(text, lang, secs)
        body[lang] = md(text).replace("id='sec-", f"id='{lang}-")
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
        return 1
    d = kevo_graph.build(run, 0.0)
    mp = kevo_graph.render(d, "Evolution map / 进化图: " + run.name).split("</style>", 1)[1]
    navs = {lang: " ".join(f"<a href='#{lang}-{s['id']}'>{html.escape(s[lang])}</a>" for s in secs)
            for lang in ("zh", "en")}
    page = [f"<!doctype html><meta charset='utf-8'><title>Kiro Evolve report {html.escape(run.name)}</title>",
            f"<style>{kevo_graph.CSS}{CSS}</style>{JS}<div class='rep'>",
            "<div class='top'><button data-l='zh' class='on' onclick=\"L('zh')\">中文</button>"
            "<button data-l='en' onclick=\"L('en')\">English</button>"
            + "".join(f"<span class='nav lang{' on' if lang == 'zh' else ''}' data-l='{lang}'>{navs[lang]}</span>"
                      for lang in ("zh", "en")) + "</div>"]
    for lang in ("zh", "en"):
        page.append(f"<div class='lang{' on' if lang == 'zh' else ''}' data-l='{lang}'>{body[lang]}</div>")
    page.append(f"</div><div class='map'>{mp}</div>")
    out = rep / "report.html"
    out.write_text("\n".join(page), encoding="utf-8")
    print(json.dumps({"ok": True, "path": str(out), "sections": len(secs)}))
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["outline", "render"])
    ap.add_argument("--run", required=True)
    ap.add_argument("--reports", required=True)
    a = ap.parse_args(argv)
    run, rep = Path(a.run).resolve(), Path(a.reports).resolve()
    if run in rep.parents or rep == run:
        print(json.dumps({"ok": False, "error": "the report holds hidden scores and must not be written under RUN"}))
        return 1
    rep.mkdir(parents=True, exist_ok=True)
    return cmd_outline(run, rep) if a.cmd == "outline" else cmd_render(run, rep)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
