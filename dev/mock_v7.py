"""Integration mock for the V7 template: a fake ctx whose 'agents' really run the kevo_db.py commands the
script hands them, on a throwaway RUN tree. Calls run concurrently (asyncio.gather) with random delays, so
lineages interleave as in a real run. Hidden scores are random and coarse (ties happen).
Scenario main: phase 1 stops on a forced record failure; phase 2 resumes the same tree to the end.
Scenario single: one planned lineage, replaced by the first decision (open before close).
Checks: no claim beyond M and no claim number twice; at most one candidate in flight per lineage; manager
and optimizer each single; scorers keep the version their brief named; store == script champions; no hidden
score under RUN; every added candidate has a brief (claim) event.
Usage: python mock_v7.py <template.py> [seed] [main|single]"""
import asyncio
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys

TPL = sys.argv[1]
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
SCEN = sys.argv[3] if len(sys.argv) > 3 else "main"
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = os.path.join(os.environ.get("KIROCREW_SCRATCH", "/tmp"), "kevo7-mock")
RUN, HID, REP = T + "/RUN", T + "/HIDDEN", T + "/REPORTS"
DBT = RUN + "/setup/tools/kevo_db.py"
PY = sys.executable
ns = {}
exec(open(TPL).read(), ns)
random.seed(SEED)
HIDDEN_SCORES, BASES, LEDGER = {}, {}, []
M = 6 if SCEN == "single" else 14
if SCEN == "single":
    PLAN = ["only one mechanism"]
    FAIL_RECORD = []
    MANAGER = {1: {"action": "replace", "target": "L1", "from": "init", "direction": "-dash start, fresh"}}
    LIAR, NO_NOTE = "", -1
    SYNTH = [1]
else:
    PLAN = ["retrieval", "drift"]
    FAIL_RECORD = [9]             # the 9th candidate record fails once: phase 1 stops, phase 2 resumes
    MANAGER = {1: {"action": "open", "from": "init", "direction": "cost of shown examples"},
               2: {"action": "open", "from": "c1a-not-a-champion", "direction": "x"},   # refused: bad start
               3: {"action": "replace", "target": "L2", "from": "init", "direction": "drift handling, fresh"},
               5: {"action": "close", "target": "L1"}}
    LIAR, NO_NOTE = "c2b", 2      # L2's second candidate says it registered but never did; d2 writes no note
    SYNTH = [2, 3, 0]            # batch sizes asked for; the second is cut to the 2 left of synthesis_max 4
INFLIGHT, BUSY = {}, {"manage": 0, "optimize": 0}
PROP_SESS = set()  # v7.12: proposer sessions seen in this invocation
SCORED_WITH, PROP_LIN, RECS = {}, {}, [0]
ACTIVE, SESS = set(), {}
EFFORT = {}  # label -> effort the call asked for (v7.9)
MAXPAR = [0, 0]


def sh(cmd, cwd):
    r = subprocess.run(cmd.replace("PYTHON", PY).replace("DBT", DBT), shell=True, cwd=cwd, capture_output=True, text=True)
    return r.stdout.strip() + r.stderr.strip()


def okj(out):
    return '"ok": true' in out


def run_brief(prompt, cwd):
    m = re.search(r"Run \S+ \S+/kevo_db\.py brief ([^\n]+)\n", prompt)
    assert m, prompt[:300]
    out = sh("PYTHON DBT brief " + m.group(1), cwd)
    assert out.rstrip().endswith('{"ok": true}'), out[-300:]
    return out


def steps_of(prompt):
    return [re.sub(r"\s{3}\(.*$", "", m) for m in re.findall(r"^\s+\d+\. (.*)$", prompt, re.M)]


def record(prompt):
    out = ""
    for i, s in enumerate(steps_of(prompt)):
        out = sh(s.replace(ARGS["python"], "PYTHON"), RUN)
        if not okj(out):
            print("RECORD STEP FAILED", s, out)
            return {"inputs_ok": True, "ok": False, "failed_step": str(i + 1)}
    lo = json.loads(out)  # the last step is `list`
    return {"inputs_ok": True, "ok": True, "failed_step": "",
            "champions": [{"lineage": n, "id": c} for n, c in lo["champions"].items()],
            "scores": [{"id": c["id"], "version": c["version"]} for c in lo["candidates"] if c.get("version")]}


