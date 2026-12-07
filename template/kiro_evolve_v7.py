# Kiro Evolve V7 template: run as is for every scenario (v7.17: nothing is edited per scenario; scenario
# knowledge comes in through the args, see SCENARIO.md); the code implements CONTRACT.md. Asynchronous
# lineages: no rounds; each open lineage claims the next of M regular candidates when it is free.
# Role instructions: agents; assignment text: kevo_db.py brief.
TEMPLATE_VERSION = "v7.20 (2026-12-04: stored programs are checked and kept free of caches; refused adds are logged)"

META = {
    "name": "kiro-evolve-v7",
    "description": "Kiro Evolve V7: asynchronous agent-managed lineages, per-candidate scoring, synthesis batches.",
    "phases": ["setup", "evolve", "synthesis", "final"],
}

# ---------------------------------------------------------------- CONTRACT: schemas
B = {"type": "boolean"}
N = {"type": "number"}
S = {"type": "string"}
I = {"type": "integer"}


def obj(props, req):
    return {"type": "object", "properties": props, "required": req}


def arr(item):
    return {"type": "array", "items": item}


SETUP_SCHEMA = obj({"ok": B, "score": N, "note": S}, ["ok"])
PLAN_SCHEMA = obj({"inputs_ok": B, "note_written": B, "reason": S,
                   "lineages": arr(obj({"direction": S}, ["direction"]))}, ["inputs_ok", "note_written", "lineages"])
MANAGE_SCHEMA = obj({"inputs_ok": B, "note_written": B,
                     "action": {"type": "string", "enum": ["keep", "open", "close", "replace"]},
                     "target": S, "from": S, "direction": S, "reason": S,
                     "directions": arr(obj({"lineage": S, "text": S}, ["lineage", "text"]))},
                    ["inputs_ok", "note_written", "action"])
SYNTH_SCHEMA = obj({"inputs_ok": B, "note_written": B, "count": I, "reason": S}, ["inputs_ok", "note_written", "count"])
PROPOSAL_SCHEMA = obj({"inputs_ok": B, "registered": B, "read": arr(S), "change_summary": S},
                      ["inputs_ok", "registered", "change_summary"])
SCORE_SCHEMA = obj({"inputs_ok": B, "score": N, "version": S, "note": S}, ["inputs_ok"])
OPT_SCHEMA = obj({"published": B, "version": S, "rescored": arr(S), "note": S}, ["published", "version"])
VERIFY_SCHEMA = obj({"inputs_ok": B, "baseline_hidden": N, "cand_hidden": N, "cand_ok": B, "ledger_ok": B,
                     "cost_usd": N, "note": S}, ["inputs_ok", "cand_ok", "ledger_ok"])
RECORD_SCHEMA = obj({"inputs_ok": B, "ok": B, "failed_step": S,
                     "champions": arr(obj({"lineage": S, "id": S}, ["lineage", "id"])),
                     "scores": arr(obj({"id": S, "version": S}, ["id", "version"]))}, ["inputs_ok", "ok"])
LIN_KEYS = ["lineage", "slot", "kind", "status", "champion", "opened_round", "opened_from"]
RESUME_SCHEMA = obj({"ok": B, "issued": I, "synth_used": I, "last_decision": I, "baseline_ref": S,
                     "lineage_seq": {"type": "object", "additionalProperties": I},
                     "lineages": arr(obj({"lineage": S, "slot": S, "kind": S, "status": S, "champion": S,
                                          "direction": S, "opened_round": I, "opened_from": S}, LIN_KEYS)),
                     "attempts": arr(obj({"id": S, "lineage": S, "round": I, "mode": S, "status": S, "score": N}, []))},
                    ["ok", "issued", "lineages"])
SUMMARY_SCHEMA = obj({"inputs_ok": B, "registered": B, "note": S}, ["inputs_ok", "registered"])
GRAPH_SCHEMA = obj({"ok": B, "path": S, "note": S, "agents_ok": B}, ["ok"])
REPORT_SCHEMA = obj({"ok": B, "path": S, "sections": N, "note": S}, ["ok"])
LEDGER_SCHEMA = obj({"ok": B, "baseline_hidden": N,
                     "entries": arr(obj({"id": S, "hidden": N, "baseline": N, "ok": B}, []))}, ["ok", "entries"])

SLOTS = "abcdefgh"


def num(x, default=0.0):
    if isinstance(x, bool):
        return default
    if isinstance(x, (int, float)):
        return float(x)
    return default


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def r4(x):
    return "-" if x is None else str(round(num(x), 4))


