#!/usr/bin/env python3
"""EXAMPLE version store for a Kiro Evolve run. The builder may copy and adapt it per scenario
(extra fields, other file names); agents call it with parameters and it enforces the data rules.

Layout under RUN (v7.7, see CONTRACT.md):
  setup/scenario.json, setup/tools/kevo_db.py     run configuration (launcher)
  records/events.jsonl                    append-only event log, one JSON object per line
  records/candidates/<id>/                program/ (the program directory), CHANGE.md (by `add`), EVAL.md (by `score`), meta.json
                                          (this tool only), journal.jsonl (its propose / score call records)
  records/lineages/<L>.json               champion and direction history of one lineage
  records/decisions/d<n>.md, journal.jsonl   manager notes and the manager's call records
  records/evaluator/versions/<eN>/, journal.jsonl, spend.jsonl   published evaluator versions, optimize records
  records/reports/                        stage summaries
  work/<role>/                            each agent's working directory (drafts; the evaluator's working copy)

Deliberately absent: any option that carries a hidden score. Hidden scores go to HIDDEN/records/ledger.jsonl
through kevo_ledger.py, which only the verifier runs. RUN holds accepted/rejected only.

V6 additions: lineages are opened and closed during the run (decided by the lineage manager agent,
bounded by the Workflow script, written by the recorder); every proposal names what its proposer
read (--read), and the store checks that list against the proposer's mode.

V7 (asynchronous lineages): there are no rounds. --round carries the candidate's claim number
(1..M for regular candidates, M+n for synthesis candidate n), and a proposer's `brief` event is its
claim record. Scorers run a frozen version records/evaluator/versions/eK; only the evaluator's optimize
call edits the work/evaluator working copy and publishes it with `snapshot`. `state` returns the champions and one
candidate's score versions for the recorder; `draft-reset` restores the working copy to the latest
version; `resume` also reports `issued` and `synth_used`.

Commands (all print JSON; exit 1 with {"error": ...} on any rule violation):
  init      --initial FILE [--lineages N]    (V6: N = 0, lineages are opened with `lineage open`)
  lineage   open  --name L --slot S --from ID --round K --direction TEXT [--kind normal|synthesis]
  lineage   close --name L --round K --reason TEXT
  lineage   direct --name L --round K --direction TEXT
  decision  --round K --file FILE            (copies the manager note to records/decisions/)
  add       --id ID --round K --lineage L --mode M --parent PID [--inspiration IID] --read ID,ID,...
            --program FILE --change FILE
  snapshot  --note TEXT                      (copies work/evaluator into records/evaluator/versions/eN)
  score     --id ID --score X --evaluator-version eN [--report FILE]
  verdict   --id ID --status accepted|rejected|invalid [--note TEXT]
  promote   --lineage L --id ID
  show      --id ID                          (fails if any required file is missing)
  list      [--round K]
  digest    [--lineage L]                    (one row per candidate, all lineages: the global view)
  similar                                    (pairwise line similarity of the open lineages' champions)
  resume    [--finalize]                     (state to rebuild a run, without hidden scores; V7: issued,
                                              synth_used, last_decision, baseline_ref)
  brief     proposer|manager|evaluator --round K --of M [--mode plan|decide|synthesis|score|optimize] ...
            (v7.12, proposer: --session S [--fresh]; later calls of a session list only new or changed files)
  draft-reset                                (V7: restore the eval/ working copy from the latest version)
  baseline-ref --id ID                       (V7: which candidate's hidden check gave the reference baseline)
  journal   --call LABEL [--role R] [--id ID] --file F | --json TEXT
                                             (the call summary -> the journal.jsonl of its object)

Read rules for `add --read` (the ids the proposer actually read; the parent must be one of them):
  mode synthesis: must include the current champion of every non-synthesis lineage, open or closed.
  any other mode: only ids of the proposer's own lineage (its members and the programs in its champion
                  history, which include the program it was opened from) and init.
"""
from __future__ import annotations

import argparse
import fcntl
import fnmatch
import json
import re
import shutil
import sys
import time
from pathlib import Path

# v7.7 layout: RUN/setup (scenario.json, tools), RUN/records (official, written through this tool),
# RUN/work/<role> (each agent's working directory, drafts only).
ROOT = Path(__file__).resolve().parents[2]  # RUN (this file lives in RUN/setup/tools/); `setup` passes --run
if len(sys.argv) > 1 and sys.argv[1] == "setup" and "--run" in sys.argv:
    ROOT = Path(sys.argv[sys.argv.index("--run") + 1]).resolve()
REC = ROOT / "records"
DB = REC / "candidates"
INDEX = REC / "events.jsonl"
LIN = REC / "lineages"
DEC = REC / "decisions"
EVREC = REC / "evaluator"
VERS = EVREC / "versions"
EVAL = ROOT / "work" / "evaluator"  # the evaluator's working copy (drafts); published versions are in VERS
TOOL = ROOT / "setup" / "tools" / "kevo_db.py"
SCEN_FILE = ROOT / "setup" / "scenario.json"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
LIN_RE = re.compile(r"^[A-Z][A-Za-z0-9]{0,7}$")
STATUSES = ("accepted", "rejected", "invalid")
SKIP_IN_SNAPSHOT = {"versions", "notes.md", "__pycache__", "spend.jsonl", ".kiro", "reports", "journal"}


class Fail(Exception):
    pass