class Ctx:
    def __init__(self, args):
        self.args, self.calls = args, []

    def phase(self, t):
        pass

    def log(self, m):
        print("LOG", m)

    async def parallel(self, thunks):
        MAXPAR[0] += 1
        res = await asyncio.gather(*[t() for t in thunks], return_exceptions=True)
        bad = [r for r in res if isinstance(r, BaseException)]
        if bad:
            raise bad[0]
        return res

    async def agent(self, prompt, schema=None, cwd=None, label="", agent=None, phase=None, **kw):
        if agent is None:  # role_dir mode: the role is named in the prompt prefix
            m = re.match(r"Your role definition is .*?/(kevo-[a-z]+)\.json", prompt)
            agent = m.group(1) if m else None
            assert os.path.isfile(self.args["role_dir"] + "/" + str(agent) + ".json"), agent
        self.calls.append((label, agent, cwd))
        EFFORT[label] = kw.get("effort")  # v7.9: per-call effort from the STRATEGY table
        s = kw.get("session")  # v7.6: a reused session never serves two calls at once and names its run
        if s:
            assert s.startswith("kevo:RUN:"), s
            assert s not in ACTIVE, ("session used by two calls at once", s, label)
            ACTIVE.add(s)
            SESS.setdefault(s, []).append(label)
        await asyncio.sleep(random.uniform(0, 0.03))
        r = await self.handle(prompt, label, cwd)
        self.journal(prompt, label, agent, cwd)
        if s:
            ACTIVE.discard(s)
        await asyncio.sleep(random.uniform(0, 0.03))
        return r

    def journal(self, prompt, label, agent, cwd):
        # v7.3: every call except the recorder's ends with the journal step the Workflow appended
        m = re.search(r"Last step, journal: (.*)", prompt)
        if agent == "kevo-recorder":
            assert not m, label
            return
        assert m, "no journal step for " + label
        j = {"summary": "mock " + label, "read": ["x"], "ran": [{"cmd": "c", "result": "ok"}],
             "evidence": [{"source": "s", "fact": "f", "used_for": "u"}], "decision": "d", "unverified": []}
        line = m.group(1).replace(self.args["python"], "PYTHON")
        if agent in ("kevo-verifier", "kevo-reporter"):
            cmd = line.replace("'<your call summary as one-line JSON>'", "'" + json.dumps(j) + "'")
        else:
            f = re.search(r"write your call summary JSON to (\S+)", line).group(1)
            os.makedirs(os.path.join(cwd, os.path.dirname(f)), exist_ok=True)
            json.dump(j, open(os.path.join(cwd, f), "w"))
            cmd = re.search(r"and run (.*?) \(it must print ok true\)", line).group(1)
        out = sh(cmd, cwd)
        assert okj(out), (label, cmd, out)

    async def handle(self, prompt, label, cwd):
        if label == "setup RUN":
            assert self.args["scenario_dir"] not in prompt
            assert ("/init/program   (read %s;" % FMT["score_key"]) in prompt, prompt  # v7.18/v7.19
            assert okj(sh("PYTHON DBT score --id init --score 0.3 --evaluator-version e0", RUN))
            return {"ok": True, "score": 0.3}
        if label == "setup HIDDEN":  # as the real step: the ledger and graph tools land in HIDDEN/tools
            assert "kevo_graph.py" in prompt and "kevo_ledger.py" in prompt
            os.makedirs(HID + "/tools", exist_ok=True)
            for t in ("kevo_ledger.py", "kevo_graph.py"):
                shutil.copy(KIT + "/tools/" + t, HID + "/tools/")
            return {"ok": True}
        if label == "plan lineages":
            b = run_brief(prompt, cwd)
            assert "PLAN call" in b and "islands" in b and "first come" in b
            assert "Scenario hint: MH-TEST" in prompt  # v7.17: manager_hint from the args
            open(cwd + "/d0.md", "w").write("plan\n")
            return {"inputs_ok": True, "note_written": True, "reason": "plan", "lineages": [{"direction": d} for d in PLAN]}
        if re.match(r"record c\d+[a-z]$", label):
            RECS[0] += 1
            if RECS[0] in FAIL_RECORD:
                FAIL_RECORD.remove(RECS[0])
                return {"inputs_ok": True, "ok": False, "failed_step": "2"}
        if re.match(r"(record|open synthesis|close |reread store)", label):
            r = record(prompt)
            m = re.match(r"record ([cs]\d+[a-z]?)$", label)
            if m and r["ok"] and PROP_LIN.get(m.group(1), "S") != "S":
                INFLIGHT[PROP_LIN[m.group(1)]] -= 1
            return r
        if label.startswith("propose"):
            return await self.propose(prompt, label.split()[1])
        if label.startswith("score"):
            cid = label.split()[1]
            b = run_brief(prompt, cwd)
            ver = re.search(r"frozen published version (e\d+)", b).group(1)
            assert "Do not edit any evaluator file" in b
            assert ("/%s/program   (read %s)" % (cid, FMT["score_key"])) in b, b  # v7.19: directory and score field
            await asyncio.sleep(random.uniform(0, 0.05))  # an optimizer may publish meanwhile
            out = sh("PYTHON DBT score --id %s --score %.3f --evaluator-version %s" %
                     (cid, random.random(), ver), cwd)
            SCORED_WITH[cid] = ver
            return {"inputs_ok": okj(out), "score": 0.5, "version": ver}
        if label.startswith("optimize"):
            BUSY["optimize"] += 1
            assert BUSY["optimize"] == 1, "two optimizer calls at once"
            o = int(label[len("optimize o"):])
            b = run_brief(prompt, cwd)
            assert "OPTIMIZE call" in b and "Published version now" in b
            await asyncio.sleep(0.05)
            res = {"published": False, "version": "", "note": "kept"}
            if o % 2 == 1:
                v = json.loads(sh("PYTHON DBT snapshot --note 'more streams'", cwd))["version"]
                ch = re.search(r"/<new>/run_eval\.sh\): (.*?)\. If you", b).group(1).split(",")
                for c in [x.strip() for x in ch if x.strip() and x.strip() != "none"]:
                    assert okj(sh("PYTHON DBT score --id %s --score 0.4 --evaluator-version %s" %
                                  (c, v), cwd)), c
                res = {"published": True, "version": v, "note": "published"}
            else:
                assert okj(sh("PYTHON DBT draft-reset", cwd))
            BUSY["optimize"] -= 1
            return res
        if label.startswith("manage"):
            BUSY["manage"] += 1
            assert BUSY["manage"] == 1, "two manager calls at once"
            d = int(label[len("manage d"):])
            b = run_brief(prompt, cwd)
            assert "DECISION call" in b and "Bounds" in b and "first come" in b
            assert "Scenario hint: MH-TEST" in prompt
            assert "0." not in prompt.split("Hidden ranking")[1].split("\n")[0]
            ids = [x.split(" | ")[0].strip() for x in prompt.split("Verdicts since")[1].split("Open lineages")[0]
                   .split("\n")[1:] if " | " in x]
            stv = {c["id"]: c["status"] for c in json.loads(sh("PYTHON DBT list", cwd))["candidates"]}
            assert all(stv.get(i) not in (None, "proposed") or not os.path.isdir(RUN + "/records/candidates/" + i) for i in ids), \
                "manager saw a verdict the store does not have"
            if d != NO_NOTE:
                open(cwd + "/d%d.md" % d, "w").write("decision %d\n" % d)
            await asyncio.sleep(0.04)
            r = dict(MANAGER.get(d, {"action": "keep"}))
            r.update({"inputs_ok": True, "note_written": True, "reason": "scripted"})  # d == NO_NOTE: claims a note
            if d == 2:
                r["directions"] = [{"lineage": "L1", "text": "retrieval with cost cap"}]
            BUSY["manage"] -= 1
            return r
        if label.startswith("synthesis d"):
            d = int(label[len("synthesis d"):])
            b = run_brief(prompt, cwd)
            assert "SYNTHESIS call" in b
            assert "Scenario hint: MH-TEST" in prompt
            open(cwd + "/d%d.md" % d, "w").write("synthesis brief %d\n" % d)
            return {"inputs_ok": True, "note_written": True, "count": SYNTH.pop(0) if SYNTH else 0, "reason": "s"}
        if label == "evolve summary":  # v7.8: before synthesis, every regular lineage named, no score in it
            b = run_brief(prompt, cwd)
            assert "EVOLVE SUMMARY call" in b and "summary --stage evolve" in b, b[:300]
            # v7.13: the summary covers the lineage decisions (M) and the evaluator optimizations (O)
            assert "'Lineage management'" in b and "'Evaluator optimization'" in b, b[:300]
            assert "For the lineage decisions (d1.md" in b or "For the lineage decisions (none)" in b, b[:600]
            assert "Hidden ranking of all lineage champions" in prompt, prompt[-300:]
            evs = [json.loads(x) for x in open(RUN + "/records/events.jsonl")]
            assert not [e for e in evs if e.get("event") == "lineage_open" and e.get("lineage") == "S"]
            open(cwd + "/evolve-summary.md", "w").write("# Regular stage\nL1 held up (mock)\n")
            out = sh("PYTHON DBT summary --stage evolve --file evolve-summary.md", cwd)
            return {"inputs_ok": True, "registered": okj(out), "note": "mock"}
        if label == "synthesis summary":  # v7.5
            b = run_brief(prompt, cwd)
            assert "SYNTHESIS SUMMARY call" in b and "summary --stage synthesis" in b
            open(cwd + "/synthesis-summary.md", "w").write("# Synthesis\ns1 combined L1 and L2 (mock)\n")
            out = sh("PYTHON DBT summary --stage synthesis --file synthesis-summary.md", cwd)
            return {"inputs_ok": True, "registered": okj(out), "note": "mock"}
        if label.startswith("verify"):
            cid = label.split()[1]
            assert ("/%s/program" % cid) in prompt, prompt  # v7.19: CAND = the candidate's program directory
            HIDDEN_SCORES[cid] = round(random.uniform(0.35, 0.8), 1) + 0.0123
            BASES[cid] = round(random.uniform(0.28, 0.32), 4)
            LEDGER.append(cid)  # completion order, as kevo_ledger.py appends
            return {"inputs_ok": True, "baseline_hidden": BASES[cid], "cand_hidden": HIDDEN_SCORES[cid],
                    "cand_ok": True, "ledger_ok": True, "cost_usd": 0.5}
        if label == "resume RUN":
            r = json.loads(sh("PYTHON DBT resume --finalize", RUN))
            assert not [c for c in r["candidates"] if c["status"] == "proposed"]
            return {"ok": True, "issued": r["issued"], "synth_used": r["synth_used"],
                    "last_decision": r["last_decision"], "baseline_ref": r["baseline_ref"],
                    "lineage_seq": r["lineage_seq"], "lineages": r["lineages"], "attempts": r["candidates"]}
        if label == "resume HIDDEN":
            return {"ok": True, "baseline_hidden": BASES[LEDGER[0]],
                    "entries": [{"id": i, "hidden": HIDDEN_SCORES[i], "baseline": BASES[i], "ok": True} for i in LEDGER]}
        if label == "draw evolution map":
            assert cwd == HID + "/scenario" and "kevo_graph.py --run" in prompt and REP in prompt
            with open(HID + "/records/ledger.jsonl", "w") as f:  # what kevo_ledger.py would have appended
                for i in LEDGER:
                    f.write(json.dumps({"kind": "verify", "id": i, "hidden": HIDDEN_SCORES[i], "baseline": BASES[i],
                                        "ok": True}) + "\n")
            cmd = re.search(r"Run exactly:\n\s+(.*)\n", prompt).group(1).replace(self.args["python"], "PYTHON")
            out = sh(cmd, HID)
            j = json.loads(out.splitlines()[-1])
            chk = re.search(r"sha256sum -c (\S+)", prompt)
            ok = None
            if chk:
                c = subprocess.run(["sha256sum", "-c", chk.group(1)], capture_output=True, text=True)
                ok = c.returncode == 0
            return {"ok": j.get("ok", False), "path": j.get("path", ""), "note": j.get("summary", ""), "agents_ok": ok}
        if label == "write report":  # v7.14: outline, both files with every section and its three parts, render
            assert cwd == HID + "/work/reporter" and REP in prompt, (cwd, prompt)
            oc = re.search(r"Outline: (.*)\n", prompt).group(1).replace(self.args["python"], "PYTHON")
            rc = re.search(r"Render:  (.*)\n", prompt).group(1).replace(self.args["python"], "PYTHON")
            assert okj(sh(oc, cwd))
            secs = json.load(open(REP + "/report-outline.json"))
            labels = {"zh": ("**为什么**", "**做了什么**", "**怎么做**", "**结果**"),
                      "en": ("**Why**", "**What**", "**How**", "**Result**")}  # v7.15
            for lang in ("zh", "en"):
                body = ["# mock report"]
                for s in secs:
                    body.append(f"## [{s['id']}] {s[lang]}")
                    if s.get("cands"):  # v7.15: one subsection per candidate
                        body += ["| id | v |", "|---|---|", "| a | 1 |"]
                        for cid in s["cands"]:
                            body += [f"### {cid}"] + [f"{x} mock" for x in labels[lang]]
                    elif s["id"] != "overview":
                        body += [f"{x} mock" for x in labels[lang]]
                open(f"{REP}/report.{lang}.md", "w").write("\n\n".join(body) + "\n")
            assert all("assignment: lineage direction" in f for s in secs if s.get("cands") for f in s["facts"][1:]), secs
            assert all(s["facts"][0].startswith("candidates whose brief") for s in secs if s.get("cands")), secs  # v7.16
            out = sh(rc, cwd)
            j = json.loads(out.splitlines()[-1])
            return {"ok": j.get("ok", False), "path": j.get("path", ""), "sections": j.get("sections", 0), "note": "mock"}
        if label == "final check":
            return {"inputs_ok": True, "baseline_hidden": 0.3, "cand_hidden": 0.7, "cand_ok": True, "ledger_ok": True,
                    "cost_usd": 1.0}
        raise AssertionError("unexpected label " + label)


