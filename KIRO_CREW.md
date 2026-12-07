# Kiro Evolve: instructions for Kiro Crew

A Kiro Crew session that is told to read this file runs Kiro Evolve by following it. People looking for
an overview of the project should read `README.md`.

## Start here

Work from the repository root (the directory of this file). Unless the user names a scenario, run the
sample: `scenarios/sample.json` with `--preset sample`.

1. If `.venv` does not exist, create it: `uv venv .venv --python 3.12 && uv pip install -r requirements.txt`.
   If `uv` or Python 3.12 is missing, tell the user and stop.
2. For a scenario other than the sample, check its scenario file against `SCENARIO.md` (section 6 has
   the checks) and make the decisions in "What you decide" below. For the sample, nothing is to decide.
3. Pick a new `run_id` (for example `sample-<yyyymmdd-hhmm>`) and launch as "Build and run" step 3
   describes: launcher, then `workflow_run` with the packed template, then the source and args check.
4. Wait for the Workflow to finish: the run file `~/.kiro/crew/workflows/runs/<wf_id>.json` ends with a
   `run_finished` event. Check it every few minutes; a run takes tens of minutes.
5. Run the validity checks of `MANUAL.en.md` section 6, including the rescore outside the Workflow.
6. Report to the user: the Workflow id and run_id, `final_champion`, `baseline_hidden`,
   `final_champion_hidden`, `final_check` if present, `stopped` and `warnings`, the rescore numbers,
   the result of each validity check, and the paths of `report.html` and `evolution.html`.

The rest of this file is the detail behind these steps.

You are given one scenario (a directory with a program to improve, its public evaluator and its
hidden check). Your job: describe that scenario for the kit and run the kit's Workflow on it. This
kit gives you everything that is the same for every scenario, including the Workflow script, which
runs unchanged; you supply only what is specific to the scenario (scenario file, optional agent texts,
run sizes).
For people using the kit, the user manual is `MANUAL.en.md` (中文 `MANUAL.zh.md`); its first section,
"Where the kit fits", says which problems the kit suits: those whose result can be computed offline.
What a scenario must look like is in `SCENARIO.md`; `examples/sample-scenario/` with
`scenarios/sample.json` is a small free example.

## Repository layout

| Path | Content |
|---|---|
| `SCENARIO.md` (中文 `SCENARIO.zh.md`) | how to prepare a scenario directory and its scenario file (the brief for whoever sets up the environment) |
| `CONTRACT.md`, `VERSION.md`, `params.json` | the contract, version history, run sizes (`defaults`, `presets`) and paths |
| `agents/`, `template/`, `tools/`, `scenarios/`, `dev/` | role specs, the Workflow template, tools, scenario files (`sample.json`; your own scenario files there are ignored by git), mock and store tests |
| `examples/sample-scenario/` | the sample scenario directory (curve fitting; public and hidden points included) |
| `examples/decider-judge/` | optional helper for evaluators that judge answer equivalence with a local Strands Decider (not used by the kit itself) |
| `requirements.txt` | Python packages of `.venv` (not in git): `uv venv .venv --python 3.12 && uv pip install -r requirements.txt` |

Scenario directories other than the sample are not part of this repository. A scenario file names its
directory as `{SCENARIOS}/<dir>`; `{SCENARIOS}` is `paths.scenarios_root` in `params.json` (default
`~/workspace/kiro-evolve-scenarios`, override with `KEVO_SCENARIOS_ROOT`). Run trees are also outside the repository: `~/workspace/kiro-evolve-work` (RUN),
`~/workspace/kiro-evolve-verify` (HIDDEN) and `~/workspace/kiro-evolve-reports` (reports), as `params.json`
sets.

## What the kit provides