def out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def append_event(ev: dict) -> None:
    ev = {"ts": now(), **ev}
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    with open(INDEX, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        f.flush()
        fcntl.flock(f, fcntl.LOCK_UN)


def events() -> list[dict]:
    if not INDEX.exists():
        return []
    rows = []
    with open(INDEX, encoding="utf-8") as f:  # shared lock: writers append under LOCK_EX
        fcntl.flock(f, fcntl.LOCK_SH)
        text = f.read()
        fcntl.flock(f, fcntl.LOCK_UN)
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise Fail(f"index.jsonl line {i} is not JSON: {e}")
    return rows


def meta_path(cid: str) -> Path:
    return DB / cid / "meta.json"


def read_meta(cid: str) -> dict:
    p = meta_path(cid)
    if not p.exists():
        raise Fail(f"unknown candidate {cid}: {p} missing")
    return json.loads(p.read_text(encoding="utf-8"))


def write_meta(cid: str, m: dict) -> None:
    tmp = meta_path(cid).with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(meta_path(cid))


def need_file(path: str, what: str) -> Path:
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        raise Fail(f"{what} {path} is missing or empty")
    return p


def lineage_names() -> list[str]:
    return sorted(p.stem for p in LIN.glob("*.json"))


def read_lineage(name: str) -> dict:
    p = LIN / f"{name}.json"
    if not p.exists():
        raise Fail(f"unknown lineage {name}")
    return json.loads(p.read_text(encoding="utf-8"))


def write_lineage(name: str, d: dict) -> None:
    (LIN / f"{name}.json").write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


def latest_version() -> str | None:
    vs = sorted((p.name for p in VERS.glob("e*") if p.name[1:].isdigit()), key=lambda s: int(s[1:]))
    return vs[-1] if vs else None


def new_lineage(name: str, slot: str, frm: str, rnd: int, direction: str, kind: str) -> dict:
    return {"lineage": name, "slot": slot, "kind": kind, "status": "open", "opened_round": rnd,
            "opened_from": frm, "closed_round": None, "close_reason": None, "champion": frm,
            "direction": direction, "directions": [{"round": rnd, "text": direction, "ts": now()}],
            "history": [{"id": frm, "round": rnd, "ts": now()}]}


def cmd_init(a) -> dict:
    if INDEX.exists():
        raise Fail("already initialised (records/events.jsonl exists)")
    init = need_dir(a.initial, "initial program directory")
    if a.lineages < 0 or a.lineages > 8:
        raise Fail("--lineages must be 0..8")
    (DB / "init").mkdir(parents=True)
    LIN.mkdir(parents=True, exist_ok=True)
    copy_program(init, DB / "init" / PROG_DIR)
    (DB / "init" / "CHANGE.md").write_text("Initial program of the scenario (unchanged).\n", encoding="utf-8")
    m = {"id": "init", "round": 0, "lineage": "*", "mode": "initial", "parent": None,
         "inspiration": None, "evals": [], "status": "accepted", "created": now(),
         "program_sha": program_digest(DB / "init" / PROG_DIR)}  # v7.20: init is checked like every candidate
    write_meta("init", m)
    append_event({"event": "add", "id": "init", "round": 0, "lineage": "*", "mode": "initial", "parent": None})
    DEC.mkdir(parents=True, exist_ok=True)
    names = [f"L{i}" for i in range(1, a.lineages + 1)]
    for i, n in enumerate(names):
        write_lineage(n, new_lineage(n, "abcdefgh"[i], "init", 0, "", "normal"))
    snap = do_snapshot("evaluator as copied from the scenario (unchanged)") if EVAL.is_dir() else None
    return {"ok": True, "lineages": names, "evaluator_version": snap}


def scen() -> dict:
    p = SCEN_FILE  # public fields only, written by the launcher
    if not p.exists():
        raise Fail("RUN/setup/scenario.json missing (the launcher writes it)")
    return json.loads(p.read_text(encoding="utf-8"))


def scen_opt(key: str, default: str) -> str:
    """v7.18: an optional scenario format field; the default when scenario.json or the field is missing."""
    try:
        return str(scen().get(key) or default)
    except Fail:
        return default


CHANGE_MAX = 2500  # characters of a candidate's CHANGE.md (agents/kevo-proposer.json says the same)
PROG_DIR = "program"  # v7.19: every candidate's program is the directory <candidate>/program
JUNK = ("__pycache__", ".git", "node_modules", ".ipynb_checkpoints", ".DS_Store", "*.pyc")


def editable_patterns() -> list[str]:
    """v7.19: scenario field editable (glob patterns on paths relative to the program directory; the launcher
    requires it). Without RUN/setup/scenario.json (store tests) every file is editable."""
    try:
        v = scen().get("editable")
    except Fail:
        v = None
    return [str(x) for x in v] if isinstance(v, list) and v else ["*"]


def is_editable(rel: str) -> bool:
    return any(fnmatch.fnmatchcase(rel, pat) for pat in editable_patterns())


def prog_files(root: Path) -> dict:
    """Files of a program directory by relative POSIX path, without caches and VCS directories."""
    out = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if f.is_file() and not any(fnmatch.fnmatchcase(part, j) for part in rel.parts for j in JUNK):
            out[rel.as_posix()] = f
    return out


def need_dir(path: str, what: str) -> Path:
    d = Path(path)
    if not d.is_dir() or not prog_files(d):
        raise Fail(f"{what} {path} is missing or has no files")
    return d


def frame(text: str) -> list[str]:
    """The lines outside EVOLVE-BLOCK regions (marker lines kept, one placeholder per block). v7.20: lines keep
    their line endings and the text is decoded byte-exactly, so line endings and the final newline count."""
    out, inside = [], False
    for line in text.splitlines(keepends=True):
        if "EVOLVE-BLOCK-START" in line:
            out += [line, "\0block"]
            inside = True
        elif "EVOLVE-BLOCK-END" in line:
            out.append(line)
            inside = False
        elif not inside:
            out.append(line)
    return out


def check_program(cand: Path) -> None:
    """v7.19: a candidate may change only editable files, and inside an editable file with EVOLVE-BLOCK markers
    only the code between the markers; non-editable files stay byte-identical to init; new files must match
    the editable patterns."""
    init, new = prog_files(DB / "init" / PROG_DIR), prog_files(cand)
    bad = []
    for rel, f in init.items():
        g = new.get(rel)
        if not is_editable(rel):
            if g is None or g.read_bytes() != f.read_bytes():
                bad.append(f"{rel} is not editable and was changed or removed")
            continue
        text = f.read_bytes().decode("utf-8", errors="surrogateescape")
        if "EVOLVE-BLOCK-START" in text:
            if g is None:
                bad.append(f"{rel} has EVOLVE-BLOCK markers and may not be removed")
            elif frame(text) != frame(g.read_bytes().decode("utf-8", errors="surrogateescape")):
                bad.append(f"{rel}: only the code between the EVOLVE-BLOCK markers may change")
    bad += [f"{rel} is a new file outside the editable patterns" for rel in new if rel not in init and not is_editable(rel)]
    if bad:
        raise Fail("program rules broken: " + "; ".join(bad[:8]) + (f" (+{len(bad) - 8} more)" if len(bad) > 8 else ""))


def copy_program(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*JUNK))