async def propose(self, prompt, cid):
    assert "Mode: " in prompt
    lin = re.search(r"--lineage (\S+)", prompt).group(1)
    PROP_LIN[cid] = lin
    if lin != "S":
        INFLIGHT[lin] = INFLIGHT.get(lin, 0) + 1
        assert INFLIGHT[lin] == 1, "two candidates in flight in " + lin
    assert "MH-TEST" not in prompt, "manager_hint reached a proposer"  # v7.17: manager calls only
    if LIAR and cid == LIAR:  # claims registration without adding (review H2)
        return {"inputs_ok": True, "registered": True, "read": [], "change_summary": "never added"}
    b = run_brief(prompt, RUN + "/work/proposer")
    # v7.12: the first call of a session (in this invocation) is fresh with the full list; later calls are incremental
    sess = re.search(r"--session (\S+)", prompt).group(1)
    fresh = " --fresh" in prompt
    assert fresh == (sess not in PROP_SESS), (sess, fresh)
    PROP_SESS.add(sess)
    assert ("Required reading:\n" in b) == fresh and ("New or changed since" in b) == (not fresh), (cid, sess)
    reg = b.split("Register with:\n    ")[1].split("\n")[0]
    read = [re.search(r"--parent (\S+)", reg).group(1)]
    for pat in (r"every lineage champion: ([^(\n]+)", r"rejected attempts of your lineage: ([^(\n]+)"):
        m = re.search(pat, b)
        if m:
            read += [x.strip() for x in m.group(1).split(",")]
    m = re.search(r"--inspiration (\S+)", reg)
    if m:
        read.append(m.group(1))
    assert "Required reading" in b and "Task:\nt" in b
    if "mode synthesis" in b:
        assert "synthesis candidate" in b and "/records/decisions/d" in b
    else:
        assert "regular claim" in b
    read = list(dict.fromkeys(read))
    await asyncio.sleep(random.uniform(0, 0.12))  # proposers take different times: lineages interleave
    w = re.search(r"Write your files in (\S+)/\. Start the program directory", b).group(1)
    os.makedirs(w, exist_ok=True)
    assert "--program " + w + "/program " in reg, reg  # v7.19: the add command names the program directory
    cp = re.search(r"\n    (\S+ \S+ checkout --id \S+ --to \S+)\n", b).group(1)  # v7.20: store checkout
    assert okj(sh(cp.replace(ARGS["python"], "PYTHON"), RUN + "/work/proposer")), cp
    assert os.path.isfile(w + "/program/" + MAIN), cp
    body = "x=0\n# EVOLVE-BLOCK-START\na=%s\n# EVOLVE-BLOCK-END\n"
    if int(re.sub(r"\D", "", cid) or 0) % 5 == 0:  # a forbidden change first: outside the block, then a frozen file
        open(w + "/program/" + MAIN, "w").write("x=9\n# EVOLVE-BLOCK-START\na=1\n# EVOLVE-BLOCK-END\n")
        bad = sh(reg.replace("<ids you read, parent included>", ",".join(read)).replace(ARGS["python"], "PYTHON"),
                 RUN + "/work/proposer")
        assert '"ok": false' in bad and "EVOLVE-BLOCK" in bad, bad
        REFUSED.append(cid)
    open(w + "/program/" + MAIN, "w").write(body % cid)
    open(w + "/CHANGE.md", "w").write("Read: %s\n## Why\nmock\n## What\nmock\n## How\nmock\n" % ",".join(read))
    out = sh(reg.replace("<ids you read, parent included>", ",".join(read)).replace(ARGS["python"], "PYTHON"),
             RUN + "/work/proposer")
    if not okj(out):
        print("ADD FAILED", cid, out)
    elif int(re.sub(r"\D", "", cid) or 0) % 3 == 0:  # v7.20: a run writes bytecode into the stored program
        pc = RUN + "/records/candidates/" + cid + "/program/__pycache__"
        os.makedirs(pc, exist_ok=True)
        open(pc + "/x.cpython-312.pyc", "wb").write(b"\0")
        PLANTED.append(cid)
    return {"inputs_ok": True, "registered": okj(out), "read": read, "change_summary": "mock " + cid}