| Item | File | Status |
|---|---|---|
| Contract: roles, run flow, required reading, file checks, layout, version notes, result | `CONTRACT.md` | fixed |
| Agent definitions (proposer, evaluator, verifier, recorder, lineage manager, reporter) | `agents/kevo-*.json`, installed by the launcher as workspace agents in each role's working directory | fixed |
| Workflow validator (Kiro Crew's own check) | `tools/kevo_validate.py` | fixed |
| Workflow template | `template/kiro_evolve_v7.py` (commented), `template/kiro_evolve_v7.packed.py` (what you submit) | fixed: runs unchanged for every scenario |
| Version store | `tools/kevo_db.py` | fixed |
| Hidden ledger, evolution-map drawer and report tool (verifier and reporter only) | `tools/kevo_ledger.py`, `tools/kevo_graph.py`, `tools/kevo_report.py` | fixed; never write under RUN |
| Launcher | `tools/kevo_launch.py` | fixed |
| Packer, mock, store tests (kit development) | `tools/kevo_pack.py`, `dev/` | fixed |
| Run sizes | `params.json` (`defaults`, `presets`) | defaults; override with launcher options and a reason |
| Sample scenario | `examples/sample-scenario/`, `scenarios/sample.json` | reference |

You do not edit any code or the template. Everything specific to a scenario goes into the scenario
directory, the scenario file and the launcher options. Agents pass parameters to the kit code; the code
enforces the data rules (unique ids and lineage names, existing parents, lineages that start from
accepted programs, append-only log, scores tagged with an evaluator version, reading lists checked
against the mode, no hidden-score option).

## How a run proceeds

- Each open lineage has at most one candidate in flight and claims the next of `candidates`
  (M) regular candidates as soon as it is free, first come first served. Faster lineages therefore
  get more candidates; the result reports how many each got (`per_lineage`).
- Every candidate is scored on its own by a SCORE call that uses a frozen published evaluator version.
  Changing the evaluator is a separate OPTIMIZE call, triggered after `eval_evidence` (N) new
  verdicts; it publishes a new version only when its check on past verdicts supports the change.
- The lineage manager decides after every L new verdicts (L = open lineages), one call at a time.
- The synthesis stage runs after M is used up, in batches whose size the manager chooses, at most
  `synthesis_max` candidates in total, not counted in M. `synthesis: false` turns it off.
- The final phase draws the evolution map (`<reports_parent>/<run_id>/evolution.html`, from `tools/kevo_graph.py`):
  one column per lineage, one row per finished candidate, with lineage events and evaluator versions.
  It shows hidden scores, so it is drawn in HIDDEN and never copied into RUN.
- (v7.14) Last, the reporter role (`kevo-reporter`, working directory `HIDDEN/work/reporter`) writes the run
  report `<reports_parent>/<run_id>/report.html`: Chinese and English with a switch, one section per workflow
  stage (setup, plan, regular candidate segments, every manage and optimize call, the two summaries, each
  synthesis decision and batch, final), each with what was done, its basis and its conclusion, then the map.
  `tools/kevo_report.py outline` gives it the sections and files; `render` checks and renders its two files.
- The lineage manager writes two stage summaries: `evolve-summary.md` when the regular stage ends (per lineage:
  direction, each candidate's change and verdict, how it ended, what is left for synthesis) and
  `synthesis-summary.md` after synthesis. Both are copied into the report directory and shown on the map.

## What you decide

1. **Scenario file** `scenarios/<name>.json` with the fields in `SCENARIO.md` section 5: the scenario
   format: the program directory and its editable files (required), and where they differ from the defaults
   the evaluator command, score field and the scenario's Python (`SCENARIO.md` section 5.1); public files and `forbidden` names; the original hidden check (`verify_cmd`, `CAND`
   = candidate path) and how to read it (`verify_desc`); environment exports; `final_cmd` if the
   scenario has a fresh set; a free deterministic check (`free_check`) only if proposers must not reach the
   evaluator with a crashing program (the sample has none); `rise_margin`
   (the hidden-score change that counts as progress for stagnation, e.g. one test item). Never put
   hidden data or hidden answers into any field.
2. **Task text** for proposers: what to change, the rules of the program, the score definition.
   Say that the evaluator agent runs evaluations; proposers do not.
3. **Scenario texts for the agents**, all in the scenario file: `evaluator_hint` (evaluator, required),
   `proposer_guidance` (proposers, optional) and `manager_hint` (lineage manager, optional). Decide
   whether to pass the optional ones; what each should and should not contain is in `MANUAL.en.md`
   section 4. The mode texts,
   mode choice, inspiration choice and synthesis focus are fixed in the template. Do not hard-code
   lineage directions; the manager plans them.
4. **Parameters**, all fixed before the run: `candidates`, `lineages`, `max_lineages` (keep it at
   4 or less: the Workflow runs at most 4 agent calls at once), `synthesis`, `synthesis_max`,
   `eval_evidence`, from `params.json` or other values with a reason. Each candidate costs one
   proposal, one public evaluation and one hidden check.
5. **Evaluation budget** (`eval_budget`) when public evaluations cost money: one sentence with the
   limit for the run and the cost of one original evaluation. The evaluator and the manager get it.

## Build and run

1. Write the scenario directory and the scenario file (`SCENARIO.md`), and run the checks of its
   section 4.
2. Check before running: `verify_cmd` runs the scenario's original check unchanged; no `forbidden` name
   is in `public_files`; no scenario text contains hidden data.
3. Launch: `.venv/bin/python tools/kevo_launch.py scenarios/<name>.json <run_id>
   [--preset NAME] [--candidates M] ...` (all options: `MANUAL.en.md` section 4) prints the args on stdout
   (the built role agents go to stderr), builds RUN (`kevo_db.py setup`), pre-creates HIDDEN
   and **builds the six role agents first** (v7.4): each role's spec from `agents/` becomes a read-only
   workspace agent in that role's working directory, with only its own prompt and tools, and a sha256
   manifest goes to `HIDDEN/setup/agents.sha256`. A failed launch needs a new run_id, or those
   directories removed. `--role-files` (the default agent reads its role from `agents/`, no tool limits) is
   a fallback only; say why if you use it. Start the
   workflow with `workflow_run` (source = the text of `template/kiro_evolve_v7.packed.py`, args = that
   JSON object; the args are an object, not a string; read the 45,000-character file in parts and pass it
   unchanged). Then compare the submitted `source` in
   `~/.kiro/crew/workflows/runs/<wf_id>.json` with the packed file (`MANUAL.en.md` section 4).
4. While it runs, read `RUN/records/events.jsonl`, `RUN/records/lineages/` and the Workflow log; after it
   finishes, report the Workflow result, where the run tree is and where the evolution map is.
5. To continue an interrupted run, start the same workflow with the args in
   `HIDDEN/setup/launch_args.json` plus `"resume": true`. Resume rebuilds the state from
   the version store; a claimed candidate without a verdict becomes invalid and its claim stays used.

## Rules for you

- Do not open or copy files under HIDDEN yourself, and do not read the scenario's hidden data (if you built
  the scenario, a leak check after the run may search RUN for hidden strings in a script that prints only
  match counts). The
  evolution map is for the person who started the run; report its path, do not copy it into RUN.
- After the run you may rescore the champion with the scenario's original check: run `verify_cmd` (and
  `final_cmd`) in the scenario source directory, not in HIDDEN, and read only the printed numbers
  (`MANUAL.en.md` section 6).
- Do not edit the template, the tools, the agent definitions or `CONTRACT.md`.
- Record your choices in the scenario file's `_note`: which optional texts you passed and why, and the
  launcher options you used and why.