def program_digest(root: Path) -> str:
    """v7.20: sha256 over the relative paths and bytes of a program directory (caches excluded)."""
    import hashlib
    h = hashlib.sha256()
    for rel, f in prog_files(root).items():
        h.update(rel.encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def scrub_junk(root: Path) -> list[str]:
    """v7.20: remove caches (__pycache__, *.pyc, ...) that a run wrote into a stored program directory."""
    gone = []
    for f in sorted(root.rglob("*"), key=lambda x: -len(x.parts)):
        rel = f.relative_to(root)
        if any(fnmatch.fnmatchcase(part, j) for part in rel.parts for j in JUNK) and f.exists():
            (shutil.rmtree(f) if f.is_dir() and not f.is_symlink() else f.unlink())
            gone.append(rel.as_posix())
    return gone


def stored_program(cid: str, m: dict) -> Path:
    """v7.20: the stored program of a candidate, caches removed, unchanged since `add` (digest in meta.json;
    candidates stored before v7.20 have none)."""
    d = need_dir(str(DB / cid / PROG_DIR), "program directory")
    scrub_junk(d)
    want = m.get("program_sha")
    if want and program_digest(d) != want:
        raise Fail(f"the stored program of {cid} changed after it was registered; records are not edited")
    return d


def score_key() -> str:
    """v7.18: the field of the evaluator's JSON output that holds the score (default combined_score)."""
    return scen_opt("score_key", "combined_score")


def champ_round(lin: dict) -> int:
    v = view().get(lin["champion"]) or {}
    return max(int(lin.get("opened_round") or 0), int(v.get("round") or 0))


def dec_names() -> list[str]:
    if not DEC.exists():
        return []
    return sorted((p.name for p in DEC.glob("d*.md") if p.name[1:-3].isdigit()), key=lambda s: int(s[1:-3]))


def decision_notes() -> list[str]:
    return [str(DEC / n) for n in dec_names()]


def numbered(items: list[str]) -> str:
    return "".join(f"  {i}. {x}\n" for i, x in enumerate(items, 1))


def cand_files(cid: str, names=None) -> list[str]:
    names = names or (PROG_DIR, "CHANGE.md", "EVAL.md")
    return [str(DB / cid / n) for n in names]


def session_reads(session: str) -> tuple[dict, set]:
    """v7.12: files listed to earlier proposer calls of this session, since its last fresh brief.
    Returns {path: epoch of the last brief that listed it} and the files the session wrote itself."""
    seen, own = {}, set()
    if not session:
        return seen, own
    for ev in events():
        if ev.get("event") != "brief" or ev.get("role") != "proposer" or ev.get("session") != session:
            continue
        if ev.get("fresh"):
            seen, own = {}, set()
        for f in ev.get("files") or []:
            seen[f] = float(ev.get("t") or 0)
        if ev.get("id"):  # the program and CHANGE.md this session registered for that call
            own.update(cand_files(ev["id"], (PROG_DIR, "CHANGE.md")))
    return seen, own


def changed_since(f: str, seen: dict, own: set) -> bool:
    if f in own:
        return False
    if f not in seen:
        return True
    try:
        return Path(f).stat().st_mtime > seen[f]
    except OSError:
        return True


def brief_proposer(a, s) -> str:
    lin = read_lineage(a.lineage)
    p, py = lin["champion"], s["python"]
    db = f"{py} {TOOL} "
    w = ROOT / "work" / "proposer" / a.id  # this candidate's drafts
    # Each item: (text, files it stands for; None = a command or instruction, listed on every call).
    items = [(f"{DB}/{p}/ {PROG_DIR}/ (open the files you need), CHANGE.md, EVAL.md (parent)", cand_files(p))]
    if a.mode == "synthesis":
        champs = list(dict.fromkeys(read_lineage(n)["champion"] for n in lineage_names()
                                    if read_lineage(n).get("kind") == "normal"))
        items += [(db + "digest   (every candidate of every lineage)", None),
                  ("every lineage champion: " + ", ".join(champs) + " (" + PROG_DIR + "/, CHANGE.md, EVAL.md)",
                   {c: cand_files(c) for c in champs}),
                  ("CHANGE.md of rejected candidates in the digest, at least the latest of each lineage", None),
                  ("every decision note: " + (", ".join(decision_notes()) or "none yet") + " (the latest is your brief)",
                   {n: [n] for n in decision_notes()})]
    else:
        items.append((db + "digest --lineage " + a.lineage, None))
        rej = sorted([c for c in view().values() if c["lineage"] == a.lineage and c["status"] == "rejected"
                      and c["id"] != a.inspiration], key=lambda c: -c["round"])[:3]
        if rej:
            items.append(("rejected attempts of your lineage: " + ", ".join(c["id"] for c in rej) + " (CHANGE.md, EVAL.md)",
                          {c["id"]: cand_files(c["id"], ("CHANGE.md", "EVAL.md")) for c in rej}))
        if a.inspiration:
            items.append((f"{DB}/{a.inspiration}/ (inspiration)", cand_files(a.inspiration)))
        if decision_notes():
            items.append((decision_notes()[-1] + " (lineage manager's lessons from all lineages)", [decision_notes()[-1]]))
    items.append((f"{EVAL}/notes.md (evaluator log)", [str(EVAL / "notes.md")]))
    a.files = sorted({f for _, fs in items if fs for f in (fs if isinstance(fs, list) else sum(fs.values(), []))})
    seen, own = ({}, set()) if a.fresh else session_reads(a.session)
    new, same = [], []
    for text, fs in items:
        if not seen or fs is None:
            new.append(text)
        elif isinstance(fs, list):
            (new if any(changed_since(f, seen, own) for f in fs) else same).append(text)
        else:  # several objects in one item: name the ones that are new or changed
            ch = [k for k, v in fs.items() if any(changed_since(f, seen, own) for f in v)]
            if not ch:
                same.append(text)
            elif len(ch) == len(fs):
                new.append(text)
            else:
                new.append(text + " -- new or changed since this session read them: " + ", ".join(ch) +
                           "; the others are unchanged")
    if not seen:
        reading = "Required reading:\n" + numbered(new)
    else:
        reading = ("Required reading (this session's earlier calls already read part of it):\n"
                   "  New or changed since this session read them (read these):\n" + numbered(new) +
                   "  Read in this session and unchanged since (do not open them again; read one only if it is no "
                   "longer in your context, for example after a context compaction):\n" +
                   (numbered(same) if same else "  (none)\n") +
                   "  Files of the candidate you registered in an earlier call (" + PROG_DIR + "/, CHANGE.md) are yours; "
                   "its EVAL.md is new. In --read name every id whose files you have read in this session.\n")
    reg = (db + f"add --id {a.id} --round {a.round} --lineage {a.lineage} --mode {a.mode} --parent {p}" +
           (f" --inspiration {a.inspiration}" if a.inspiration else "") +
           f" --read <ids you read, parent included> --program {w}/{PROG_DIR} --change {w}/CHANGE.md")
    free = s.get("free_check", "").replace("EVAL0", str(VERS / "e0" / "run_eval.sh")).replace("CAND", f"{w}/{PROG_DIR}")
    chk = f"Free check: {free}\n" if free else ""
    kind = "synthesis candidate" if a.mode == "synthesis" else f"regular claim {a.round} of {a.of}"
    return (f"Assignment: {kind}, candidate {a.id}, lineage {a.lineage}, parent {p}, mode {a.mode}.\n"
            f"Lineage direction: {lin.get('direction') or '-'}\nTask:\n{s['task']}\n\n" +
            (f"Guidance: {s['proposer_guidance']}\n" if s.get("proposer_guidance") else "") +
            reading + f"Write your files in {w}/. Start the program directory as a copy of the parent's:\n"
            f"    {db}checkout --id {p} --to {w}/{PROG_DIR}\n"
            f"then change it there and write {w}/CHANGE.md. Editable files: {' '.join(editable_patterns())} (paths "
            "relative to the program directory); every other file must stay byte-identical, inside an editable "
            "file with EVOLVE-BLOCK markers only the code between the markers may change, and new files must match "
            "the editable patterns. The add command checks this.\n" + chk +
            f"CHANGE.md may have at most {CHANGE_MAX} characters (add refuses a longer one; aim for {CHANGE_MAX - 300} or less); check before "
            f"registering: python3 -c \"print(len(open('{w}/CHANGE.md', encoding='utf-8').read()))\"\n"
            f"Register with:\n    {reg}\n"
            "(--read takes the ids separated by commas, without spaces, for example init,c1a)\n")




def synth_text(s) -> str:
    return (f"then a synthesis stage of at most {s['synthesis_max']} candidates (you choose the batch sizes)"
            if s.get("synthesis") else "no synthesis stage")


def brief_manager(a, s) -> str:
    # V7: --round is the decision number, --of the regular candidate budget M.
    bounds = (f"Bounds (outside them a decision becomes keep): <= {s['max_lineages']} open lineages; one "
              "open/close/replace per decision; new lineages start from init or a lineage champion; the last open "
              "lineage stays. Lineages run asynchronously: each open lineage has at most one candidate in flight "
              f"and takes the next of the {a.of} regular candidates when it is free (first come, first served), "
              "so every open lineage spends candidates at its own speed. Each candidate costs one proposal, one "
              "public evaluation and one hidden check." +
              (f" Evaluation budget: {s['eval_budget']}" if s.get("eval_budget") else ""))
    store = f"Run the store as {s['python']} {TOOL} (records are under {REC}). "
    head = store + f"Task:\n{s['task']}\n\nPublic files in {EVAL}/: {s['eval_desc']}.\n"
    if a.mode == "plan":
        return (f"PLAN call. {a.of} regular candidates in total, {synth_text(s)}. " + head +
                f"The suggested first lineage count is {s['lineages']} (OpenEvolve: islands); follow or depart from it "
                f"with a reason.\n{bounds}\nWrite your note to ./d0.md.\n")
    if a.mode == "evolve-summary":  # v7.8: one closing summary of the regular stage, before synthesis
        if (REC / "reports" / "evolve-summary.md").exists():  # resume after the summary was registered
            return "EVOLVE SUMMARY call. records/reports/evolve-summary.md is already registered; reply registered true.\n"
        cands = [c for c in view().values() if c["id"] != "init" and c.get("lineage") != "S"]
        per = {}
        for c in sorted(cands, key=lambda c: (c["round"], c["id"])):
            per.setdefault(c["lineage"], []).append(f"{c['id']} ({c['status']})")
        lst = "; ".join(f"{n}: " + ", ".join(v) for n, v in sorted(per.items())) or "none"
        decs = ", ".join(dec_names()[1:]) or "none"  # d0 is the plan; synthesis notes come later
        opts = sorted({ev.get("call") for ev in (json.loads(x) for x in (EVREC / "journal.jsonl").read_text(
            encoding="utf-8").splitlines() if x.strip())} if (EVREC / "journal.jsonl").exists() else set())
        vers = [v.name for v in sorted(VERS.glob("e*"), key=lambda v: int(v.name[1:]) if v.name[1:].isdigit() else 0)]
        return (f"EVOLVE SUMMARY call. The regular stage has ended. Candidates and verdicts per lineage: {lst}. "
                f"{store}Read each lineage file in {LIN}/ (direction history, champions, closed reason), the "
                f"decision notes in {DEC}/, and for each candidate {DB}/<id>/: CHANGE.md, EVAL.md and journal.jsonl "
                "(the records of its propose and score calls). For the lineage decisions (" + decs + ") read their "
                f"notes in {DEC}/ and {DEC}/journal.jsonl; for the evaluator optimizations (" + (", ".join(opts) or "none") +
                f"; published versions: " + ", ".join(vers) + f") read {EVREC}/journal.jsonl, "
                f"{VERS}/<eN>/CHANGE.md and {EVAL}/notes.md. Write ./evolve-summary.md with: per lineage, why it "
                "was opened and its direction (and any change of direction); per candidate in order, what it "
                "changed, its verdict and the public evidence for why it held up or failed; how the lineage ended "
                "(kept open, closed or replaced, and why); a section 'Lineage management' with one entry per "
                "decision: the action (keep, open, close, replace), the direction rewrites, and the reasons and "
                "evidence the note gives; a section 'Evaluator optimization' with one entry per optimize call: "
                "whether it published a new version, what it changed or why it changed nothing, what check on past "
                "verdicts it ran, and which champions it re-scored; across lineages, which mechanisms held up, which "
                "directions did not work, and what the stage leaves for synthesis to combine. Use verdicts, public "
                "scores and the hidden ranking order only. Then register it: kevo_db.py summary --stage evolve "
                "--file evolve-summary.md\n")
    if a.mode == "summary":  # v7.5: one closing summary of the whole synthesis stage
        rows = [c for c in view().values() if c.get("lineage") == "S"]
        lst = ", ".join(f"{c['id']} ({c['status']})" for c in rows) or "none"
        return (f"SYNTHESIS SUMMARY call. The synthesis stage has ended. Candidates and verdicts: {lst}. {store}"
                f"For each synthesis candidate read {DB}/<id>/: CHANGE.md, EVAL.md and journal.jsonl (the records "
                f"of its propose and score calls), and the synthesis decision notes in {DEC}/. Write ./synthesis-summary.md with: the starting program and why; per batch, what "
                "the manager asked to combine; per candidate, which lineages' mechanisms it combined (in words, "
                "with the source candidate ids), its verdict, and the public evidence for why it held up or failed; "
                "what the stage as a whole added or did not add. Use verdicts, public scores and the hidden "
                "ranking order only. Then register it: kevo_db.py summary --stage synthesis --file "
                "synthesis-summary.md\n")
    if a.mode == "synthesis":
        return (f"SYNTHESIS call {a.round}. The regular candidates are used up; lineage S starts from the run's best "
                f"program. Decide how many synthesis candidates to run in the next batch (0 ends the stage; "
                f"{a.ids or '0'} of at most {s['synthesis_max']} remain). " + head +
                f"Write your note to ./d{a.round}.md: it is the brief every synthesis proposer of the batch reads "
                "first (per lineage: what its champion does, what held up, what was rejected; what to combine).\n")
    # The verdicts named in the call are already in the store; lineage changes are recorded after this call.
    return (f"DECISION call {a.round}; {a.ids or '?'} of {a.of} regular candidates are claimed. " + head + bounds + f"\nWrite your note to ./d{a.round}.md.\n")


def brief_evaluator(a, s) -> str:
    py = f"{s['python']} {TOOL}"
    head = (f"Run the store as {py}. Task:\n{s['task']}\n\nPublic evaluator files: {s['eval_desc']}.\n" +
            (f"Budget: {s['eval_budget']}\n" if s.get("eval_budget") else ""))
    ver = latest_version()
    if a.mode == "score":
        # A scorer is pinned to the version published when its brief runs; a later publish does not affect it.
        return (f"SCORE call. {head}Score candidate {a.ids} once with the frozen published version {ver}:\n"
                f"  1. {py} show --id {a.ids}   (if it fails, reply inputs_ok false)\n"
                f"  2. bash {VERS}/{ver}/run_eval.sh {DB}/{a.ids}/{PROG_DIR}   (read {score_key()})\n"
                f"  3. write a short report to reports/{a.ids}.md (a draft in your working directory)\n"
                f"  4. {py} score --id {a.ids} --score <{score_key()}> --evaluator-version {ver} "
                f"--report reports/{a.ids}.md   (copies it to {DB}/{a.ids}/EVAL.md)\n"
                "Do not edit any evaluator file and do not run ./run_eval.sh (the working copy) in a SCORE call.\n")
    return (f"OPTIMIZE call {a.round}. {head}Ideas for changing the evaluator: {s['evaluator_hint']}.\n"
            f"Published version now: {ver}. {a.ids or '?'} verdicts so far, {s['eval_evidence']} new ones were needed "
            f"for this call. Correlation between public scores of {ver} and the hidden scores: "
            f"{a.corr or 'not enough data yet'} (verdicts and scores are in {INDEX}).\n"
            f"Edit the working copy in this directory ({EVAL}), never {VERS}. Publish only if your check on past "
            f"verdicts shows the change helps: run {py} snapshot --note '<what changed, why, and the check>', then "
            f"re-score these lineage champions with the new version (same 4 steps as a score, using "
            f"{VERS}/<new>/run_eval.sh): {a.champions or 'none'}. If you do not publish, run {py} draft-reset to "
            "restore the working copy, and say why in notes.md.\n")


def cmd_brief(a) -> dict:
    s = scen()
    fn = {"proposer": brief_proposer, "manager": brief_manager, "evaluator": brief_evaluator}[a.role]
    print(fn(a, s))
    # Sub-agent transcripts are not kept by every runtime, so the store records that the brief was read.
    ev = {"event": "brief", "role": a.role, "round": a.round, "id": a.id or None,
          "lineage": a.lineage or None, "mode": a.mode or None}
    if a.role == "proposer" and a.session:  # v7.12: what this session has been given, for incremental briefs
        ev.update({"session": a.session, "fresh": bool(a.fresh), "t": time.time(),
                   "files": getattr(a, "files", [])})
    append_event(ev)
    return {"ok": True}


def cmd_setup(a) -> dict:
    """Build the RUN tree from the scenario source: directories, public files, this tool, run_eval.sh,
    notes files, forbidden-name check, init. Run from the kit: kevo_db.py setup --run RUN ..."""
    src = Path(a.src).resolve()
    initial = need_dir(str(src / scen_opt("program_dir", "program")), "initial program directory")  # v7.19
    for d in ("work/proposer", "work/evaluator/reports", "work/manager", "work/recorder", "setup/tools",
              "records/evaluator"):
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    for rel in a.public.split():
        s = src / rel
        if not s.exists():
            raise Fail(f"public file {rel} not in the scenario")
        dst = EVAL / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree(s, dst, dirs_exist_ok=True) if s.is_dir() else shutil.copyfile(s, dst))
    shutil.copyfile(Path(__file__).resolve(), TOOL)
    env = "\n".join(x.strip() for x in (a.env or "").split("&&") if x.strip())
    sh = EVAL / "run_eval.sh"
    # V7: every published version runs from its own directory, so a spend file next to the evaluator would be
    # per version; SPEND_FILE (read by evaluators that keep one) points at one run-wide file unless the caller set it.
    sh.write_text("#!/bin/bash\n" + (env + "\n" if env else "") +
                  "export PYTHONDONTWRITEBYTECODE=1\n" +  # v7.20: no __pycache__ in a stored program
                  f'export SPEND_FILE="${{SPEND_FILE:-{EVREC / "spend.jsonl"}}}"\n' +
                  'D="$(cd "$(dirname "$0")" && pwd)"\n' +
                  # v7.18: scenario field eval_cmd; EVALDIR = this version's directory, PROGRAM = the first argument
                  "exec " + scen_opt("eval_cmd", a.python + " EVALDIR/evaluator.py PROGRAM")
                  .replace("EVALDIR", '"$D"').replace("PROGRAM", '"$1"') + ' "${@:2}"\n', encoding="utf-8")
    sh.chmod(0o755)
    (EVAL / "notes.md").write_text("evaluator log\n", encoding="utf-8")
    (ROOT / "work" / "manager" / "notes.md").write_text("lineage manager log\n", encoding="utf-8")
    bad = [str(p.relative_to(ROOT)) for n in (a.forbidden or "").split() for p in EVAL.rglob(n)]
    bad += [str(Path(a.src) / scen_opt("program_dir", "program") / r) for n in (a.forbidden or "").split()
            for r in prog_files(initial) if fnmatch.fnmatchcase(Path(r).name, n)]
    if bad:
        raise Fail("forbidden files under work/evaluator/ or in the program directory: " + ", ".join(bad))
    a.initial, a.lineages = str(initial), 0
    r = cmd_init(a)
    return {"ok": True, "evaluator_version": r["evaluator_version"], "run_eval": str(sh)}