Ctx.propose = propose
ARGS = {"run_root": RUN, "hidden_root": HID, "scenario_dir": T + "/SRC", "python": "/py", "candidates": M,
        "lineages": 2, "max_lineages": 3, "synthesis": True, "synthesis_max": 4, "eval_evidence": 3,
        "task": "t", "public_files": "evaluator.py", "forbidden": "secret.py",
        "env_exports": "export A=1 && export B=2", "eval_desc": "e", "verify_cmd": "py check.py CAND",
        "verify_desc": "d", "verify_env": "", "evaluator_hint": "h", "free_check": "py -c 1 CAND",
        "proposer_guidance": "", "final_cmd": "py fresh.py CAND", "final_desc": "", "kit_tools": KIT + "/tools",
        "eval_budget": "", "rise_margin": 0.0, "reports_root": REP, "manager_hint": "MH-TEST"}
# v7.18: odd seeds use a non-default scenario format (file names, evaluator command, score key), even seeds
# the defaults, as the launcher writes them
ALT = SEED % 2 == 1
FMT = ({"program_dir": "src", "editable": ["*.py"], "eval_cmd": "/node EVALDIR/eval.js PROGRAM",
        "score_key": "score"} if ALT else
       {"program_dir": "program", "editable": ["*.py"], "eval_cmd": "/py EVALDIR/evaluator.py PROGRAM",
        "score_key": "combined_score"})
