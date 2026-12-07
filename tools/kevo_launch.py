#!/usr/bin/env python3
"""EXAMPLE launcher. Builds the args for one run of a scenario workflow and pre-creates RUN and
HIDDEN (a Workflow cannot create the working directory of its first agent).

Usage: kevo_launch.py <scenario.json> <run_id> [--preset NAME [--preset-file presets.json]] [--candidates M]
       [--lineages N] [--max-lineages N] [--synthesis true|false] [--synthesis-max N] [--eval-evidence N]
       [--role-files]
Run sizes: params.json 'defaults', then the preset (params.json 'presets', plus --preset-file), then the
options. --synthesis is off only for the value false. M counts regular candidates only; synthesis candidates
are capped by --synthesis-max.
By default the launcher builds the six role agents first, as workspace agents in each role's working
directory, and writes their sha256 manifest to HIDDEN/setup/agents.sha256; --role-files is the old fallback
where the default agent reads its role from agents/.
Prints the args JSON to pass to workflow_run and writes it to HIDDEN/setup/launch_args.json (in HIDDEN: the
args name HIDDEN, and every RUN agent may read RUN).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
REQUIRED = ["scenario_dir", "task", "public_files", "forbidden", "eval_desc", "verify_cmd", "verify_desc",
            "evaluator_hint", "editable"]
OPTIONAL = {"env_exports": "", "verify_env": "", "free_check": "", "proposer_guidance": "",
            "final_cmd": "", "final_desc": "", "eval_budget": "", "manager_hint": "",
            # v7.18/v7.19: scenario format; see SCENARIO.md section 5.1 (editable is required, see REQUIRED)
            "program_dir": "program", "eval_cmd": "", "score_key": "combined_score", "scenario_python": ""}
MANAGER_HINT_MAX = 1500  # characters; the hint is added to every lineage-manager call
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
JUNK = ("__pycache__", ".git", "node_modules", ".ipynb_checkpoints", ".DS_Store", "*.pyc")  # as kevo_db.py


def check_format(scen: dict, spython: str) -> str:
    """v7.18/v7.19: the scenario format fields; returns an error text or ''. Runs before any directory is made."""
    import fnmatch
    pd = scen.get("program_dir", "program")
    src = Path(scen["scenario_dir"])
    if (not isinstance(pd, str) or not pd or Path(pd).is_absolute() or ".." in Path(pd).parts
            or Path(pd) == Path(".") or not (src / pd).is_dir()):
        return f"program_dir must be a directory inside scenario_dir (not scenario_dir itself): {pd!r}"
    files = [f.relative_to(src / pd).as_posix() for f in sorted((src / pd).rglob("*")) if f.is_file() and not any(
        fnmatch.fnmatchcase(part, j) for part in f.relative_to(src / pd).parts for j in JUNK)]
    if not files:
        return f"program_dir {pd!r} has no files"
    ed = scen.get("editable")
    if not isinstance(ed, list) or not ed or not all(isinstance(x, str) and x.strip() for x in ed):
        return "editable must be a non-empty list of glob patterns (paths relative to program_dir)"
    if not any(fnmatch.fnmatchcase(f, pat) for f in files for pat in ed):
        return f"no file of program_dir matches editable {ed}: {', '.join(files[:10])}"
    sk = scen.get("score_key", "combined_score")
    if not isinstance(sk, str) or not NAME_RE.match(sk):
        return "score_key must be a JSON field name (letters, digits, _ . -)"
    ec = scen.get("eval_cmd", "")
    if ec and (not isinstance(ec, str) or "PROGRAM" not in ec):
        return "eval_cmd must contain PROGRAM (replaced by the candidate's path)"
    if not (os.path.isfile(spython) and os.access(spython, os.X_OK)):
        return f"Python for the scenario not found or not executable: {spython}"
    return ""
PUBLIC = ["task", "eval_desc", "evaluator_hint", "free_check", "proposer_guidance", "eval_budget"]


# v7.4: each role's agent is installed as a workspace agent in that role's working directory
# (<cwd>/.kiro/agents/<name>.json), which Kiro Crew resolves for a workflow call with that cwd when the
# user-level ~/.kiro/agents has no spec of the same name. A workspace spec keeps only these keys (Kiro Crew
# PROJECT_SPEC_HONOURED_KEYS) and gets no MCP servers, so each role runs with exactly its own tools.
# v7.7: every agent's working directory: RUN/work/<role>, the verifier's HIDDEN/scenario.
ROLE_DIRS = {"kevo-proposer": "RUN/work/proposer", "kevo-evaluator": "RUN/work/evaluator",
             "kevo-manager": "RUN/work/manager", "kevo-recorder": "RUN/work/recorder", "kevo-verifier": "HIDDEN/scenario",
             "kevo-reporter": "HIDDEN/work/reporter"}  # v7.14: the reporter reads RUN and the hidden ledger
# v7.11: includeCrossSessionContext false keeps the user's stored memory and lessons out of every role call
SPEC_KEYS = ("name", "description", "prompt", "includeCrossSessionContext", "tools", "excludedTools", "model")


def role_dir(run_root: Path, hidden_root: Path, where: str) -> Path:
    top, rel = where.split("/", 1)
    return (hidden_root if top == "HIDDEN" else run_root) / rel


def install_agents(run_root: Path, hidden_root: Path, manifest: Path) -> dict:
    import hashlib
    rows = []
    for name, where in ROLE_DIRS.items():
        spec = json.loads((KIT / "agents" / f"{name}.json").read_text(encoding="utf-8"))
        d = role_dir(run_root, hidden_root, where) / ".kiro" / "agents"
        d.mkdir(parents=True, exist_ok=True)
        if (Path.home() / ".kiro" / "agents" / f"{name}.json").exists():
            raise SystemExit(json.dumps({"error": f"~/.kiro/agents/{name}.json exists and would win over the "
                                                  "run's agent; remove or rename it"}))
        p = d / f"{name}.json"
        text = json.dumps({k: spec[k] for k in SPEC_KEYS if k in spec}, indent=2, ensure_ascii=False) + "\n"
        p.write_text(text, encoding="utf-8")
        p.chmod(0o444)
        rows.append(f"{hashlib.sha256(text.encode()).hexdigest()}  {p}")
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return {n: str(role_dir(run_root, hidden_root, w) / ".kiro" / "agents" / f"{n}.json") for n, w in ROLE_DIRS.items()}


def build_hidden(scenario_dir: str, kit_tools: str, hidden_root: Path) -> None:
    """v7.7: HIDDEN/scenario (full scenario, the verifier's working directory), HIDDEN/setup/tools (ledger and
    map tools), HIDDEN/records (ledger, verifier call records). Done here, not by an agent."""
    import shutil
    src = Path(scenario_dir)
    for p in src.iterdir():
        dst = hidden_root / "scenario" / p.name
        (shutil.copytree(p, dst, dirs_exist_ok=True) if p.is_dir() else shutil.copyfile(p, dst))
    for t in ("kevo_ledger.py", "kevo_graph.py", "kevo_report.py"):
        shutil.copyfile(Path(kit_tools) / t, hidden_root / "setup" / "tools" / t)
    (hidden_root / "records").mkdir(exist_ok=True)


def opt(name: str, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else None


PATH_ENV = {"scenarios_root": "KEVO_SCENARIOS_ROOT", "python": "KEVO_PYTHON", "run_parent": "KEVO_RUN_PARENT",
            "hidden_parent": "KEVO_HIDDEN_PARENT", "reports_parent": "KEVO_REPORTS_PARENT",
            "kit_tools": "KEVO_KIT_TOOLS"}


def resolve_paths(raw: dict) -> dict:
    """v7.17: params.json paths may use {KIT} (this repository) and ~; an environment variable from
    PATH_ENV overrides each one. Returns absolute paths."""
    import os
    out = {}
    for k, v in raw.items():
        v = os.environ.get(PATH_ENV.get(k, ""), v)
        # abspath, not resolve(): resolve() follows .venv/bin/python to the base interpreter and drops the venv
        out[k] = os.path.abspath(os.path.expanduser(v.replace("{KIT}", str(KIT))))
    return out


def expand(obj, paths: dict):
    """v7.17: scenario strings may use {SCENARIOS}, {PYTHON} and {KIT}; they are replaced before use."""
    if isinstance(obj, str):
        return (obj.replace("{SCENARIOS}", paths["scenarios_root"]).replace("{PYTHON}", paths["python"])
                .replace("{KIT}", str(KIT)))
    if isinstance(obj, dict):
        return {k: expand(v, paths) for k, v in obj.items()}
    return obj


def main() -> int:
    params = json.loads((KIT / "params.json").read_text(encoding="utf-8"))
    paths = resolve_paths(params["paths"])
    raw = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    # v7.18: scenario_python (optional) is the scenario's own interpreter: {PYTHON} in this scenario's strings
    # and the default eval_cmd use it; the kit's tools keep paths.python
    spaths = dict(paths)
    if raw.get("scenario_python"):
        spaths["python"] = os.path.abspath(os.path.expanduser(expand(str(raw["scenario_python"]), paths)))
    scen = expand(raw, spaths)
    run_id = sys.argv[2]
    rec = dict(params["defaults"])
    preset = opt("--preset")
    if preset:
        presets = dict(params.get("presets") or {})
        if opt("--preset-file"):  # presets kept next to scenarios outside the repository
            presets.update(json.loads(Path(opt("--preset-file")).read_text(encoding="utf-8")))
        if preset not in presets:
            print(json.dumps({"error": f"unknown preset {preset}; known: {', '.join(sorted(presets))}"}))
            return 1
        rec.update(presets[preset])
    missing = [k for k in REQUIRED if not scen.get(k)]
    if missing:
        print(json.dumps({"error": "scenario is missing " + ", ".join(missing)}))
        return 1
    err = check_format(scen, spaths["python"])
    if err:
        print(json.dumps({"error": err}))
        return 1
    mh = scen.get("manager_hint", "")
    if not isinstance(mh, str) or len(mh) > MANAGER_HINT_MAX:  # checked before any directory is created
        print(json.dumps({"error": f"manager_hint must be a string of at most {MANAGER_HINT_MAX} characters"}))
        return 1
    run_root = Path(paths["run_parent"]) / run_id
    hidden_root = Path(paths["hidden_parent"]) / run_id
    reports_root = Path(paths["reports_parent"]) / run_id  # v7.7: what the person reads, outside RUN
    if run_root.exists() or hidden_root.exists() or reports_root.exists():
        print(json.dumps({"error": f"exists: {run_root}, {hidden_root} or {reports_root}"}))
        return 1
    run_root.mkdir(parents=True)
    for d in ("setup/tools", "scenario", "records"):
        (hidden_root / d).mkdir(parents=True)
    reports_root.mkdir(parents=True)
    (run_root / "setup").mkdir()
    full = {k: scen[k] for k in REQUIRED}
    for k, v in OPTIONAL.items():
        full[k] = scen.get(k, v)
    syn = opt("--synthesis")
    num = {"candidates": opt("--candidates", int) or rec["candidates"],
           "lineages": opt("--lineages", int) or rec["lineages"],
           "max_lineages": opt("--max-lineages", int) or rec.get("max_lineages", rec["lineages"] + 1),
           "synthesis": (syn.lower() != "false") if syn is not None else bool(rec.get("synthesis", True)),
           "synthesis_max": opt("--synthesis-max", int) if "--synthesis-max" in sys.argv else rec.get("synthesis_max", 6),
           "eval_evidence": opt("--eval-evidence", int) if "--eval-evidence" in sys.argv else rec.get("eval_evidence", 4),
           "rise_margin": float(scen.get("rise_margin") or 0)}
    # same clamps as the template, so the manager's brief states the bounds the script enforces
    num["candidates"] = max(1, num["candidates"])
    num["lineages"] = min(8, max(1, num["lineages"]))
    num["max_lineages"] = min(8, max(num["lineages"], num["max_lineages"]))
    num["synthesis_max"] = max(0, min(12, num["synthesis_max"]))
    num["eval_evidence"] = max(0, num["eval_evidence"])
    # Public scenario text goes to RUN/scenario.json, which kevo_db.py brief reads to build each
    # agent's assignment; it keeps the workflow_run call small. Nothing about HIDDEN goes there.
    pub = {k: full[k] for k in PUBLIC}
    pub.update(num)
    pub["python"] = paths["python"]
    # v7.18: the scenario format, read by kevo_db.py (setup and briefs); none of it is hidden
    full["eval_cmd"] = full["eval_cmd"] or spaths["python"] + " EVALDIR/evaluator.py PROGRAM"
    for k in ("program_dir", "editable", "eval_cmd", "score_key"):
        pub[k] = full[k]
    (run_root / "setup" / "scenario.json").write_text(json.dumps(pub, indent=2, ensure_ascii=False), encoding="utf-8")
    # Build RUN here (public files, store, run_eval.sh), so no RUN agent is given the scenario source path.
    kt = scen.get("kit_tools", paths["kit_tools"])
    r = subprocess.run([paths["python"], kt + "/kevo_db.py", "setup", "--run", str(run_root), "--src",
                        full["scenario_dir"], "--python", paths["python"], "--public", full["public_files"],
                        "--forbidden", full["forbidden"], "--env", full.get("env_exports", "")],
                       capture_output=True, text=True)
    if r.returncode != 0 or '"ok": true' not in r.stdout:
        print(json.dumps({"error": "RUN setup failed", "out": (r.stdout + r.stderr)[-800:]}))
        return 1
    build_hidden(full["scenario_dir"], kt, hidden_root)
    args = {k: full[k] for k in full if k not in PUBLIC}
    if "--role-files" in sys.argv:  # fallback: the default agent reads its role from the kit file
        args["role_dir"] = str(KIT / "agents")
    else:  # v7.4 default: build the role agents first (tools and prompt fixed per role); hashes outside RUN
        specs = install_agents(run_root, hidden_root, hidden_root / "setup" / "agents.sha256")
        args["agents_manifest"] = str(hidden_root / "setup" / "agents.sha256")
        # stdout stays the args JSON; the built agents go to stderr (review K74-1)
        print(json.dumps({"role_agents": specs, "manifest": args["agents_manifest"]}, ensure_ascii=False),
              file=sys.stderr)
    args.update(num)
    args.update({"run_root": str(run_root), "hidden_root": str(hidden_root), "reports_root": str(reports_root),
                 "python": paths["python"], "kit_tools": scen.get("kit_tools", paths["kit_tools"])})
    # The args name HIDDEN and the hidden check, so they are kept in HIDDEN/setup (agents in RUN may read
    # everything there). Resume reads them from here.
    (hidden_root / "setup" / "launch_args.json").write_text(json.dumps(args, indent=2, ensure_ascii=False),
                                                           encoding="utf-8")
    print(json.dumps(args, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