def cmd_lineage(a) -> dict:
    if a.action == "open":
        if not a.name or not LIN_RE.match(a.name):
            raise Fail(f"bad lineage name {a.name!r}")
        if (LIN / f"{a.name}.json").exists():
            raise Fail(f"lineage {a.name} already exists; names are never reused")
        if not a.slot or not re.match(r"^[a-z]{1,2}$", a.slot):
            raise Fail("--slot must be one or two lower-case letters")
        if any(read_lineage(n).get("slot") == a.slot for n in lineage_names()):
            raise Fail(f"slot {a.slot} is taken")
        m = read_meta(a.from_id or "")
        if m["status"] != "accepted":
            raise Fail(f"{a.from_id} is {m['status']}; a lineage starts from an accepted program or init")
        if not (a.direction or "").strip():
            raise Fail("--direction is required: say what this lineage works on")
        kind = a.kind or "normal"
        if kind not in ("normal", "synthesis"):
            raise Fail("--kind must be normal or synthesis")
        write_lineage(a.name, new_lineage(a.name, a.slot, a.from_id, a.round, a.direction.strip()[:600], kind))
        append_event({"event": "lineage_open", "lineage": a.name, "slot": a.slot, "from": a.from_id,
                      "round": a.round, "kind": kind, "direction": a.direction.strip()[:600]})
        return {"ok": True, "lineage": a.name, "champion": a.from_id}
    lin = read_lineage(a.name or "")
    if lin.get("status") != "open":
        raise Fail(f"lineage {a.name} is {lin.get('status')}")
    if a.action == "close":
        if not (a.reason or "").strip():
            raise Fail("--reason is required")
        others = [n for n in lineage_names() if n != a.name and read_lineage(n).get("status") == "open"
                  and read_lineage(n).get("kind") == "normal"]
        if lin.get("kind") == "normal" and not others:
            raise Fail("cannot close the last open lineage")
        lin.update({"status": "closed", "closed_round": a.round, "close_reason": a.reason.strip()[:600]})
        write_lineage(a.name, lin)
        append_event({"event": "lineage_close", "lineage": a.name, "round": a.round,
                      "reason": a.reason.strip()[:600]})
        return {"ok": True, "lineage": a.name, "status": "closed", "champion": lin["champion"]}
    if a.action == "direct":
        if not (a.direction or "").strip():
            raise Fail("--direction is required")
        lin["direction"] = a.direction.strip()[:600]
        lin["directions"].append({"round": a.round, "text": lin["direction"], "ts": now()})
        write_lineage(a.name, lin)
        append_event({"event": "lineage_direct", "lineage": a.name, "round": a.round, "direction": lin["direction"]})
        return {"ok": True, "lineage": a.name}
    raise Fail("action must be open, close or direct")