MAIN = "a.py" if ALT else "initial_program.py"  # the editable file with the EVOLVE-BLOCK
REFUSED = []
PLANTED = []  # v7.20: candidates whose stored program got a planted __pycache__
ARGS.update({"editable": FMT["editable"], "score_key": FMT["score_key"]})
if ALT:
    ARGS["public_files"] = "eval.js"
PUBLIC = ("task", "eval_desc", "evaluator_hint", "free_check", "proposer_guidance", "eval_budget")
shutil.rmtree(T, ignore_errors=True)
for d in (RUN + "/setup", HID, T + "/SRC"):
    os.makedirs(d)
open(T + "/SRC/evaluator.py", "w").write("print(1)\n")
open(T + "/SRC/eval.js", "w").write("console.log(1)\n")
open(T + "/SRC/secret.py", "w").write("hidden\n")
os.makedirs(T + "/SRC/" + FMT["program_dir"])
open(T + "/SRC/%s/%s" % (FMT["program_dir"], MAIN), "w").write("x=0\n# EVOLVE-BLOCK-START\na=0\n# EVOLVE-BLOCK-END\n")
if ALT:  # a second, non-editable file of the program directory
    open(T + "/SRC/src/helper.txt", "w").write("frozen\n")
PUB = {k: ARGS[k] for k in PUBLIC + ("candidates", "lineages", "max_lineages", "synthesis", "synthesis_max",
                                     "eval_evidence")}