def clean(x, n):
    # safe inside single-quoted shell arguments; quotes become typographic ones, cut at a word boundary
    s = str(x if x is not None else "").replace("'", "’").replace('"', "”").replace("\n", " ")
    if len(s) > n:
        s = s[:n]
        if " " in s[n // 2:]:
            s = s[:s.rindex(" ")]
    return s


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxy = 0.0
    sxx = 0.0
    syy = 0.0
    for i in range(n):
        sxy = sxy + (xs[i] - mx) * (ys[i] - my)
        sxx = sxx + (xs[i] - mx) * (xs[i] - mx)
        syy = syy + (ys[i] - my) * (ys[i] - my)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / ((sxx ** 0.5) * (syy ** 0.5))


def unique(xs):
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


# ---------------------------------------------------------------- STRATEGY (tested defaults; not edited per scenario)
# Mode of a lineage's next candidate (a MODE_TEXT key). Stagnation counts this lineage's finished
# candidates since its hidden score last rose beyond rise_margin (a tie is accepted but is not progress).
def choose_mode(lin, insp):
    if lin["done"] == 0:
        return "start"
    stagn = lin["done"] - lin["last_improve"]
    if stagn >= 2 and lin["last_mode"] != "bold":
        return "bold"
    if stagn >= 1 and insp is not None:
        return "recombine"
    if stagn >= 1:
        return "explore"
    return "refine"


MODE_TEXT = {
    "start": "START: make the lineage direction the core of your change; do not repeat other lineages' work.",
    "refine": ("REFINE: fix the weakness that most limits the parent on unseen items (its EVAL.md, the "
               "rejected attempts); keep what made it win."),
    "recombine": "RECOMBINE: bring the most useful idea of the inspiration into the parent; merge only that part.",
    "explore": "EXPLORE: change a different component than this lineage's recent attempts changed.",
    "bold": ("BOLD: design a substantially different approach within the direction, from the parent or "
             "the initial program (candidate init); avoid rejected directions."),
    "synthesis": ("SYNTHESIS: you start from the run's best program and are the first to read all lineages; "
                  "combine what held up, avoid what was rejected anywhere."),
}
# One focus per synthesis candidate of a batch (cycled).
SYNTH_FOCUS = [
    "Combine: bring in another lineage champion's mechanism that fixes a weakness in the parent's EVAL.md.",
    "Repair: fix the failure that recurs across lineages with the smallest change that removes its cause.",
]
# v7.17: the lineage manager's scenario hint is no longer a constant here; it is the optional scenario field
# manager_hint, passed in the args (hint() below).
# Reasoning effort per call (v7.9), looked up by the call label's first word, then by the role agent; a call
# that matches neither runs at the agent's default. Recorder and verifier calls only run commands the
# prompt spells out, and a score call runs a fixed 4-step recipe, so they do not need long reasoning.
# Proposer, manager and optimizer calls are not listed: they keep the default.
CALL_EFFORT = {"score": "low", "kevo-recorder": "low", "kevo-verifier": "low"}


# recombine: best rejected attempt of the same lineage by hidden score (id only leaves this script), <= 2 uses.
def best_inspiration(pop, champ_ids, lineage):
    best = None
    for e in pop:
        if e.get("lineage") != lineage:
            continue
        if e["id"] in champ_ids or e.get("hidden") is None or e.get("status") != "rejected":
            continue
        if e.get("insp_uses", 0) >= 2:
            continue
        if best is None or e["hidden"] > best["hidden"]:
            best = e
    return best
# ---------------------------------------------------------------- end STRATEGY


# ---------------------------------------------------------------- CONTRACT: prompts
def P(a, k):
    # CONTRACT (v7.7): RUN/setup, RUN/records, RUN/work/<role>; HIDDEN/setup, HIDDEN/scenario, HIDDEN/records
    r = a["run_root"]
    h = a["hidden_root"]
    return {"db": r + "/setup/tools/kevo_db.py", "cand": r + "/records/candidates", "vers": r + "/records/evaluator/versions",
            "proposer": r + "/work/proposer", "evaluator": r + "/work/evaluator", "manager": r + "/work/manager",
            "recorder": r + "/work/recorder", "verifier": h + "/scenario", "ledger": h + "/setup/tools/kevo_ledger.py",
            "graph": h + "/setup/tools/kevo_graph.py", "report": h + "/setup/tools/kevo_report.py",
            "reporter": h + "/work/reporter"}[k]


def prog_dir(a):
    # v7.19: every candidate's program is the directory <candidate>/program (kevo_db.py PROG_DIR)
    return "program"


def skey(a):
    # v7.18: scenario field score_key (the score field of the evaluator's JSON output)
    return a.get("score_key") or "combined_score"


def setup_run_prompt(a):
    # The launcher already built RUN (kevo_db.py setup), so this agent never gets the scenario source path.
    db = a["python"] + " " + P(a, "db")
    return ("Score the initial program. Run, in order:\n  1. " + db + " show --id init   (must print ok true)\n"
            "  2. bash " + P(a, "vers") + "/e0/run_eval.sh " + P(a, "cand") + "/init/" + prog_dir(a) + "   (read "
            + skey(a) + "; may take minutes)\n  3. " + db + " score --id init --score <" + skey(a) + "> "
            "--evaluator-version e0\nReply JSON: ok (true if every step passed), score, note (one line).")


def brief(a, role, k, extra):
    # The assignment text is built by the store from RUN/scenario.json and the version store.
    return ("Run " + a["python"] + " " + P(a, "db") + " brief " + role + " --round " + str(k) + " --of " +
            str(a["M"]) + extra + "\nand read everything it prints: that is your assignment.\n")


def hint(a):
    # v7.17: optional scenario field manager_hint (written by the builder, may be empty); only the lineage
    # manager's PLAN, DECISION and SYNTHESIS calls get it
    h = str(a.get("manager_hint") or "").strip()
    return ("Scenario hint: " + h + "\n") if h else ""


def manager_prompt(a, st, d, lins, ranking):
    rows = ""
    for o in st["since_list"]:
        rows = (rows + "  " + o["id"] + " | " + o["lineage"] + " | " + o["mode"] + " | eval " + r4(o["eval"]) +
                " (" + str(o["version"] or "-") + ") | " + o["status"] + (" (tie)" if o.get("tie") else "") + "\n")
    lrows = ""
    for lin in open_normal(lins):
        lrows = (lrows + "  " + lin["name"] + ": champion " + lin["champ"] + ", candidates done " + str(lin["done"]) +
                 ", done since its hidden score rose beyond noise " + str(lin["done"] - lin["last_improve"]) +
                 (", one in flight" if lin["busy"] else "") + ", direction: " + clean(lin["direction"], 600) + "\n")
    allowed = unique(["init"] + [lin["champ"] for lin in lins if lin["kind"] == "normal"])
    return ("DECISION call. " + brief(a, "manager", d, " --mode decide --ids " + str(st["issued"])) +
            "PRIVATE (decide with it, never write it into a note): tie marks and rise counts below. Verdicts since "
            "your last decision (already recorded; tie = accepted with the same hidden score as the champion):\n" +
            rows + "Open lineages now:\n" + lrows + "Hidden ranking of open champions (best first, '=' equal): " +
            ranking + "\nAllowed starting programs: " + ", ".join(allowed) + "\nA lineage that has done 3 or more "
            "candidates since its hidden score rose, while enough regular candidates remain, is a candidate for "
            "replace or close; say why if you keep it.\n" + hint(a))


def synth_prompt(a, st, d, ranking):
    left = a["synthesis_max"] - st["synth_used"]
    return ("SYNTHESIS call. " + brief(a, "manager", d, " --mode synthesis --ids " + str(left)) +
            "Hidden ranking of all lineage champions (best first): " + ranking + "\nSynthesis batches so far: " +
            (", ".join([str(x) for x in st["synth_batches"]]) or "none") + "\nReply count (0..." + str(left) +
            ") for the next batch.\n" + hint(a))


def proposer_prompt(a, n, cid, lin, mode, insp_id, focus, sess, fresh):
    # v7.12: the brief lists only new or changed files on later calls of a session; --fresh on its first call in
    # this workflow invocation (a new session, or the first call after a resume) gives the full reading list.
    x = (" --id " + cid + " --lineage " + lin["name"] + " --mode " + mode + ((" --inspiration " + insp_id) if insp_id else "") +
         " --session " + sess + (" --fresh" if fresh else ""))
    return (brief(a, "proposer", n, x) + "Mode: " + MODE_TEXT[mode] + "\n" + (("Focus: " + focus + "\n") if focus else ""))


def score_prompt(a, cid):
    return "SCORE call. " + brief(a, "evaluator", 0, " --mode score --ids " + cid)


def optimize_prompt(a, st, o, champ_ids, corr):
    c = "" if corr is None else " --corr " + str(round(corr, 3))
    return ("OPTIMIZE call. " + brief(a, "evaluator", o, " --mode optimize --ids " + str(st["verdicts"]) +
                                     " --champions " + ",".join(champ_ids) + c))


def verifier_prompt(a, cid):
    py = a["python"]
    prog = P(a, "cand") + "/" + cid + "/" + prog_dir(a)
    meta = P(a, "cand") + "/" + cid + "/meta.json"
    # v7.20: the check runs on a stored program; it must not write __pycache__ into it
    env = "export PYTHONDONTWRITEBYTECODE=1 && " + ((a["verify_env"] + " && ") if a.get("verify_env") else "")
    return (
        "Candidate " + cid + ". Input check: " + py + " -c \"import json,sys; m=json.load(open('" + meta +
        "')); sys.exit(0 if m['evals'] else 1)\"  must exit 0; if it does not, reply inputs_ok false.\n"
        "Check command, run exactly:\n    " + env + a["verify_cmd"].replace("CAND", prog) + "\n" +
        a["verify_desc"] + "\n"
        "Then append the result: " + py + " " + P(a, "ledger") + " add --id " + cid + " --hidden <cand_hidden> "
        "--baseline <baseline_hidden> --ok <true|false>\nReply with the check JSON of your role.")


def final_prompt(a, cid):
    py = a["python"]
    prog = P(a, "cand") + "/" + cid + "/" + prog_dir(a)
    # v7.20: the check runs on a stored program; it must not write __pycache__ into it
    env = "export PYTHONDONTWRITEBYTECODE=1 && " + ((a["verify_env"] + " && ") if a.get("verify_env") else "")
    return (
        "Final check of the run's best program, " + cid + ". Run exactly:\n    " + env +
        a["final_cmd"].replace("CAND", prog) + "\n" + a.get("final_desc", "") + "\n"
        "Then: " + py + " " + P(a, "ledger") + " add --kind final --id " + cid + " --hidden <cand_hidden> "
        "--baseline <baseline_hidden> --ok <true|false>\nReply with the check JSON of your role (inputs_ok true).")


def graph_prompt(a):
    # STEP: the evolution map. It shows hidden scores, so it is drawn in HIDDEN by a fixed script, never in RUN.
    return ("Draw the run's evolution map. Run exactly:\n    " + a["python"] + " " + P(a, "graph") + " --run " +
            a["run_root"] + " --out " + a["reports_root"] + "/evolution.html --margin " + str(a["rise_margin"]) +
            (("\nThen check that the role agents built at launch were not changed during the run:\n    sha256sum -c " +
              a["agents_manifest"] + "\nagents_ok = true only if every line ends in OK.") if a.get("agents_manifest") else "") +
            "\nReply JSON: ok (it printed ok true), path (the out path it printed), note (its summary line), agents_ok.")


def report_prompt(a):
    # STEP (v7.14): the bilingual run report, one section per workflow stage; it holds hidden scores, so it is
    # written outside RUN by its own role, after the map.
    t = a["python"] + " " + P(a, "report") + " "
    x = " --run " + a["run_root"] + " --reports " + a["reports_root"]
    return ("REPORT call. Write the run report.\n  Outline: " + t + "outline" + x + "\n  Render:  " + t + "render" +
            x + "\nReply JSON: ok (render printed ok true), path (the report.html it printed), "
            "sections (its section count), note (one line).")


def record_prompt(a, k, verdicts, promotions, extra):
    # k: claim number of the candidates recorded (0 when none). verdicts: [id, status, note, scored].
    py = a["python"] + " " + P(a, "db")
    steps = []
    seen = [v[0] for v in verdicts if v[3]]
    lst = py + " list" + ("" if k is None else " --round " + str(k))  # None: a batch, list all
    if seen:
        steps.append(lst + "   (check that these ids all appear: " +
                     ", ".join(seen) + ")")
    for v in verdicts:
        steps.append(py + " verdict --id " + v[0] + " --status " + v[1] + " --note '" +
                     clean(v[2], 160) + "'" + ("" if v[3] else " --if-exists"))
    for p in promotions:
        steps.append(py + " promote --lineage " + p[0] + " --id " + p[1])
    for x in extra:
        steps.append(py + " " + x)
    steps.append(lst + "   (read its champions map)")
    txt = ""
    for i in range(len(steps)):
        txt = txt + "  " + str(i + 1) + ". " + steps[i] + "\n"
    return "Record. Run these steps in order:\n" + txt + "Reply with the record JSON of your role."


def resume_run_prompt(a):
    return ("Run: " + a["python"] + " " + P(a, "db") + " resume --finalize\nReply JSON copied from its output: ok, "
            "issued, synth_used, last_decision, baseline_ref, lineage_seq, lineages (lineage, slot, kind, status, champion, direction, "
            "opened_round, opened_from), attempts (its candidates: id, lineage, round, mode, status, score).")


def resume_hidden_prompt(a):
    return ("Run: " + a["python"] + " " + P(a, "ledger") + " dump\nReply JSON: ok, baseline_hidden (the baseline of "
            "the FIRST entry, 0 if none), entries (list of {id, hidden, baseline, ok}).")


def journal_step(a, label, agent):
    # CONTRACT (v7.3/v7.7): every call except the recorder's ends by writing its own summary as data; the store
    # files it with its object (a candidate's propose / score calls under records/candidates/<id>/), the
    # verifier's goes to HIDDEN/records/journal.jsonl.
    py = a["python"]
    if agent == "kevo-recorder":
        return ""
    if agent in ("kevo-verifier", "kevo-reporter"):  # v7.14: the reporter's journal may hold hidden numbers too
        return ("\nLast step, journal: " + py + " " + P(a, "ledger") + " journal --call '" + label + "' --json "
                "'<your call summary as one-line JSON>'\n")
    f = "journal/" + label.replace(" ", "-") + ".json"
    cid = label.split()[1] if label.startswith(("propose ", "score ")) else ""
    return ("\nLast step, journal: write your call summary JSON to " + f + " (mkdir -p journal) and run " + py +
            " " + P(a, "db") + " journal --call '" + label + "' --role " + agent + ((" --id " + cid) if cid else "") +
            " --file " + f + " (it must print ok true).\n")


def sess_name(a, key):
    # CONTRACT (v7.6): a reused session per sequential caller; names are global in Kiro Crew, so the run is in them
    if not key or a.get("session_reuse") is False:
        return None
    return "kevo:" + a["run_root"].split("/")[-1] + ":" + key


def agent_call(ctx, prompt, schema, cwd, label, agent, phase, sess=None):
    # Installed agent definitions are the normal path. With role_dir (launcher --role-files, agent
    # definitions not installed) the default agent reads its role from the kit file instead.
    # sess: one caller that never runs two calls at once (a lineage's proposer or scorer, the manager,
    # the optimizer, a synthesis slot) keeps one session, so it does not redo earlier reading.
    prompt = prompt + journal_step(ctx.args, label, agent)
    kw = {"schema": schema, "cwd": cwd, "label": label, "phase": phase}
    eff = CALL_EFFORT.get(label.split(" ")[0]) or CALL_EFFORT.get(agent)  # CONTRACT (v7.9): STRATEGY table
    if eff and (ctx.args or {}).get("call_effort") is not False:
        kw["effort"] = eff
    name = sess_name(ctx.args or {}, sess)
    if name:
        kw["session"] = name
        prompt = ("(Reused session: earlier calls of this session, if any, are above. Use what you already know, "
                  "but files may have changed since: re-read what this assignment names as new.)\n" + prompt)
    rd = (ctx.args or {}).get("role_dir")
    if rd:
        prompt = ("Your role definition is the prompt field of " + rd + "/" + agent + ".json. Read that file "
                  "first and follow it; then do this call:\n\n" + prompt)
        return ctx.agent(prompt, **kw)
    return ctx.agent(prompt, agent=agent, **kw)


def find_lineage(lins, name):
    for lin in lins:
        if lin["name"] == name:
            return lin
    return None


def open_normal(lins):
    # a lineage marked closing still finishes its in-flight candidate but no longer counts as open
    return [lin for lin in lins if lin["status"] == "open" and lin["kind"] == "normal" and not lin["closing"]]


def hidden_ranking(lins, kinds):
    xs = []
    for lin in lins:
        if lin["kind"] not in kinds or (kinds == ["normal"] and lin not in open_normal(lins)):
            continue
        v = lin["champ_hidden"] if lin["champ_hidden"] is not None else -1.0
        j = 0
        while j < len(xs) and xs[j][0] >= v:
            j = j + 1
        xs.insert(j, [v, lin["name"]])
    s = ""
    for i in range(len(xs)):
        if i > 0:
            s = s + (" = " if xs[i][0] == xs[i - 1][0] else " > ")
        s = s + xs[i][1]
    return s


def new_lineage(lins, direction, frm, frm_hidden, d):
    n = len([lin for lin in lins if lin["kind"] == "normal"])
    return {"name": "L" + str(n + 1), "slot": SLOTS[n], "kind": "normal", "status": "open", "champ": frm,
            "champ_hidden": frm_hidden, "done": 0, "last_improve": 0, "last_mode": "", "opened": d,
            "direction": clean(direction, 600), "closing": False, "close_by_worker": False, "busy": False,
            "exited": False, "seq": 0}


# CONTRACT: bounds on the lineage manager. Returns the applied decision: the new lineage (if any),
# the lineage to close (if any), direction rewrites, and the reasons for anything refused.
def validate_decision(a, st, lins, d):
    out = {"action": "keep", "close": None, "open": None, "directions": [], "refused": []}
    if d is None or not d.get("inputs_ok"):
        out["refused"].append("no usable decision")
        return out
    act = d.get("action") or "keep"
    if act not in ("keep", "open", "close", "replace"):
        out["refused"].append("unknown action " + clean(act, 20))
        act = "keep"
    opn = open_normal(lins)
    total = len([lin for lin in lins if lin["kind"] == "normal"])
    champs = {}
    for lin in lins:
        if lin["kind"] == "normal":
            champs[lin["champ"]] = lin["champ_hidden"]
    champs["init"] = st["base_hidden"]
    if act in ("open", "replace") and st["issued"] >= a["M"]:
        out["refused"].append(act + ": no regular candidates left")
        act = "keep"
    tgt = find_lineage(lins, d.get("target") or "")
    if act in ("close", "replace") and (tgt is None or tgt not in opn):
        out["refused"].append(act + ": " + clean(d.get("target"), 20) + " is not an open lineage")
        act = "keep"
    if act == "close" and len(opn) <= 1:
        out["refused"].append("close: it is the last open lineage")
        act = "keep"
    if act == "open" and len(opn) >= a["max_lineages"]:
        out["refused"].append("open: already " + str(len(opn)) + " open lineages")
        act = "keep"
    if act in ("open", "replace"):
        frm = d.get("from") or "init"
        if frm not in champs or not clean(d.get("direction"), 600).strip() or total >= len(SLOTS):
            out["refused"].append(act + ": start " + clean(frm, 20) + " is not init or a champion, or no "
                                  "direction, or no slot left")
            act = "keep"
        else:
            out["open"] = new_lineage(lins, d.get("direction"), frm, champs[frm], st["dec_n"])
    if act in ("close", "replace"):
        out["close"] = tgt["name"]
    out["action"] = act
    seen = []
    for x in d.get("directions") or []:
        lin = find_lineage(lins, x.get("lineage") or "")
        txt = clean(x.get("text"), 600).strip()
        if lin is None or lin not in opn or not txt or lin["name"] in seen or lin["name"] == out["close"]:
            continue
        seen.append(lin["name"])
        out["directions"].append([lin["name"], txt])
    return out


def open_cmd(nl, d):
    return ("lineage open --name " + nl["name"] + " --slot " + nl["slot"] + " --from " + nl["champ"] + " --round " +
            str(d) + " --direction='" + nl["direction"] + "'")


def close_cmd(name, d, why):
    return "lineage close --name " + name + " --round " + str(d) + " --reason '" + clean(why, 120) + "'"


def note_cmd(a, d):
    return "decision --if-exists --round " + str(d) + " --file " + P(a, "manager") + "/d" + str(d) + ".md"


async def record_step(ctx, a, k, verdicts, promotions, extra, expect, label, ph, st):
    # One recorder call; returns "" or the reason the run must stop. expect: [lineage, champion] pairs the
    # store must show afterwards (only the lineages this call changed: other workers record concurrently).
    rc = await agent_call(ctx, record_prompt(a, k, verdicts, promotions, extra), RECORD_SCHEMA, P(a, "recorder"), label,
                          "kevo-recorder", ph)
    if rc is None or not rc.get("inputs_ok") or not rc.get("ok"):
        return label + " failed (step " + str((rc or {}).get("failed_step", "?")) + ")"
    for s in rc.get("scores") or []:  # evaluator versions as the store recorded them
        v = str(s.get("version") or "")
        if v:
            st["store_ver"][s.get("id")] = v
            if v not in st["versions"]:
                st["versions"].append(v)
    for p in st["pairs"]:
        p[0] = st["store_ver"].get(p[3], p[0])
    got = {}
    for c in rc.get("champions") or []:
        got[c.get("lineage")] = c.get("id")
    bad = [x[0] for x in expect if got.get(x[0]) != x[1]]
    if bad:
        return label + ": the store's champions differ from the script's for " + ", ".join(bad)
    return ""


async def store_champion(ctx, a, name, ph):
    # after a failed record call: the lineage's champion as the store holds it now (None if unreadable)
    rc = await agent_call(ctx, record_prompt(a, 0, [], [], []), RECORD_SCHEMA, P(a, "recorder"), "reread store " + name,
                          "kevo-recorder", ph)
    for c in (rc or {}).get("champions") or []:
        if c.get("lineage") == name:
            return c.get("id")
    return None


def make_thunk(fn, args):
    async def t():
        return await fn(*args)
    return t


# ---------------------------------------------------------------- CONTRACT: control flow
async def run_candidate(ctx, a, st, g, ph):
    # g: {id, n (claim number), lin, mode, insp, focus}. Returns the entry; acceptance is decided by judge().
    run = a["run_root"]
    lin = g["lin"]
    e = {"id": g["id"], "n": g["n"], "lineage": lin["name"], "mode": g["mode"], "parent": lin["champ"],
         "insp": g["insp"], "eval": None, "version": None, "hidden": None, "base": None, "status": "no proposal",
         "why": "", "change": "", "insp_uses": 0, "read": []}
    sk = "prop-" + g["skey"]
    fresh = sk not in st["prop_sessions"]
    if fresh:
        st["prop_sessions"].append(sk)
    p = await agent_call(ctx, proposer_prompt(a, g["n"], g["id"], lin, g["mode"], g["insp"], g["focus"], sk, fresh),
                         PROPOSAL_SCHEMA, P(a, "proposer"), "propose " + g["id"], "kevo-proposer", ph, sess=sk)
    e["change"] = clean((p or {}).get("change_summary", ""), 400)
    e["read"] = [clean(x, 40) for x in ((p or {}).get("read") or [])][:30]
    if p is None or not p.get("inputs_ok") or not p.get("registered"):
        e["status"] = "parent missing" if (p is not None and not p.get("inputs_ok")) else "no proposal"
        return e
    sc = await agent_call(ctx, score_prompt(a, g["id"]), SCORE_SCHEMA, P(a, "evaluator"), "score " + g["id"],
                          "kevo-evaluator", ph, sess="score-" + g["skey"])
    if sc is None or not sc.get("inputs_ok") or not is_num(sc.get("score")):
        e["status"] = "invalid"
        e["why"] = "no evaluator score"
        return e
    e["eval"] = float(sc["score"])
    e["version"] = str(sc.get("version") or "")
    vf = await agent_call(ctx, verifier_prompt(a, g["id"]), VERIFY_SCHEMA, P(a, "verifier"), "verify " + g["id"],
                          "kevo-verifier", ph)
    if vf is not None and is_num(vf.get("cost_usd")):
        st["hidden_cost"] = st["hidden_cost"] + float(vf["cost_usd"])
    if vf is not None and is_num(vf.get("baseline_hidden")):
        st["bases"].append(float(vf["baseline_hidden"]))
    if vf is None or not vf.get("inputs_ok"):
        e["status"] = "invalid"
        e["why"] = "verifier input check failed or no result"
        return e
    if st["base_hidden"] is None and is_num(vf.get("baseline_hidden")):
        st["base_hidden"] = float(vf["baseline_hidden"])  # the first baseline reading is the run's reference
        st["base_id"] = g["id"]
    if not vf.get("cand_ok") or not is_num(vf.get("cand_hidden")) or vf.get("ledger_ok") is not True:
        # Fixed text: the verifier's own note may contain hidden numbers and must not reach RUN.
        e["status"] = "invalid"
        e["why"] = "hidden check reported the candidate invalid or its result was not recorded"
        return e
    e["hidden"] = float(vf["cand_hidden"])
    e["base"] = float(vf["baseline_hidden"]) if is_num(vf.get("baseline_hidden")) else None
    e["status"] = "verified"
    st["pairs"].append([e["version"], e["eval"], e["hidden"], e["id"]])
    return e


def judge(a, st, lins, e):
    # CONTRACT: acceptance rule, per lineage: hidden score at least the lineage champion's. Updates memory.
    lin = find_lineage(lins, e["lineage"])
    for x in lins:  # a lineage opened from init before any hidden check ran gets the baseline now
        if x["champ_hidden"] is None and x["champ"] == "init":
            x["champ_hidden"] = st["base_hidden"]
    lin["done"] = lin["done"] + 1
    if e["status"] != "verified":  # invalid, no proposal or parent missing: recorded as invalid
        return
    ref = lin["champ_hidden"]
    if ref is not None and e["hidden"] >= ref:
        e["status"] = "accepted"
        e["tie"] = e["hidden"] == ref  # kept in script memory and the result only, never written to RUN
        if e["hidden"] > ref + a["rise_margin"]:  # STRATEGY: a rise counts for stagnation only above the margin
            lin["last_improve"] = lin["done"]
        lin["champ"] = e["id"]
        lin["champ_hidden"] = e["hidden"]
    else:
        e["status"] = "rejected"


def verdict_of(e):
    st = e["status"] if e["status"] in ("accepted", "rejected") else "invalid"
    return [e["id"], st, e["why"] or e["status"], e["eval"] is not None]


async def record_entries(ctx, a, st, lins, entries, snap, ph):
    # Record the verdicts (and promotions) of entries of one lineage; snap = [lin, champ, champ_hidden,
    # last_improve] before judge(). On failure memory follows the store and the run stops.
    lin = snap[0]
    verdicts = [verdict_of(e) for e in entries]
    promos = [[e["lineage"], e["id"]] for e in entries if e["status"] == "accepted"]
    k = entries[0]["n"] if len(entries) == 1 else None
    extra = []
    if not st["base_recorded"] and st["base_id"] in [e["id"] for e in entries]:
        extra.append("baseline-ref --id " + st["base_id"])  # which check gave the reference (an id, no number)
    err = await record_step(ctx, a, k, verdicts, promos, extra, [[lin["name"], lin["champ"]]],
                            "record " + entries[-1]["id"], ph, st)
    if extra and not err:
        st["base_recorded"] = True
    if err:
        sid = await store_champion(ctx, a, lin["name"], ph)
        hit = [e for e in entries if e["id"] == sid and e["hidden"] is not None]
        if sid != lin["champ"]:
            lin["champ"] = sid if hit else snap[1]
            lin["champ_hidden"] = hit[0]["hidden"] if hit else snap[2]
            lin["last_improve"] = snap[3]
        for e in entries:
            if e["status"] == "accepted" and sid != e["id"]:
                e["why"] = "acceptance not recorded in the store"
        st["stopped"] = st["stopped"] or err
    for e in entries:
        e["version"] = st["store_ver"].get(e["id"], e["version"])
        st["timeline"].append([e["n"], e["id"], e["lineage"], e["mode"], e["status"]])
    return err


def latest_corr(st):
    # correlation under the newest evaluator version that has 3 or more score pairs
    for v in reversed(st["versions"]):
        cur = [p for p in st["pairs"] if p[0] == v]
        if len(cur) >= 3:
            return pearson([p[1] for p in cur], [p[2] for p in cur])
    return None


def triggers(ctx, a, st, lins, pop):
    # Checked by a worker right after it recorded a verdict; no await between check and flag (single-threaded).
    tasks = []
    if st["stopped"] or st["issued"] >= a["M"]:
        return tasks
    if a["eval_evidence"] > 0 and not st["opt_busy"] and st["since_opt"] >= a["eval_evidence"]:
        st["opt_busy"] = True
        st["since_opt"] = 0
        tasks.append(make_thunk(optimize, [ctx, a, st, lins]))
    if not st["mgr_busy"] and st["since_dec"] >= max(1, len(open_normal(lins))):
        st["mgr_busy"] = True
        st["since_dec"] = 0
        tasks.append(make_thunk(manage, [ctx, a, st, lins, pop]))
    return tasks


async def worker(ctx, a, st, lins, pop, lin):
    # One lineage: claim the next regular candidate when free, until M is used up, the lineage is closed or
    # the run stopped. A triggered task is forked: ctx.parallel([task, rest of this loop]).
    while True:
        if lin["closing"]:
            lin["exited"] = True
            if lin["close_by_worker"]:
                err = await record_step(ctx, a, 0, [], [], [close_cmd(lin["name"], st["dec_n"], "manager decision")],
                                        [], "close " + lin["name"], "evolve", st)
                st["stopped"] = st["stopped"] or err
                lin["status"] = "closed"
                lin["closing"] = False
            return
        if st["stopped"] or st["issued"] >= a["M"]:
            lin["exited"] = True
            return
        st["issued"] = st["issued"] + 1  # CONTRACT: first come, first served; no await since the check above
        n = st["issued"]
        lin["busy"] = True
        insp = best_inspiration(pop, [x["champ"] for x in lins], lin["name"])
        mode = choose_mode(lin, insp)
        insp_id = ""
        if mode == "recombine" and insp is not None:
            insp_id = insp["id"]
            insp["insp_uses"] = insp.get("insp_uses", 0) + 1
        lin["last_mode"] = mode
        lin["seq"] = lin["seq"] + 1  # CONTRACT: ids count per lineage (c<k><slot>); n stays the global claim
        g = {"id": "c" + str(lin["seq"]) + lin["slot"], "n": n, "lin": lin, "mode": mode, "insp": insp_id, "focus": "",
             "skey": lin["name"]}
        e = await run_candidate(ctx, a, st, g, "evolve")
        snap = [lin, lin["champ"], lin["champ_hidden"], lin["last_improve"]]
        judge(a, st, lins, e)
        rec_err = await record_entries(ctx, a, st, lins, [e], snap, "evolve")
        pop.append(e)
        lin["busy"] = False
        st["verdicts"] = st["verdicts"] + 1
        st["since_dec"] = st["since_dec"] + 1
        if e["status"] in ("accepted", "rejected"):
            st["since_opt"] = st["since_opt"] + 1
        if not rec_err:  # the manager is only shown verdicts the store holds
            st["since_list"].append({"id": e["id"], "lineage": e["lineage"], "mode": e["mode"], "eval": e["eval"],
                                     "version": e["version"], "status": e["status"], "tie": bool(e.get("tie"))})
        ctx.log("claim " + str(n) + "/" + str(a["M"]) + " " + e["id"] + " " + e["mode"] + " " + e["status"] +
                "; champions " + ", ".join([x["name"] + "=" + x["champ"] for x in open_normal(lins)]) +
                (("; " + st["stopped"]) if st["stopped"] else ""))
        tasks = triggers(ctx, a, st, lins, pop)
        if tasks:
            tasks.append(make_thunk(worker, [ctx, a, st, lins, pop, lin]))
            await ctx.parallel(tasks)
            return


async def optimize(ctx, a, st, lins):
    st["opt_n"] = st["opt_n"] + 1
    o = st["opt_n"]
    champs = unique([x["champ"] for x in open_normal(lins)])
    trig = st["verdicts"]  # verdicts when the call was triggered
    r = await agent_call(ctx, optimize_prompt(a, st, o, champs, latest_corr(st)), OPT_SCHEMA, P(a, "evaluator"),
                         "optimize o" + str(o), "kevo-evaluator", "evolve", sess="optimizer")
    pub = bool((r or {}).get("published"))
    v = str((r or {}).get("version") or "")
    if pub and v and v not in st["versions"]:
        st["versions"].append(v)
    st["optimizations"].append({"call": o, "after_verdicts": trig, "published": pub,
                                "version": v, "note": clean((r or {}).get("note"), 200)})
    st["opt_busy"] = False


async def manage(ctx, a, st, lins, pop):
    st["dec_n"] = st["dec_n"] + 1
    d = st["dec_n"]
    pr = manager_prompt(a, st, d, lins, hidden_ranking(lins, ["normal"]))
    st["since_list"] = []
    trig = st["issued"]  # claims when the decision was triggered (more are claimed while it runs)
    m = await agent_call(ctx, pr, MANAGE_SCHEMA, P(a, "manager"), "manage d" + str(d), "kevo-manager",
                         "evolve", sess="manager")
    dec = validate_decision(a, st, lins, m)
    dec["decision"] = d
    dec["after_claims"] = trig
    dec["applied_at_claims"] = st["issued"]
    dec["reason"] = clean((m or {}).get("reason"), 300)
    tgt = find_lineage(lins, dec["close"] or "")
    if tgt is not None:
        tgt["closing"] = True  # its worker claims nothing more
    cmds = []
    expect = []
    if dec["open"]:
        cmds.append(open_cmd(dec["open"], d))
        expect.append([dec["open"]["name"], dec["open"]["champ"]])
    closed_now = tgt is not None and bool(tgt.get("exited"))
    if closed_now:
        cmds.append(close_cmd(tgt["name"], d, "manager: " + dec["action"]))
    for x in dec["directions"]:
        cmds.append("lineage direct --name " + x[0] + " --round " + str(d) + " --direction='" + x[1] + "'")
    if (m or {}).get("note_written"):
        cmds.append(note_cmd(a, d))
    err = ""
    if cmds:
        err = await record_step(ctx, a, 0, [], [], cmds, expect, "record d" + str(d), "evolve", st)
    newlin = None
    if err:
        st["stopped"] = st["stopped"] or err
        dec["failed"] = True
    else:
        if dec["open"]:
            newlin = dec["open"]
            lins.append(newlin)
        for x in dec["directions"]:
            find_lineage(lins, x[0])["direction"] = x[1]
        if closed_now:
            tgt["status"] = "closed"
            tgt["closing"] = False
        elif tgt is not None and tgt.get("exited"):  # its worker left while the open above was being recorded
            err = await record_step(ctx, a, 0, [], [], [close_cmd(tgt["name"], d, "manager: " + dec["action"])], [],
                                    "close " + tgt["name"], "evolve", st)
            st["stopped"] = st["stopped"] or err
            tgt["status"] = "closed"
            tgt["closing"] = False
        elif tgt is not None:
            tgt["close_by_worker"] = True  # recorded by its worker after the in-flight candidate
    if dec["open"]:
        dec["open"] = [dec["open"]["name"], dec["open"]["champ"], dec["open"]["direction"]]
    st["decisions"].append(dec)
    st["mgr_busy"] = False
    if newlin is not None:
        await worker(ctx, a, st, lins, pop, newlin)  # this task becomes the new lineage's worker


async def plan_lineages(ctx, a, st, lins):
    p = await agent_call(ctx, "PLAN call. " + brief(a, "manager", 0, " --mode plan") + hint(a), PLAN_SCHEMA,
                         P(a, "manager"), "plan lineages", "kevo-manager", "setup", sess="manager")
    dirs = []
    refused = []
    if p is not None and p.get("inputs_ok"):
        for x in p.get("lineages") or []:
            t = clean(x.get("direction"), 600).strip()
            if t and len(dirs) < a["max_lineages"]:
                dirs.append(t)
            elif t:
                refused.append("plan: lineage beyond max_lineages dropped: " + t[:80])
    if not dirs:
        ctx.log("plan: no usable plan from the lineage manager; opening " + str(a["lineages"]) + " default lineages")
        for i in range(a["lineages"]):
            dirs.append("general improvement of the program (the planner gave no usable plan)")
    new = []
    for t in dirs:
        new.append(new_lineage(lins + new, t, "init", None, 0))
    cmds = [open_cmd(nl, 0) for nl in new]
    if p is not None and p.get("note_written"):
        cmds.append(note_cmd(a, 0))
    err = await record_step(ctx, a, 0, [], [], cmds, [[nl["name"], "init"] for nl in new], "record plan", "setup", st)
    if err:
        return err
    for nl in new:
        lins.append(nl)
    st["decisions"].append({"decision": 0, "action": "plan", "lineages": [[nl["name"], nl["direction"]] for nl in new],
                            "reason": clean((p or {}).get("reason"), 300), "refused": refused})
    ctx.log("plan: opened " + ", ".join([nl["name"] for nl in new]))
    return ""


def rebuild(a, st, lins, pop, rs, hid, bases):
    # Resume: the version store is the only source (asynchronous calls are not replayed in a fixed order).
    att = sorted(rs.get("attempts") or [], key=lambda x: [int(x.get("round") or 0), str(x.get("id"))])
    for e in att:
        pop.append({"id": e.get("id"), "n": int(e.get("round") or 0), "lineage": e.get("lineage"),
                    "mode": e.get("mode") or "", "status": e.get("status"), "eval": num(e.get("score")),
                    "hidden": hid.get(e.get("id")), "base": bases.get(e.get("id")), "insp_uses": 0})
    for r in rs.get("lineages") or []:
        name = r.get("lineage")
        c = r.get("champion") or "init"
        lin = new_lineage([], r.get("direction"), c, hid.get(c), int(r.get("opened_round") or 0))
        lin.update({"name": name, "slot": r.get("slot") or "", "kind": r.get("kind") or "normal",
                    "status": r.get("status") or "open"})
        best = hid.get(r.get("opened_from") or "init")
        own = [e for e in pop if e["lineage"] == name]
        for i in range(len(own)):  # stagnation: last strict rise along this lineage's candidates (ties do not count)
            h = own[i]["hidden"]
            if own[i]["status"] == "accepted" and h is not None:
                if best is not None and h > best + a["rise_margin"]:
                    lin["last_improve"] = i + 1
                best = h
            lin["last_mode"] = own[i]["mode"]
        lin["done"] = len(own)
        lin["seq"] = int((rs.get("lineage_seq") or {}).get(name) or 0)  # claims of this lineage, briefs included
        lins.append(lin)


async def setup_or_resume(ctx, a, st, lins, pop):
    rec = P(a, "recorder")
    ctx.phase("setup")
    if not a.get("resume"):  # the launcher built RUN and HIDDEN (v7.7: HIDDEN too); score init, then plan
        s = await agent_call(ctx, setup_run_prompt(a), SETUP_SCHEMA, rec, "setup RUN", "kevo-recorder", "setup")
        if s is None or not s.get("ok"):
            return "setup of RUN failed: " + clean((s or {}).get("note"), 300)
        return await plan_lineages(ctx, a, st, lins)
    rs = await agent_call(ctx, resume_run_prompt(a), RESUME_SCHEMA, rec, "resume RUN", "kevo-recorder", "setup")
    rh = await agent_call(ctx, resume_hidden_prompt(a), LEDGER_SCHEMA, P(a, "verifier"), "resume HIDDEN",
                          "kevo-verifier", "setup")
    if rs is None or rh is None or not rs.get("ok") or not rh.get("ok"):
        return "resume failed: version store or ledger could not be read"
    hid = {}
    bases = {}
    for e in rh.get("entries") or []:
        if e.get("ok") and is_num(e.get("hidden")):
            hid[e.get("id")] = float(e["hidden"])
        if is_num(e.get("baseline")):
            bases[e.get("id")] = float(e["baseline"])
    ref = str(rs.get("baseline_ref") or "")
    if ref in bases:  # the live run recorded which candidate's check gave its reference baseline
        st["base_hidden"] = bases[ref]
        st["base_id"] = ref
        st["base_recorded"] = True
    elif (rh.get("entries") or []) and is_num(rh.get("baseline_hidden")):
        st["base_hidden"] = float(rh["baseline_hidden"])  # fallback: the first ledger entry
    if st["base_hidden"] is not None:
        hid["init"] = st["base_hidden"]
    st["bases"] = [bases[c] for c in bases]
    rebuild(a, st, lins, pop, rs, hid, bases)
    st["issued"] = int(rs.get("issued") or 0)
    st["synth_used"] = int(rs.get("synth_used") or 0)
    st["dec_n"] = int(rs.get("last_decision") or 0)
    if len(open_normal(lins)) > a["max_lineages"]:
        st["warnings"].append("resume: " + str(len(open_normal(lins))) + " open lineages exceed max_lineages")
    slots = [lin["slot"] for lin in lins]
    if "" in slots or len(unique(slots)) != len(slots):
        return "resume failed: lineage slots missing or not unique: " + ", ".join(slots)
    if not [x for x in lins if x["kind"] == "normal"]:
        return await plan_lineages(ctx, a, st, lins)
    ctx.log("resumed after claim " + str(st["issued"]) + "/" + str(a["M"]) + " with lineages " +
            ", ".join([x["name"] + "=" + x["champ"] + "(" + x["status"] + ", " + str(x["done"]) + " done)" for x in lins]))
    return ""


def global_best(lins, kinds):
    best = None  # on equal scores the earlier lineage wins, so S never replaces a normal champion it only ties
    for lin in lins:
        if lin["kind"] not in kinds or lin["champ_hidden"] is None:
            continue
        if best is None or lin["champ_hidden"] > best["champ_hidden"]:
            best = lin
    return best


def gain(base, top):
    if base is None or top is None or base >= 1:
        return None
    return (top - base) / (1 - base)


async def evolve_summary(ctx, a, st, lins):
    # CONTRACT (v7.8): one closing summary of what the regular stage did, written before synthesis starts.
    # Skipped after a stop, and on a resume that already opened S (the regular stage was summarised then).
    if st["stopped"] or find_lineage(lins, "S") is not None or not [x for x in lins if x["kind"] == "normal"]:
        return
    ranking = hidden_ranking(lins, ["normal", "synthesis"])  # every regular lineage, closed ones included
    sm = await agent_call(ctx, "EVOLVE SUMMARY call. " + brief(a, "manager", st["dec_n"], " --mode evolve-summary") +
                          "Hidden ranking of all lineage champions (best first, '=' equal; order only, never write "
                          "it as a score): " + ranking + "\n", SUMMARY_SCHEMA, P(a, "manager"), "evolve summary",
                          "kevo-manager", "evolve", sess="manager")
    st["evolve_summary"] = "records/reports/evolve-summary.md" if (sm or {}).get("registered") else None


async def synthesis(ctx, a, st, lins, pop):
    ctx.phase("synthesis")
    s = find_lineage(lins, "S")
    if s is None:
        b = global_best(lins, ["normal"])
        frm = b["champ"] if b is not None else "init"
        s = new_lineage([], "synthesis: read every lineage, combine what held up", frm,
                        b["champ_hidden"] if b is not None else st["base_hidden"], st["dec_n"])
        s.update({"name": "S", "slot": "s", "kind": "synthesis"})
        cmd = ("lineage open --name S --slot s --from " + frm + " --round " + str(st["dec_n"]) + " --direction '" +
               s["direction"] + "' --kind synthesis")
        err = await record_step(ctx, a, 0, [], [], [cmd], [["S", frm]], "open synthesis", "synthesis", st)
        if err:
            st["stopped"] = err
            return
        lins.append(s)
    while st["synth_used"] < a["synthesis_max"] and not st["stopped"]:
        st["dec_n"] = st["dec_n"] + 1
        d = st["dec_n"]
        left = a["synthesis_max"] - st["synth_used"]
        m = await agent_call(ctx, synth_prompt(a, st, d, hidden_ranking(lins, ["normal", "synthesis"])), SYNTH_SCHEMA,
                             P(a, "manager"), "synthesis d" + str(d), "kevo-manager", "synthesis",
                             sess="manager")
        cnt = int((m or {}).get("count") or 0) if (m or {}).get("inputs_ok") else 0
        cnt = max(0, min(left, cnt))
        if (m or {}).get("note_written"):
            err = await record_step(ctx, a, 0, [], [], [note_cmd(a, d)], [], "record d" + str(d), "synthesis", st)
            if err:
                st["stopped"] = err
                break
        st["synth_batches"].append(cnt)
        st["decisions"].append({"decision": d, "action": "synthesis", "count": cnt,
                                "reason": clean((m or {}).get("reason"), 300)})
        if cnt == 0:
            break
        jobs = []
        for i in range(cnt):
            j = st["synth_used"] + i + 1
            jobs.append({"id": "s" + str(j), "n": a["M"] + j, "lin": s, "mode": "synthesis", "insp": "",
                         "focus": SYNTH_FOCUS[(j - 1) % len(SYNTH_FOCUS)] if SYNTH_FOCUS else "",
                         "skey": "S" + str(i + 1)})  # batch slot i keeps its session across batches
        res = await ctx.parallel([make_thunk(run_candidate, [ctx, a, st, g, "synthesis"]) for g in jobs])
        snap = [s, s["champ"], s["champ_hidden"], s["last_improve"]]
        entries = []
        for i in range(len(jobs)):  # judged in id order against S's champion
            e = res[i] if res is not None and i < len(res) and res[i] is not None else {
                "id": jobs[i]["id"], "n": jobs[i]["n"], "lineage": "S", "mode": "synthesis", "parent": s["champ"],
                "insp": "", "eval": None, "version": None, "hidden": None, "base": None, "status": "no proposal",
                "why": "the candidate's task failed", "change": "", "insp_uses": 0, "read": []}
            judge(a, st, lins, e)
            entries.append(e)
        await record_entries(ctx, a, st, lins, entries, snap, "synthesis")
        pop.extend(entries)
        st["synth_used"] = st["synth_used"] + cnt
        ctx.log("synthesis batch " + str(len(st["synth_batches"])) + ": " +
                ", ".join([e["id"] + " " + e["status"] for e in entries]) + "; S=" + s["champ"])
    if st["synth_used"] > 0:  # CONTRACT (v7.5): one closing summary of what the synthesis stage did
        sm = await agent_call(ctx, "SYNTHESIS SUMMARY call. " + brief(a, "manager", st["dec_n"], " --mode summary"),
                              SUMMARY_SCHEMA, P(a, "manager"), "synthesis summary", "kevo-manager",
                              "synthesis", sess="manager")
        st["synth_summary"] = "records/reports/synthesis-summary.md" if (sm or {}).get("registered") else None


async def workflow(ctx):
    a = dict(ctx.args or {})
    a["M"] = max(1, int(a.get("candidates") or 12))
    a["synthesis"] = a.get("synthesis") is not False
    a["synthesis_max"] = max(0, min(12, int(a.get("synthesis_max") if a.get("synthesis_max") is not None else 6)))
    a["eval_evidence"] = max(0, int(a.get("eval_evidence") if a.get("eval_evidence") is not None else 4))
    a["lineages"] = min(8, max(1, int(a.get("lineages") or 2)))
    a["max_lineages"] = min(8, max(a["lineages"], int(a.get("max_lineages") or (a["lineages"] + 1))))
    a["rise_margin"] = num(a.get("rise_margin"))
    lins = []
    pop = []
    st = {"base_hidden": None, "base_id": None, "base_recorded": False, "pairs": [], "versions": ["e0"], "decisions": [], "bases": [],
          "hidden_cost": 0.0, "warnings": [], "store_ver": {}, "issued": 0, "synth_used": 0, "verdicts": 0,
          "since_dec": 0, "since_opt": 0, "since_list": [], "mgr_busy": False, "opt_busy": False, "dec_n": 0,
          "opt_n": 0, "optimizations": [], "timeline": [], "synth_batches": [], "stopped": "", "prop_sessions": []}
    err = await setup_or_resume(ctx, a, st, lins, pop)
    if err:
        return {"error": err}
    ctx.phase("evolve")
    if find_lineage(lins, "S") is None and st["issued"] < a["M"]:
        await ctx.parallel([make_thunk(worker, [ctx, a, st, lins, pop, x]) for x in open_normal(lins)])
    await evolve_summary(ctx, a, st, lins)
    if a["synthesis"] and a["synthesis_max"] > 0 and not st["stopped"]:
        await synthesis(ctx, a, st, lins, pop)
    return await finish(ctx, a, st, lins, pop)


async def finish(ctx, a, st, lins, pop):
    ctx.phase("final")
    best = global_best(lins, ["normal", "synthesis"])
    fcheck = None
    if a.get("final_cmd") and best is not None and best["champ"] != "init" and not st["stopped"]:
        fc = await agent_call(ctx, final_prompt(a, best["champ"]), VERIFY_SCHEMA, P(a, "verifier"), "final check",
                              "kevo-verifier", "final")
        if fc is not None and is_num(fc.get("cost_usd")):
            st["hidden_cost"] = st["hidden_cost"] + float(fc["cost_usd"])
        if fc is not None:
            fcheck = {"id": best["champ"], "baseline": fc.get("baseline_hidden"), "candidate": fc.get("cand_hidden"),
                      "ok": fc.get("cand_ok"), "note": clean(fc.get("note"), 400)}
    gr = await agent_call(ctx, graph_prompt(a), GRAPH_SCHEMA, P(a, "verifier"), "draw evolution map", "kevo-verifier",
                          "final")  # also after a stop: the map shows where the run ended
    gmap = (a["reports_root"] + "/evolution.html") if (gr or {}).get("ok") else None
    rep = None
    if a.get("report") is not False:  # CONTRACT (v7.14): also after a stop, like the map
        rp = await agent_call(ctx, report_prompt(a), REPORT_SCHEMA, P(a, "reporter"), "write report",
                              "kevo-reporter", "final")
        rep = (a["reports_root"] + "/report.html") if (rp or {}).get("ok") else None
    base = st["base_hidden"]
    top = best["champ_hidden"] if best is not None else None
    own = None  # baseline of the champion's own hidden check (model-based checks vary between readings)
    for e in pop:
        if best is not None and e["id"] == best["champ"]:
            own = e.get("base")
    pre = global_best(lins, ["normal"])
    s = find_lineage(lins, "S")
    syn = None
    if s is not None:
        tried = [e for e in pop if e.get("lineage") == "S"]
        ph = pre["champ_hidden"] if pre is not None else base
        syn = {"batches": st["synth_batches"], "started_from": pre["champ"] if pre is not None else "init",
               "candidates": [[e["id"], e["status"], e["eval"], e.get("hidden")] for e in tried],
               "accepted": [e["id"] for e in tried if e["status"] == "accepted"], "champion": s["champ"],
               "champion_hidden": s["champ_hidden"],
               "hidden_delta": None if s["champ_hidden"] is None or ph is None else s["champ_hidden"] - ph,
               "summary": st.get("synth_summary")}
    per = []
    for x in lins:  # first come, first served: how many candidates each lineage got, and how they ended
        own_c = [e for e in pop if e.get("lineage") == x["name"]]
        per.append([x["name"], len(own_c), len([e for e in own_c if e["status"] == "accepted"]),
                    len([e for e in own_c if e.get("tie")]), len([e for e in own_c if e["status"] == "rejected"])])
    cands = []
    for e in pop:
        if e.get("parent") is None:
            continue  # rebuilt on resume: only the store's fields are known
        cands.append({"id": e["id"], "claim": e["n"], "lineage": e["lineage"], "mode": e["mode"], "parent": e["parent"],
                      "inspiration": e["insp"], "read": e["read"], "eval_score": e["eval"], "version": e["version"],
                      "cand_hidden": e["hidden"], "status": e["status"], "tie": bool(e.get("tie")), "why": e["why"],
                      "change": clean(e["change"], 200)})
    bases = st["bases"]
    return {"run_root": a["run_root"], "stopped": st["stopped"], "candidates_budget": a["M"], "claimed": st["issued"],
            "synthesis_used": st["synth_used"], "candidates": cands, "timeline": st["timeline"],
            "per_lineage": [["lineage", "candidates", "accepted", "ties", "rejected"]] + per,
            "lineages": [{"lineage": x["name"], "kind": x["kind"], "status": x["status"], "id": x["champ"],
                          "hidden": x["champ_hidden"], "opened": x["opened"], "done": x["done"],
                          "direction": x["direction"]} for x in lins],
            "lineage_decisions": st["decisions"], "evaluator_optimizations": st["optimizations"],
            "pre_synthesis": None if pre is None or s is None else
            {"id": pre["champ"], "hidden": pre["champ_hidden"], "normalised_gain": gain(base, pre["champ_hidden"])},
            "synthesis": syn, "final_champion": best["champ"] if best is not None else None,
            "baseline_hidden": base, "baseline_from": st["base_id"], "final_champion_hidden": top,
            "normalised_gain": gain(base, top), "champion_paired_baseline": own, "normalised_gain_paired": gain(own, top),
            "baseline_readings": [len(bases), (sum(bases) / len(bases)) if bases else None,
                                  min(bases) if bases else None, max(bases) if bases else None],
            "hidden_cost_usd_reported": st["hidden_cost"], "warnings": st["warnings"], "resumed": bool(a.get("resume")),
            "final_check": fcheck, "evolution_map": gmap, "report": rep, "evolve_summary": st.get("evolve_summary"),
            "role_agents": "role files (--role-files)" if a.get("role_dir") else
            {"manifest": a.get("agents_manifest"), "unchanged": (gr or {}).get("agents_ok")}, "eval_vs_hidden_correlation": latest_corr(st),
            "correlation_by_version": [[v, len([p for p in st["pairs"] if p[0] == v]),
                                        pearson([p[1] for p in st["pairs"] if p[0] == v],
                                                [p[2] for p in st["pairs"] if p[0] == v])] for v in st["versions"]],
            "template_version": TEMPLATE_VERSION, "evaluator_versions": st["versions"]}