def cmd_decision(a) -> dict:
    if a.if_exists and not (Path(a.file).is_file() and Path(a.file).stat().st_size > 0):
        append_event({"event": "decision_missing", "round": a.round, "file": a.file})
        return {"ok": True, "skipped": "decision note missing"}
    src = need_file(a.file, "decision note")
    DEC.mkdir(parents=True, exist_ok=True)
    dst = DEC / f"d{a.round}.md"  # V7: --round is the decision number
    if dst.exists():
        raise Fail(f"{dst.name} exists; one note per decision")
    shutil.copyfile(src, dst)
    append_event({"event": "decision", "round": a.round, "file": f"records/decisions/{dst.name}"})
    return {"ok": True, "file": str(dst)}


def cmd_add(a) -> dict:
    """v7.20: every refusal (program rules or any other rule) is logged as an add_refused event."""
    try:
        return do_add(a)
    except Fail as e:
        lin = a.lineage if isinstance(a.lineage, str) else ""
        append_event({"event": "add_refused", "id": str(a.id)[:40], "lineage": lin[:40], "reason": str(e)[:400]})
        raise


def do_add(a) -> dict:
    if not ID_RE.match(a.id):
        raise Fail(f"bad id {a.id!r}")
    if (DB / a.id).exists():
        raise Fail(f"id {a.id} already exists; ids are never reused")
    read_meta(a.parent)  # parent must exist
    if a.inspiration:
        read_meta(a.inspiration)
    lin = read_lineage(a.lineage)
    if lin.get("status") != "open":
        raise Fail(f"lineage {a.lineage} is {lin.get('status')}")
    if a.parent != lin["champion"]:
        raise Fail(f"parent must be the champion of {a.lineage} ({lin['champion']}), not {a.parent}")
    read = [x.strip() for x in (a.read or "").split(",") if x.strip()]
    for rid in read:
        read_meta(rid)
    if a.parent not in read:
        raise Fail("--read must include the parent: list the ids whose files you read")
    if a.inspiration and a.inspiration not in read:
        raise Fail("--read must include the inspiration")
    if a.mode == "synthesis":
        if lin.get("kind") != "synthesis":
            raise Fail("mode synthesis is only for the synthesis lineage")
        need = [read_lineage(n)["champion"] for n in lineage_names() if read_lineage(n).get("kind") == "normal"]
        miss = [c for c in need if c not in read]
        if miss:
            raise Fail("a synthesis proposal must read every lineage champion; missing: " + ", ".join(miss))
    else:
        own = {h["id"] for h in lin["history"]} | {"init"}
        own |= {c for c, v in view().items() if v.get("lineage") == a.lineage}
        other = [x for x in read if x not in own]
        if other:
            raise Fail("mode " + a.mode + " reads only its own lineage; not of " + a.lineage + ": " + ", ".join(other))
    prog = need_dir(a.program, "program directory")
    check_program(prog)  # v7.19: editable patterns and EVOLVE-BLOCK regions
    change = need_file(a.change, "version note")
    n = len(change.read_text(encoding="utf-8", errors="replace"))
    if n > CHANGE_MAX:  # v7.20: the proposer prompt's limit; a stored note can never be replaced, so refuse now
        raise Fail(f"CHANGE.md has {n} characters; at most {CHANGE_MAX} (shorten it and register again)")
    d = DB / a.id
    d.mkdir(parents=True)
    copy_program(prog, d / PROG_DIR)
    shutil.copyfile(change, d / "CHANGE.md")
    m = {"id": a.id, "round": a.round, "lineage": lin["lineage"], "mode": a.mode, "parent": a.parent,
         "inspiration": a.inspiration, "read": read, "evals": [], "status": "proposed", "created": now(),
         "program_sha": program_digest(d / PROG_DIR)}
    write_meta(a.id, m)
    append_event({"event": "add", "id": a.id, "round": a.round, "lineage": lin["lineage"], "mode": a.mode,
                  "parent": a.parent, "inspiration": a.inspiration, "read": read})
    return {"ok": True, "id": a.id, "files": [PROG_DIR + "/", "CHANGE.md", "meta.json"]}