PUB["python"] = ARGS["python"]
PUB.update(FMT)
json.dump(PUB, open(RUN + "/setup/scenario.json", "w"))  # what kevo_launch.py writes, then it runs setup:
out = sh("PYTHON %s/tools/kevo_db.py setup --run %s --src %s --python /py --public '%s' --forbidden '%s' --env '%s'"
         % (KIT, RUN, T + "/SRC", ARGS["public_files"], ARGS["forbidden"], ARGS["env_exports"]), T)
assert okj(out), out
RE_SH = open(RUN + "/work/evaluator/run_eval.sh").read()
assert "SPEND_FILE" in RE_SH
assert FMT["eval_cmd"].split(" ")[0] in RE_SH and '"$D"/' in RE_SH and '"$1"' in RE_SH, RE_SH  # v7.18
assert os.path.isfile(RUN + "/records/candidates/init/program/" + MAIN)
assert not ALT or open(RUN + "/records/candidates/init/program/helper.txt").read() == "frozen\n"
for k in PUBLIC:
    ARGS.pop(k)
sys.path.insert(0, KIT + "/tools")
import kevo_launch  # noqa: E402  v7.4: build the role agents exactly as the launcher does
from pathlib import Path  # noqa: E402
for d in ("setup/tools", "scenario", "records"):
    os.makedirs(HID + "/" + d, exist_ok=True)
kevo_launch.build_hidden(T + "/SRC", KIT + "/tools", Path(HID))
SPECS = kevo_launch.install_agents(Path(RUN), Path(HID), Path(HID + "/setup/agents.sha256"))
ARGS["agents_manifest"] = HID + "/setup/agents.sha256"

calls = []
if SCEN == "single":
    c1 = Ctx(dict(ARGS))
    r = asyncio.run(ns["workflow"](c1))
    calls = [c1]
    print("stopped:", repr(r.get("stopped")), "| lineages", [(x["lineage"], x["status"]) for x in r["lineages"]])
    assert not r["stopped"], r["stopped"]
    st = {x["lineage"]: x["status"] for x in r["lineages"]}
    assert st.get("L1") == "closed" and st.get("L2") == "open", st
    assert json.load(open(RUN + "/records/lineages/L2.json"))["direction"].startswith("-dash")