def do_snapshot(note: str) -> str:
    VERS.mkdir(parents=True, exist_ok=True)
    cur = latest_version()
    nxt = "e0" if cur is None else f"e{int(cur[1:]) + 1}"
    dst = VERS / nxt
    dst.mkdir()
    for p in EVAL.iterdir():
        if p.name in SKIP_IN_SNAPSHOT:
            continue
        if p.is_dir():
            shutil.copytree(p, dst / p.name)
        else:
            shutil.copy(p, dst / p.name)  # keeps the mode: versions/eN/run_eval.sh stays executable
    (dst / "CHANGE.md").write_text(note.strip() + "\n", encoding="utf-8")
    append_event({"event": "evaluator_version", "version": nxt, "note": note.strip()[:300]})
    return nxt


def cmd_snapshot(a) -> dict:
    if not a.note.strip():
        raise Fail("--note is required: say what changed and why")
    return {"ok": True, "version": do_snapshot(a.note)}


JOURNAL_KEYS = {"summary": str, "read": list, "ran": list, "evidence": list, "decision": str}


def check_journal(j: dict) -> dict:
    """v7.3: one call's own summary. Required: summary (one paragraph), read (files or ids opened), ran
    (commands with a one-line result each), evidence (facts the decision rests on, each with its source),
    decision; optional: unverified (what the agent did not check)."""
    if not isinstance(j, dict):
        raise Fail("journal must be a JSON object")
    miss = [k for k, t in JOURNAL_KEYS.items() if not isinstance(j.get(k), t)]
    if miss:
        raise Fail("journal needs " + ", ".join(f"{k} ({JOURNAL_KEYS[k].__name__})" for k in miss))
    if not j["summary"].strip() or not j["decision"].strip():
        raise Fail("journal summary and decision must not be empty")
    for e in j["evidence"]:
        if not (isinstance(e, dict) and e.get("source") and e.get("fact")):
            raise Fail("each evidence item needs source and fact")
    if len(json.dumps(j)) > 20000:
        raise Fail("journal over 20,000 characters; summarise")
    return j