else:
    c1 = Ctx(dict(ARGS))
    r1 = asyncio.run(ns["workflow"](c1))
    print("PHASE 1 stopped:", r1.get("stopped"), "| claimed", r1.get("claimed"))
    assert re.search(r"record c\d+[a-z] failed", r1["stopped"]), r1
    INFLIGHT.clear()
    PROP_SESS.clear()  # a resume is a new invocation: each session's first call is fresh again
    c2 = Ctx(dict(ARGS, resume=True, role_dir=KIT + "/agents"))
    r = asyncio.run(ns["workflow"](c2))
    calls = [c1, c2]
    print("PHASE 2 stopped:", repr(r.get("stopped")), "| claimed", r["claimed"], "| synthesis", r["synthesis_used"])
    assert not r["stopped"], r["stopped"]
    for d in r1["lineage_decisions"] + r["lineage_decisions"]:
        print("DECISION", json.dumps(d)[:200])
        if d.get("action") not in ("plan", "synthesis"):  # trigger-time count (review D7-1)
            assert d["after_claims"] <= d["applied_at_claims"], d
    ev0 = [json.loads(x) for x in open(RUN + "/records/events.jsonl")]
    assert any(e["event"] == "decision_missing" and e["round"] == NO_NOTE for e in ev0)
    assert r["baseline_hidden"] == r1["baseline_hidden"], (r1["baseline_hidden"], r["baseline_hidden"])
    assert r["synthesis_used"] == 4 and r["synthesis"]["batches"] == [2, 2], r["synthesis"]
    liar = [c for c in r1["candidates"] if c["id"] == LIAR]
    assert liar and liar[0]["status"] == "invalid" and liar[0]["why"] == "no evaluator score", liar
    assert any(o["published"] for o in r1["evaluator_optimizations"] + r["evaluator_optimizations"])
    print("optimizations", r1["evaluator_optimizations"] + r["evaluator_optimizations"])
    print("per lineage", r["per_lineage"])
ev = [json.loads(x) for x in open(RUN + "/records/events.jsonl")]
claims = {}
for e in ev:
    if e["event"] == "brief" and e["role"] == "proposer" and e["mode"] != "synthesis":
        assert e["round"] not in claims or claims[e["round"]] == e["id"], ("claim issued twice", e)
        claims[e["round"]] = e["id"]
assert claims and max(claims) <= M and len(claims) <= M, sorted(claims)
print("regular claims:", len(claims), "of", M)
per = {}  # v7.2: ids count per lineage, 1, 2, 3, ... in claim order, never reused (also across the resume)
for n in sorted(claims):
    m = re.match(r"^c(\d+)([a-z])$", claims[n])
    assert m, claims[n]
    per.setdefault(m.group(2), []).append(int(m.group(1)))
gap_ok = {int(LIAR[1:-1])} if LIAR else set()  # the liar never runs its brief, so its number has no claim event
assert all(v == sorted(set(v)) and set(range(1, max(v) + 1)) - set(v) <= gap_ok for v in per.values()), per
print("per-lineage numbering:", per)
briefed = {e["id"] for e in ev if e["event"] == "brief" and e["role"] == "proposer"}
added = {e["id"] for e in ev if e["event"] == "add" and e["id"] != "init"}
assert added <= briefed, sorted(added - briefed)
for e in ev:
    if e["event"] == "score" and e["id"] in SCORED_WITH and e["id"] not in ("init",):
        pass
late = [c for c, v in SCORED_WITH.items() if v != "e0"]
print("scored under a later version:", late)
for c in calls:
    bad = [l for (l, ag, cwd) in c.calls if cwd == HID and ag != "kevo-verifier"]
    assert not bad, bad
    assert all(ag == "kevo-manager" for (l, ag, cwd) in c.calls if cwd == RUN + "/work/manager")
    assert all(ag == "kevo-evaluator" for (l, ag, cwd) in c.calls if cwd == RUN + "/work/evaluator")
leak = []
for root, _, files in os.walk(RUN):
    for f in files:
        txt = open(os.path.join(root, f), errors="replace").read()
        for cid, h in HIDDEN_SCORES.items():
            for s in ("%.4f" % h, repr(h)):
                if s in txt:
                    leak.append((f, cid, s))
print("hidden scores found under RUN:", leak)
assert not leak
champs = json.loads(sh("PYTHON DBT list", RUN))["champions"]
mem = {x["lineage"]: x["id"] for x in r["lineages"]}
assert champs == mem, (champs, mem)
stl = {x["lineage"]: x["status"] for x in json.loads(sh("PYTHON DBT list", RUN))["lineages"]}
assert stl == {x["lineage"]: x["status"] for x in r["lineages"]}, (stl, r["lineages"])
print("store champions == script champions:", champs)
fc = r["final_check"] or {}
assert not fc or fc.get("id") == r["final_champion"], (fc, r["final_champion"])
for c in calls:  # v7.4: a named-agent call runs in the directory that holds its workspace spec
    for (l, ag, cwd) in c.calls:
        if "role_dir" not in c.args:
            assert os.path.isfile(os.path.join(cwd, ".kiro", "agents", ag + ".json")), (l, ag, cwd)
ra = r.get("role_agents")
assert ra == "role files (--role-files)" or ra.get("unchanged") is True, ra
print("role agents:", ra)
jr = {json.loads(x)["call"] for f in glob.glob(RUN + "/records/**/journal.jsonl", recursive=True) for x in open(f)}
jh = {json.loads(x)["call"] for x in open(HID + "/records/journal.jsonl")}
for c in calls:  # v7.3: every non-recorder call left its summary (RUN agents in RUN, the verifier in HIDDEN)
    miss = [l for (l, ag, cwd) in c.calls if ag != "kevo-recorder" and l not in (jh if ag in ("kevo-verifier", "kevo-reporter") else jr)]
    assert not miss, miss
print("journal entries: RUN", len(jr), "HIDDEN", len(jh))
for s, ls in SESS.items():  # v7.6: each reused session serves one caller kind
    kinds = {l.split()[0] if not l.startswith(("plan", "manage", "synthesis", "evolve")) else "manager" for l in ls}
    assert len(kinds) == 1, (s, ls)
    if ":prop-L" in s:  # a lineage's proposer session only proposes that lineage's candidates
        assert len({PROP_LIN.get(l.split()[1]) for l in ls}) == 1, (s, ls)
assert any(":manager" in s for s in SESS) and any(":prop-" in s for s in SESS), list(SESS)
print("reused sessions:", {s.split(":", 2)[2]: len(v) for s, v in SESS.items()})
gm = r.get("evolution_map")
assert gm and os.path.isfile(gm) and not gm.startswith(RUN), gm
mp = json.load(open(gm[:-5] + ".json"))
assert len([x for x in mp["rows"] if "cand" in x]) == len([e for e in ev if e["event"] == "verdict" and e["id"] != "init"])
assert mp["best"][0] == r["final_champion"], (mp["best"], r["final_champion"])
if not r["stopped"]:  # v7.8: the regular stage summary reaches the result, the map and the report directory
    assert r["evolve_summary"] == "records/reports/evolve-summary.md", r.get("evolve_summary")
    assert "L1 held up" in (mp.get("evolve_summary") or ""), mp.get("evolve_summary")
    assert os.path.isfile(os.path.dirname(gm) + "/evolve-summary.md"), os.listdir(os.path.dirname(gm))
    assert [e["stage"] for e in ev if e["event"] == "stage_summary"][0] == "evolve", ev
if r["synthesis_used"]:  # v7.5: the synthesis stage summary reaches the result and the map
    assert r["synthesis"]["summary"] == "records/reports/synthesis-summary.md", r["synthesis"]
    assert "s1 combined" in (mp.get("synthesis_summary") or ""), mp.get("synthesis_summary")
    assert all(x["cand"].get("did") for x in mp["rows"] if "cand" in x and x["cand"]["id"] in briefed - {LIAR}), \
        [x["cand"]["id"] for x in mp["rows"] if "cand" in x and not x["cand"].get("did")]
low = {l for c in calls for (l, ag, _) in c.calls if ag in ("kevo-recorder", "kevo-verifier") or l.startswith("score ")}
assert low and all(EFFORT.get(l) == "low" for l in low), {l: EFFORT.get(l) for l in low if EFFORT.get(l) != "low"}
rest = [l for c in calls for (l, ag, _) in c.calls if l not in low]
assert rest and all(EFFORT.get(l) is None for l in rest), {l: EFFORT.get(l) for l in rest if EFFORT.get(l)}
print("effort: low for", len(low), "recorder/verifier/score calls, default for", len(rest))
rp = r.get("report")  # v7.14: the bilingual report, outside RUN, with every outline section in both languages
assert rp and os.path.isfile(rp) and not rp.startswith(RUN), rp
page = open(rp).read()
secs = json.load(open(os.path.dirname(rp) + "/report-outline.json"))
assert all(f"id='zh-{x['id']}'" in page and f"id='en-{x['id']}'" in page for x in secs), "section ids"
assert [x["id"] for x in secs][:3] == ["overview", "setup", "plan"] and secs[-1]["id"] == "final", secs
print("report:", rp, "|", len(secs), "sections", [x["id"] for x in secs])
print("evolution map:", gm, "| best", mp["best"])
print("FINAL", r["final_champion"], "| gain", r["normalised_gain"], "| calls", [len(c.calls) for c in calls])
print("refused forbidden edits:", ",".join(REFUSED) or "none")
EVS = [json.loads(x) for x in open(RUN + "/records/events.jsonl")]
REF_EV = sorted(e["id"] for e in EVS if e["event"] == "add_refused")
assert REF_EV == sorted(REFUSED), (REF_EV, REFUSED)  # v7.20: every refusal is logged
for c in PLANTED:  # v7.20: scored candidates had the planted cache scrubbed
    if any(e["event"] == "score" and e["id"] == c for e in EVS):
        assert not os.path.exists(RUN + "/records/candidates/" + c + "/program/__pycache__"), c
print("planted caches scrubbed:", ",".join(PLANTED) or "none")
print("MOCK_V7 PASS")