def cmd_journal(a) -> dict:
    if not (a.call or "").strip():
        raise Fail("--call is required (the call label the Workflow gave you)")
    raw = Path(need_file(a.file, "journal file")).read_text(encoding="utf-8") if a.file else a.json
    try:
        j = check_journal(json.loads(raw or ""))
    except json.JSONDecodeError as e:
        raise Fail(f"journal is not JSON: {e}")
    # v7.7: the record goes with its object: a candidate's propose and score calls to the candidate, the
    # manager's calls to records/decisions, the evaluator's optimize calls to records/evaluator.
    if a.id and (DB / a.id).is_dir():
        jf = DB / a.id / "journal.jsonl"
    elif a.role == "kevo-manager":
        jf = DEC / "journal.jsonl"
    elif a.role == "kevo-evaluator":
        jf = EVREC / "journal.jsonl"
    else:
        jf = REC / "journal.jsonl"  # a call whose candidate never registered
    jf.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": now(), "call": a.call.strip()[:80], "role": a.role or "", "id": a.id or None, **j}
    rel = str(jf.relative_to(ROOT))
    if jf.exists():  # v7.20: one record per call; a repeated journal command keeps the first (append-only)
        for line in jf.read_text(encoding="utf-8").splitlines():
            try:
                old = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (old.get("call"), old.get("role"), old.get("id")) == (row["call"], row["role"], row["id"]):
                return {"ok": True, "call": row["call"], "file": rel, "already_recorded": True}
    with open(jf, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        fcntl.flock(f, fcntl.LOCK_UN)
    append_event({"event": "journal", "call": row["call"], "role": row["role"], "id": row["id"], "file": rel})
    return {"ok": True, "call": row["call"], "file": rel}


def cmd_summary(a) -> dict:
    """v7.5/v7.8: a stage summary written by the manager -> RUN/records/reports/<stage>-summary.md (one per
    stage): evolve (the regular stage) and synthesis."""
    if a.stage not in ("evolve", "synthesis"):
        raise Fail("--stage must be evolve or synthesis")
    src = need_file(a.file, "summary")
    dst = REC / "reports" / f"{a.stage}-summary.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise Fail(f"{dst.name} exists; one summary per stage")
    shutil.copyfile(src, dst)
    rel = str(dst.relative_to(ROOT))
    append_event({"event": "stage_summary", "stage": a.stage, "file": rel})
    return {"ok": True, "file": rel}


def cmd_baseline_ref(a) -> dict:
    """Record which candidate's hidden check gave the run's reference baseline (an id, never a number)."""
    read_meta(a.id)
    if any(ev["event"] == "baseline_ref" for ev in events()):
        raise Fail("the baseline reference is already recorded")
    append_event({"event": "baseline_ref", "id": a.id})
    return {"ok": True, "id": a.id}


def cmd_draft_reset(a) -> dict:
    """Restore the eval/ working copy from the latest published version (files the version holds;
    notes.md, reports/ and spend.jsonl stay)."""
    ver = latest_version()
    if ver is None:
        raise Fail("no published evaluator version")
    src = VERS / ver
    for p in src.iterdir():
        if p.name in ("CHANGE.md", "__pycache__"):
            continue
        dst = EVAL / p.name
        if p.is_dir():
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(p, dst)
        else:
            shutil.copy(p, dst)
    append_event({"event": "evaluator_draft_reset", "version": ver})
    return {"ok": True, "restored_from": ver}


def cmd_score(a) -> dict:
    m = read_meta(a.id)
    if not (VERS / a.evaluator_version).is_dir():
        raise Fail(f"evaluator version {a.evaluator_version} not in records/evaluator/versions; snapshot first")
    # V7: a scorer keeps the version it started with; a version published meanwhile does not void it
    stored_program(a.id, m)
    if any(ev.get("version") == a.evaluator_version for ev in m["evals"]):
        raise Fail(f"{a.id} already has a score under {a.evaluator_version}; one score per version")
    if a.report:
        shutil.copyfile(need_file(a.report, "report"), DB / a.id / "EVAL.md")
    m["evals"].append({"score": a.score, "version": a.evaluator_version, "ts": now()})
    write_meta(a.id, m)
    append_event({"event": "score", "id": a.id, "score": a.score, "version": a.evaluator_version})
    return {"ok": True, "id": a.id, "score": a.score, "version": a.evaluator_version}


def cmd_verdict(a) -> dict:
    if a.if_exists and not meta_path(a.id).exists():  # a proposal that never registered
        return {"ok": True, "id": a.id, "skipped": "not in the store"}
    m = read_meta(a.id)
    if a.status not in STATUSES:
        raise Fail(f"status must be one of {STATUSES}")
    if a.status != "invalid" and not m["evals"]:
        raise Fail(f"{a.id} has no evaluator score; it cannot be accepted or rejected")
    if a.status == "accepted":
        stored_program(a.id, m)
    m["status"] = a.status
    write_meta(a.id, m)
    append_event({"event": "verdict", "id": a.id, "status": a.status, "note": (a.note or "")[:300]})
    return {"ok": True, "id": a.id, "status": a.status}


def cmd_promote(a) -> dict:
    lin = read_lineage(a.lineage)
    m = read_meta(a.id)
    if m["status"] != "accepted":
        raise Fail(f"{a.id} is {m['status']}, only accepted candidates become champions")
    stored_program(a.id, m)
    if m["lineage"] != a.lineage:
        raise Fail(f"{a.id} belongs to {m['lineage']}, not {a.lineage}")
    if lin.get("status") != "open":  # V7: the script closes a lineage only after its in-flight candidate
        raise Fail(f"lineage {a.lineage} is {lin.get('status')}")
    lin["champion"] = a.id
    lin["history"].append({"id": a.id, "round": m["round"], "ts": now()})
    write_lineage(a.lineage, lin)
    append_event({"event": "promote", "lineage": a.lineage, "id": a.id})
    return {"ok": True, "lineage": a.lineage, "champion": a.id}


def cmd_show(a) -> dict:
    m = read_meta(a.id)
    stored_program(a.id, m)
    need_file(str(DB / a.id / "CHANGE.md"), "CHANGE.md")
    has_eval = (DB / a.id / "EVAL.md").exists()
    return {"ok": True, "meta": m, "dir": str(DB / a.id), "has_eval_report": has_eval}


def cmd_checkout(a) -> dict:
    """v7.20: copy the stored program of a candidate into a draft directory (replaced if it exists)."""
    src = stored_program(a.id, read_meta(a.id))
    dst = Path(a.to)
    if dst.name != PROG_DIR:
        raise Fail(f"--to must end in /{PROG_DIR}")
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    copy_program(src, dst)
    return {"ok": True, "id": a.id, "to": str(dst), "files": list(prog_files(dst))}


def cmd_check_program(a) -> dict:
    """v7.20: the add rules (editable patterns, EVOLVE-BLOCK regions) on a directory; writes nothing. Run the
    copy in RUN/setup/tools: it needs the run's scenario.json for the editable patterns."""
    if not SCEN_FILE.exists():
        raise Fail("this copy of kevo_db.py is not inside a launched run (no setup/scenario.json next to it); "
                   "run RUN/setup/tools/kevo_db.py of the run instead")
    check_program(need_dir(a.program, "program directory"))
    return {"ok": True, "program": a.program, "editable": editable_patterns()}


def view() -> dict:
    cands = {}
    for ev in events():
        cid = ev.get("id")
        if ev["event"] == "add":
            cands[cid] = {k: ev.get(k) for k in ("id", "round", "lineage", "mode", "parent", "inspiration")}
            cands[cid].update({"status": "accepted" if cid == "init" else "proposed", "score": None,
                               "version": None})
        elif ev["event"] == "score" and cid in cands:
            cands[cid]["score"], cands[cid]["version"] = ev["score"], ev["version"]
        elif ev["event"] == "verdict" and cid in cands:
            cands[cid]["status"] = ev["status"]
    return cands


def lineage_rows() -> list[dict]:
    rows = []
    for n in lineage_names():
        d = read_lineage(n)
        rows.append({k: d.get(k) for k in ("lineage", "slot", "kind", "status", "champion", "direction",
                                           "opened_round", "opened_from", "closed_round")})
    return rows


def cmd_list(a) -> dict:
    rows = list(view().values())
    if a.round is not None:
        rows = [r for r in rows if r["round"] == a.round]
    return {"ok": True, "candidates": rows,
            "champions": {n: read_lineage(n)["champion"] for n in lineage_names()},
            "lineages": lineage_rows(), "evaluator_version": latest_version()}


def first_line(p: Path) -> str:
    if not p.exists():
        return ""
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip().lstrip("#").strip()
        if s and not s.lower().startswith(("parent", "candidate", "lineage", "read")):
            return s[:200]
    return ""


def cmd_digest(a) -> dict:
    rows = []
    for c in view().values():
        if a.lineage and c["lineage"] != a.lineage:
            continue
        r = dict(c)
        r["change"] = first_line(DB / c["id"] / "CHANGE.md")
        r["eval_report"] = first_line(DB / c["id"] / "EVAL.md")
        rows.append(r)
    decs = dec_names()
    lrows = [r for r in lineage_rows() if not a.lineage or r["lineage"] == a.lineage]
    return {"ok": True, "candidates": rows, "lineages": lrows,
            "decision_notes": [str(DEC / d) for d in decs],
            "evaluator_version": latest_version()}


def block(cid: str) -> list[str]:
    # v7.19: the editable files of the program directory; in a file with EVOLVE-BLOCK markers only the blocks
    out = []
    for rel, f in prog_files(DB / cid / PROG_DIR).items():
        if not is_editable(rel):
            continue
        lines, inside, keep = f.read_text(encoding="utf-8", errors="replace").splitlines(), False, []
        marked = any("EVOLVE-BLOCK-START" in x for x in lines)
        for x in lines:
            if "EVOLVE-BLOCK-START" in x or "EVOLVE-BLOCK-END" in x:
                inside = "START" in x
            elif inside or not marked:
                keep.append(x)
        out += [rel + ":"] + [x.strip() for x in keep if x.strip() and not x.strip().startswith("#")]
    return out


def cmd_similar(a) -> dict:
    import difflib
    champs = [(d["lineage"], d["champion"]) for d in lineage_rows() if d["status"] == "open"]
    pairs = []
    for i in range(len(champs)):
        for j in range(i + 1, len(champs)):
            (la, ca), (lb, cb) = champs[i], champs[j]
            r = 1.0 if ca == cb else difflib.SequenceMatcher(None, block(ca), block(cb)).ratio()
            pairs.append({"a": la, "b": lb, "a_id": ca, "b_id": cb, "similarity": round(r, 3)})
    return {"ok": True, "pairs": pairs,
            "method": "difflib ratio over non-comment lines of the editable files (only their EVOLVE-BLOCKs where marked)"}


def cmd_resume(a) -> dict:
    cands = view()
    if a.finalize:  # mark candidates of an interrupted round invalid, then report the rebuilt state
        for c in [c for c in cands.values() if c["status"] == "proposed"]:
            m = read_meta(c["id"])
            m["status"] = "invalid"
            write_meta(c["id"], m)
            append_event({"event": "verdict", "id": c["id"], "status": "invalid", "note": "interrupted"})
        # an accepted verdict whose promote was cut off: promote it now, in round order
        for c in sorted([c for c in cands.values() if c["status"] == "accepted" and c["id"] != "init"],
                        key=lambda c: (c["round"], c["id"])):
            lin = read_lineage(c["lineage"])
            if lin.get("status") == "open" and c["id"] not in {h["id"] for h in lin["history"]}:
                lin["champion"] = c["id"]
                lin["history"].append({"id": c["id"], "round": c["round"], "ts": now(), "by": "resume"})
                write_lineage(c["lineage"], lin)
                append_event({"event": "promote", "lineage": c["lineage"], "id": c["id"], "by": "resume"})
        cands = view()
    rows = lineage_rows()
    for r in rows:  # round of the last champion change, and the champion history (ids, in order)
        ch = cands.get(r["champion"]) or {}
        r["last_accept"] = max(int(r.get("opened_round") or 0), int(ch.get("round") or 0))
        r["history"] = [h["id"] for h in read_lineage(r["lineage"])["history"]]
    last = max([c["round"] for c in cands.values()] or [0])
    incomplete = [c["id"] for c in cands.values() if c["status"] == "proposed"]
    # V7 claims: a proposer's brief (or add) event is the claim record; a claimed number counts as used
    claims, synth = set(), set()
    for ev in events():
        if (ev["event"] == "brief" and ev.get("role") == "proposer") or (ev["event"] == "add" and ev.get("id") != "init"):
            (synth if ev.get("mode") == "synthesis" else claims).add(ev.get("id") if ev.get("mode") == "synthesis"
                                                                     else int(ev.get("round") or 0))
    decs = [int(n[1:-3]) for n in dec_names()]
    seq = {}  # v7.2: ids count per lineage (c<k><slot>); the highest k claimed, so a claimed id is never reissued
    for ev in events():
        m = re.match(r"^c(\d+)[a-z]{1,2}$", str(ev.get("id") or ""))
        if m and ev.get("lineage") and ev["event"] in ("brief", "add"):
            seq[ev["lineage"]] = max(seq.get(ev["lineage"], 0), int(m.group(1)))
    # Ids are never reused, so an interrupted round is not repeated: its unfinished candidates are
    # marked invalid (by the caller, with `verdict --status invalid`) and the run continues at last+1.
    return {"ok": True, "last_round": last, "incomplete": incomplete, "next_round": last + 1,
            "champions": {n: read_lineage(n)["champion"] for n in lineage_names()},
            "lineages": rows, "evaluator_version": latest_version(),
            "issued": max(claims or {0}), "synth_used": len(synth), "last_decision": max(decs or [0]),
            "baseline_ref": next((ev["id"] for ev in events() if ev["event"] == "baseline_ref"), ""),
            "lineage_seq": seq,
            "candidates": [c for c in cands.values() if c["id"] != "init"]}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Kiro Evolve example version store")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("--initial", required=True); p.add_argument("--lineages", type=int, default=0)
    p = sub.add_parser("lineage"); p.add_argument("action", choices=["open", "close", "direct"])
    p.add_argument("--name", required=True); p.add_argument("--round", type=int, required=True)
    p.add_argument("--slot"); p.add_argument("--from", dest="from_id"); p.add_argument("--direction")
    p.add_argument("--kind"); p.add_argument("--reason")
    p = sub.add_parser("decision"); p.add_argument("--round", type=int, required=True); p.add_argument("--file", required=True)
    p.add_argument("--if-exists", action="store_true")
    p = sub.add_parser("digest"); p.add_argument("--lineage")
    p = sub.add_parser("setup")
    for k in ("--run", "--src", "--public", "--python"):
        p.add_argument(k, required=True)
    p.add_argument("--forbidden", default=""); p.add_argument("--env", default="")
    sub.add_parser("similar")
    p = sub.add_parser("add")
    for k in ("--id", "--lineage", "--mode", "--parent", "--program", "--change", "--read"):
        p.add_argument(k, required=True)
    p.add_argument("--round", type=int, required=True); p.add_argument("--inspiration")
    p = sub.add_parser("snapshot"); p.add_argument("--note", required=True)
    sub.add_parser("draft-reset")
    p = sub.add_parser("baseline-ref"); p.add_argument("--id", required=True)
    p = sub.add_parser("summary"); p.add_argument("--stage", required=True); p.add_argument("--file", required=True)
    p = sub.add_parser("journal"); p.add_argument("--call", required=True); p.add_argument("--role", default="")
    p.add_argument("--id", default=""); p.add_argument("--file"); p.add_argument("--json")
    p = sub.add_parser("score"); p.add_argument("--id", required=True); p.add_argument("--score", type=float, required=True)
    p.add_argument("--evaluator-version", required=True); p.add_argument("--report")
    p = sub.add_parser("verdict"); p.add_argument("--id", required=True); p.add_argument("--status", required=True)
    p.add_argument("--note"); p.add_argument("--if-exists", action="store_true")
    p = sub.add_parser("promote"); p.add_argument("--lineage", required=True); p.add_argument("--id", required=True)
    p = sub.add_parser("show"); p.add_argument("--id", required=True)
    p = sub.add_parser("checkout"); p.add_argument("--id", required=True); p.add_argument("--to", required=True)
    p = sub.add_parser("check-program"); p.add_argument("--program", required=True)
    p = sub.add_parser("list"); p.add_argument("--round", type=int)
    p = sub.add_parser("resume"); p.add_argument("--finalize", action="store_true")
    p = sub.add_parser("brief"); p.add_argument("role", choices=["proposer", "manager", "evaluator"])
    p.add_argument("--round", type=int, required=True); p.add_argument("--of", type=int, required=True)
    for k in ("--id", "--lineage", "--mode", "--inspiration", "--ids", "--champions", "--corr", "--session"):
        p.add_argument(k, default="")
    p.add_argument("--fresh", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        if argv[:1] == ["add"] and INDEX.exists():  # v7.20: a malformed add call is a refused add too
            rid = argv[argv.index("--id") + 1] if "--id" in argv[:-1] else ""
            append_event({"event": "add_refused", "id": rid[:40], "lineage": "",
                          "reason": "bad arguments: " + " ".join(argv[1:])[:300]})
        raise
    fn = {"init": cmd_init, "add": cmd_add, "snapshot": cmd_snapshot, "score": cmd_score,
          "verdict": cmd_verdict, "promote": cmd_promote, "show": cmd_show, "list": cmd_list,
          "resume": cmd_resume, "lineage": cmd_lineage, "decision": cmd_decision, "digest": cmd_digest,
          "similar": cmd_similar, "setup": cmd_setup, "brief": cmd_brief, "draft-reset": cmd_draft_reset,
          "baseline-ref": cmd_baseline_ref, "journal": cmd_journal, "summary": cmd_summary,
          "checkout": cmd_checkout, "check-program": cmd_check_program}[a.cmd]
    try:
        out(fn(a))
        return 0
    except Fail as e:
        out({"ok": False, "error": str(e)})
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
