# Kiro Evolve user manual

中文版：`MANUAL.zh.md`

Kiro Evolve improves a program step by step with several agents on Kiro Crew: proposers change the program, the evaluator scores it with the public evaluator, the verifier accepts or rejects it with the hidden check, and the lineage manager sets the directions. The loop follows OpenEvolve and runs as a Kiro Crew Workflow. This manual covers how to use it; the project overview is `README.md`; the rules are in `KIRO_CREW.md` (the instructions for the Kiro Crew session that runs the kit), `SCENARIO.md` (the scenario format) and `CONTRACT.md` (the flow contract).

## Where the kit fits

Kiro Evolve fits problems whose result can be computed in advance: given a candidate program, the evaluator can work out how well it does on offline data. The loop pushes that score as high as it can, so whoever writes the scenario decides whether the score stands for the result they want, and writes the reason in the scenario file's `_note`. The reason can be a logical argument, or historical data showing that offline scores and real results rank the same way.

It fits when:

- the evaluator scores automatically, and the score can express partial success (not just right or wrong);
- one evaluation takes minutes at most and its cost is acceptable; when scores vary, `rise_margin` and `eval_budget` handle it;
- there is hidden data, separate from the public data.

Examples:

- the sample scenario (curve fitting);
- sensor-anomaly (anomaly detection in sensor series): hidden score 0.4402 -> 0.9936;
- delivery-eta (delivery time estimation, two editable files in the program directory): hidden score 0.3848 -> 0.9701-0.9842 over six runs.

It does not fit when:

- only a person can judge the result, or the result shows only after launch;
- one evaluation takes hours or costs a lot;
- the first candidate already scores the maximum (for example A + B), leaving nothing to evolve.

For a problem whose result is known only after launch, give the kit the part whose result can be computed offline, for example faster retrieval at equal recall inside a ranking system.

## 1. Requirements

| Item | Requirement |
|---|---|
| Kiro Crew | can start a Workflow with `workflow_run`; Workflow agents run only in directories under `~/workspace(s)` or `~/workplace(s)`, so the three run directories default to `~/workspace` |
| Model | all 6 role agents use `claude-opus-5.5` (the `model` field in `agents/*.json`) |
| Python | 3.12 in a uv environment: `uv venv .venv --python 3.12 && uv pip install -r requirements.txt` |
| Validator | `tools/kevo_validate.py` uses Kiro Crew's own Python (`~/.kiro/crew-venv-current`) |

## 2. Overview

1. Prepare a scenario: a scenario directory and a scenario file `scenarios/<name>.json`, as `SCENARIO.md` describes (中文 `SCENARIO.zh.md`).
2. Decide the scenario texts for the agents and the run sizes: they go into the scenario file and the launcher options (section 4). The template and the tools are never edited.
3. Launch: the launcher creates the run directories and the role agents; then submit the template's packed file `template/kiro_evolve_v7.packed.py` with `workflow_run`, the same file for every scenario.
4. Watch the run; read the result and the report when it ends.
5. Rescore the champion outside the Workflow to confirm the result.

Steps 2-5 can be given to a Kiro Crew session. Send it:

```
Read KIRO_CREW.md and follow it for scenarios/<name>.json with M=<n>.
```

An agent can also prepare the scenario: have it read `SCENARIO.md` and tell it the task, where the data comes from and how the score is defined.

### 2.1 How a candidate is made

Each lineage works on one candidate at a time. Before each proposal the Workflow picks the call's **mode**, and `kevo_db.py brief` writes the proposer's assignment (the brief): the lineage direction, the scenario's `task`, the mode text, a required-reading list and the registration command.

The required reading is: the parent's program directory, `CHANGE.md` and `EVAL.md`; the output of `digest`; up to 3 recent rejected attempts of the lineage; the latest decision note of the lineage manager; the evaluator agent's `notes.md`. In recombine mode it adds the inspiration.

`digest` is the store's summary, printed by `kevo_db.py digest`, without hidden scores: one row per candidate (lineage, parent, mode, accepted or rejected, public score and evaluator version, first line of `CHANGE.md` and of `EVAL.md`), each lineage's champion, direction and open/close record, the list of decision notes, and the current evaluator version. A regular proposal sees its own lineage; a synthesis proposal sees all lineages.

The Workflow's fixed code picks the mode from the lineage's stagnation: the number of its candidates finished since its hidden score last rose by more than `rise_margin` (a tie is accepted but is not a rise).

| Mode | When | What the proposer is asked to do |
|---|---|---|
| start | the lineage's first candidate | make the lineage direction the core of the change; do not repeat other lineages' work |
| refine | no stagnation | fix the weakness that most limits the parent on unseen data; keep what made it win |
| bold | stagnation 2 or more, and the last mode was not bold | a clearly different approach within the direction, from the parent or from the initial program; avoid rejected directions |
| recombine | stagnation 1 or more, and an inspiration exists | bring the most useful idea of the inspiration into the parent, and only that part |
| explore | stagnation 1 or more, and no inspiration | change a part the lineage's recent attempts did not change |
| synthesis | the synthesis phase | start from the run's best program, read all lineages, combine what held up, avoid what was rejected anywhere |

The inspiration is the lineage's rejected attempt with the highest hidden score, champions excluded. The Workflow gives the proposer only its id, never the score. One attempt serves as inspiration at most twice.

The mode rule and texts are tested fixed values in the template; scenarios do not change them.

## 3. Prepare a scenario

`SCENARIO.md` (中文 `SCENARIO.zh.md`) gives the layout of the scenario directory, the interfaces of the evaluator and the hidden check, and every field of the scenario file. The repository includes a small free example: `examples/sample-scenario` with `scenarios/sample.json` (curve fitting, about 1 s per evaluation).

Put scenario directories under `paths.scenarios_root` in `params.json` (default `~/workspace/kiro-evolve-scenarios`) and refer to them as `{SCENARIOS}/<dir>` in the scenario file; `{KIT}` (this repository) and absolute paths also work.

### 3.1 Evaluators that call a model

When the score needs a judgment of meaning (for example, whether a QA answer means the same as the reference answer), the evaluator and the hidden check may call a model. The kit only reads the `score_key` field and does not care how the score is computed, so no code changes are needed; everything below goes into the scenario directory and the scenario file.

Ways to judge:

| Option | Answer | Cost | Same input, repeated |
|---|---|---|---|
| LLM judge (for example a model on Bedrock) | generated text, parsed by the evaluator | per token | may differ |
| Decision model Jev (hosted) | yes/no probability, choice, score levels | hosted service, pricing to be confirmed | to be checked |
| Decision model Strands Decider (open source, runs locally) | as above, `POST /v1/systemone` | free, uses local memory | identical over 5 repeats on our machine |

Installing and serving Strands Decider: [strands-labs/strands-decider](https://github.com/strands-labs/strands-decider). `examples/decider-judge` in this repository is a QA answer-equivalence helper: install, start the server, validate the judge against human labels, and call it from an evaluator.

In the scenario file:

- Put the model id, region and service address in `env_exports` (public evaluator) and `verify_env` (hidden check).
- The evaluator and the hidden check print the cost of each call (`SCENARIO.md` sections 3.4 and 4.2); `eval_budget` states in one sentence the spend limit for public evaluations and the cost of one.
- If the judgment varies, set `rise_margin` to at least the score difference between repeated evaluations of one program.
- A failed model call (service not running, time-out, throttling) is an evaluator error: exit non-zero with a message instead of printing a score of 0, which would be read as a bad candidate.

Validate the judge first: take 50-100 human-labeled items (reference answer, candidate answer, equivalent or not), measure how often the judge agrees with the labels, choose the threshold, and record the result in `_note`. Where the judge and the labels disagree, evolution pushes the score toward the judge's errors.

Recommended for QA equivalence: first an exact match after normalizing (lower case, no punctuation or articles), which counts as correct; only items that do not match get one yes/no question to the model, scored by the probability or a threshold. Most items then need no model call, which keeps cost and variation low. Token F1 alone fails on items such as `NYC` against `New York City` (0) and `George W. Bush` against `George H. W. Bush` (0.857).

Keeping candidates from gaming the judge:

- Give the judge only the program's final answer, with a length limit. A program may add text aimed at the judge, or list several answers at once.
- Fix the judge's question and threshold in the evaluator file; in `evaluator_hint`, state what the evaluator agent must not change when it improves the public evaluator (judge question, threshold, model).
- In the hidden check, use another model or another wording, and also report a metric that needs no model (for example the exact-match rate). A growing gap between the two means candidates are fitting the public judge.

Reference measurement (14 hand-written QA pairs, not an accuracy estimate): Strands Decider 2B (`strands-decider-2B-qwen3.5-v1-2610`, 4.5 GB download, 8.2 GB server memory) on a 16-core aarch64 CPU, about 1.0 s per yes/no question. At threshold 0.5 it judged 12 pairs correctly; token F1 ≥ 0.5 judged 6. The two misses: `Apple Inc.` against `Apple Records` (0.80) and `Marie Curie` against `Marie and Pierre Curie` (0.80, half of the answer, labeled not equivalent).

## 4. Scenario texts, run sizes and launch

The builder edits no code. The template `template/kiro_evolve_v7.py` runs unchanged for every scenario; its mode texts, mode choice, inspiration choice and synthesis focus are tested, fixed values. Scenarios differ in three places only: the scenario file, the scenario texts for the agents (also in the scenario file) and the launcher options.

### 4.1 Scenario texts for the agents (the builder decides whether to pass them)

| Field | Who gets it | Required |
|---|---|---|
| `evaluator_hint` | the evaluator's OPTIMIZE calls (when it improves the public evaluator) | yes |
| `proposer_guidance` | every proposer call | no |
| `manager_hint` | the lineage manager's PLAN (first plan), DECISION (every lineage decision) and SYNTHESIS (every synthesis batch) calls; proposers do not get it directly, only through the directions the manager writes | no, at most 1,500 characters |

The manager can read the task text, the initial program (under `records/candidates/init/`), the public evaluator and, during the run, every candidate's verdict, `CHANGE.md` and `EVAL.md`. It decides how to split lineages and how to change directions from that material. So pass `manager_hint` only for facts that affect the lineage split or how progress is judged and that the task text and the public files do not show.

`manager_hint` may say:
- Evaluation noise: how much one program's score varies between repeated evaluations (for example "0.03-0.07 between two runs"), so the manager can judge whether a small rise is progress.
- Evaluation cost or time per evaluation, so the manager can size the number of lineages.
- Which parts of the program can be changed independently, only where the code structure does not show it.
- Known failure modes, for example "a run time near the limit scores 0".

`manager_hint` must not contain:
- Hidden data, the form of the hidden check or any hidden score.
- Assigned lineage directions or a division of work such as "L1 does the layout"; splitting lineages is the manager's job.
- Anything already in the task text; repeating it only uses the manager's context.

`proposer_guidance` holds domain knowledge every proposal should consider, such as known good directions and common pitfalls; no hidden information either. Very specific guidance (a ready solution) can make all lineages follow the same path (an assumption, not measured). `evaluator_hint` says how the public evaluator could be improved, for example repeated evaluation against noise or extra reported metrics; the hidden check never changes.

Record in the scenario file's `_note` which texts you passed and why, and the launcher options you used.

### 4.2 Launch

Run from the repository root with `P=.venv/bin/python`.

```
$P tools/kevo_launch.py scenarios/<name>.json <run_id> [options]
```

Launcher options (without them, `defaults` in `params.json` apply):

| Option | Meaning |
|---|---|
| `--preset NAME` | use `presets.NAME` of `params.json` (the repository has `sample`) |
| `--preset-file F` | also look up `--preset` in the JSON file F (for presets kept next to scenarios outside the repository) |
| `--candidates M` | total regular candidates, first come first served across lineages |
| `--lineages N` / `--max-lineages N` | suggested first lineage count / upper bound (keep the bound at 4 or less: a Workflow runs at most 4 agent calls at once) |
| `--synthesis true\|false` / `--synthesis-max N` | synthesis stage on or off / cap on synthesis candidates (not counted in M); only `false` turns `--synthesis` off |
| `--eval-evidence N` | one evaluator optimize call after every N new verdicts (0 = never) |

The launcher prints the args as one JSON object on **stdout** (also written to `<HIDDEN>/setup/launch_args.json`); the list of role agents it built goes to **stderr** as a second JSON object, so do not merge the two streams (`2>&1`) when you take the args, for example `kevo_launch.py ... > args.json 2> agents.json`. In Kiro Crew call `workflow_run` with `source` = the full text of `template/kiro_evolve_v7.packed.py` and `args` = that JSON object (an object, not a string). After a failed launch use a new `run_id`, or remove the three directories it created.

`workflow_run` takes the script only as inline text. The packed file is about 45,000 characters, more than one file read returns in some agent tools, so read it in parts and pass the text unchanged (one-space indents and the two non-ASCII quote characters in `clean()` included); the check below finds any difference.

To confirm the submitted script equals the packed file (the host drops the trailing newline); compare `args` in the same file with the launcher's stdout the same way:

```
python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(d['source'].rstrip()==open(sys.argv[2]).read().rstrip())" \
  ~/.kiro/crew/workflows/runs/<wf_id>.json template/kiro_evolve_v7.packed.py
python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(d['args']==json.load(open(sys.argv[2])))" \
  ~/.kiro/crew/workflows/runs/<wf_id>.json args.json   # args.json: the launcher's saved stdout
```

Changing the template itself is kit development, not builder work: afterwards run `tools/kevo_validate.py`, `dev/repeat_mock.sh` and `dev/check_db.sh`, regenerate `template/kiro_evolve_v7.packed.py` with `tools/kevo_pack.py`, and add a version note to `VERSION.md`.

## 5. While it runs

All three directories are outside the repository. `paths` in `params.json` sets them; the environment variables `KEVO_RUN_PARENT`, `KEVO_HIDDEN_PARENT` and `KEVO_REPORTS_PARENT` override them.

| Directory | Default | Content | Who reads it |
|---|---|---|---|
| RUN | `~/workspace/kiro-evolve-work/<run_id>` | candidate programs, public evaluator versions, event log, lineage and decision records | every role |
| HIDDEN | `~/workspace/kiro-evolve-verify/<run_id>` | the full scenario (with hidden data), the hidden-score ledger | the verifier and the reporter only |
| Reports | `~/workspace/kiro-evolve-reports/<run_id>` | evolution map and run report, with hidden scores | people |

Progress: `workflow_status(<wf_id>)` in Kiro Crew (it can lag; the run file `~/.kiro/crew/workflows/runs/<wf_id>.json` ends with a `run_finished` event whose `data.result` is the result below and `data.duration_s` the Workflow time), or `RUN/records/events.jsonl` (claim, score and verdict of every candidate) and `RUN/records/lineages`. Never copy anything from HIDDEN or the report directory into RUN: proposers would see hidden scores.

## 6. Results and validity checks

Main fields of `workflow_result(<wf_id>)` after the Workflow ends:

| Field | Meaning |
|---|---|
| `final_champion` / `final_champion_hidden` | the final champion and its hidden score; on equal hidden scores the earlier lineage's champion is kept, so a synthesis candidate that only ties does not replace it (`synthesis.champion` names the synthesis lineage's own champion) |
| `baseline_hidden` | hidden score of the initial program: the first baseline reading, taken in the check of candidate `baseline_from`; `baseline_readings` = [count, mean, min, max] of all readings; `champion_paired_baseline` = the reading in the champion's own check |
| `normalised_gain` | (champion - baseline) / (1 - baseline) |
| `final_check` | the champion's score on the fresh set, if the scenario has one (its `note` is cut at 400 characters) |
| `per_lineage`, `candidates`, `timeline` | what each lineage and each candidate did |
| `stopped`, `warnings` | empty for a normal end |
| `role_agents` | `unchanged: true` means the role agents were not modified during the run |

The report directory holds `report.html` (run report with a Chinese/English switch, one section per setup, manage, optimize and synthesis step), `report.zh.md` and `report.en.md`, `evolution.html` (evolution map), `evolve-summary.md` and `synthesis-summary.md` (the lineage manager's stage summaries), and `evolution.json` and `report-outline.json` (the data behind the map and the report). The time span in the report runs from the first to the last record in `events.jsonl`; the final check, the map and the report come after it, so the Workflow time is `data.duration_s` of `run_finished`.

To confirm the result is valid, at least:

1. The champion's hidden score is above the baseline by more than `rise_margin`.
2. Rescore outside the Workflow: in the scenario source directory (not HIDDEN), run `verify_cmd` as the launcher printed it in the args (`{PYTHON}` is already replaced there; the args' `python` field is the interpreter in use, `scenario_python` keeps the scenario file's value), with `PYTHONDONTWRITEBYTECODE=1` set as the verifier does, and with `CAND` replaced by `RUN/records/candidates/<champion id>/program`; both printed numbers must equal the Workflow's: the baseline (the first argument, the initial program in the scenario source directory) and the candidate. Do the same with `final_cmd` if there is a fresh set.
3. RUN holds no hidden file: search RUN for files and directories whose name matches an entry of `forbidden` (for example `find RUN -name <entry>`); there must be no match (the launch-time check covers only `work/evaluator` and the program directory). Names, not contents: a word such as `hidden` appears in RUN's texts anyway. Whoever built the scenario may also search RUN for strings of the hidden data, reading them only in a script that prints match counts.
4. Program rules: `RUN/records/events.jsonl` lists every refused registration as an `add_refused` event (id, lineage, reason), whatever the rule: program rules, reading rules, duplicate ids, malformed arguments, a `CHANGE.md` over 2,500 characters (the run report's overview lists them too). The store writes these events itself when it refuses, independent of the proposer; `dev/check_db.sh` tests each kind. `RUN/records/candidates/<id>/journal.jsonl` holds each call's own summary; its `ran` list names the commands the call ran, but not their full output. Every candidate's `meta.json` (init included) has `program_sha`, the digest of its stored program. `RUN/setup/tools/kevo_db.py check-program --program RUN/records/candidates/<id>/program` re-checks a stored candidate (use the copy in `RUN/setup/tools`: it reads the run's `editable` list; the repository copy refuses to run).
5. A candidate that ties on score is not an improvement; a champion less than `rise_margin` above the previous champion of its lineage is not progress (the kit uses the same rule for stagnation). With a noisy evaluator treat such a gap as noise; with a deterministic one state the gap and that it is below `rise_margin`.

## 7. Resume

After an interruption, start the Workflow again with the same packed file and with `args` = the content of `<HIDDEN>/setup/launch_args.json` plus `"resume": true`. Resume rebuilds the state from the version store; a claimed candidate without a verdict becomes invalid and its claim stays used.

## 8. Time and cost reference

For estimates, not averages. Both scenarios evaluate for free and deterministically.

| Scenario | Size | Workflow time | Hidden-check cost |
|---|---|---|---|
| sensor-anomaly | M=8, 2 lineages, synthesis cap 2, 1 run | 28.6 min | $0 |
| delivery-eta | M=8, 2 lineages, synthesis cap 2, 6 runs | 32.1-45.7 min | $0 |

These 7 runs made 57-62 agent calls each. The 6 role agents use `claude-opus-5.5` by default; their model cost is billed by Kiro Crew and this repository has not measured it. The sample scenario has not yet had a full run with real models.

Every candidate takes at least one proposal, one public evaluation and one hidden check. For scenarios whose evaluation costs money, set `eval_budget` in the scenario file.

## 9. Known limitations

- The program is a directory; the scenario declares its editable files (`editable`), and EVOLVE-BLOCK markers limit changes inside an editable file (`SCENARIO.md` section 2.2). The evaluator command, the score field and the scenario's Python are scenario fields. Higher scores must be better, and `normalised_gain` assumes scores of at most 1.
- The hidden set decides which candidates are accepted, so it acts as a validation set and the champion's hidden score is optimistic; only the fresh set (`final_cmd`) is free of that selection.
- After the lineage manager rewrites a direction, the candidate already sent out on that lineage still follows the old one; the new direction takes effect one candidate later.
- The runs above are single runs; run-to-run variation is not known.

## 10. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| launcher prints `exists` | this `run_id` was used before; pick a new one |
| launcher prints `RUN setup failed` / `forbidden files` | `public_files` contains a name listed in `forbidden`, or a public file is missing |
| `workflow_run` refuses the working directory | the run directories are not under `~/workspace(s)` or `~/workplace(s)`; change `paths` in `params.json` |
| launcher prints an error about `program_dir`, `editable`, `score_key`, `eval_cmd` or `Python for the scenario` | a scenario format field breaks its rule: `program_dir` must be a non-empty directory inside the scenario directory; `editable` must match at least one of its files; `eval_cmd` must contain `PROGRAM`; `scenario_python` must be an executable file (`SCENARIO.md` section 5.1) |
| `add` prints `program rules broken: ...` | the candidate changed a frozen file, changed anything outside an EVOLVE-BLOCK (line endings included), removed a marked file or added a file outside `editable`; the proposer must fix its draft; the refusal is logged as `add_refused` |
| `show` / `score` prints `the stored program of <id> changed after it was registered` | a file of a stored candidate was edited after `add`; records are never edited; the `ran` lists in the `journal.jsonl` files show which call ran commands on it |
| `add` prints `CHANGE.md has N characters; at most 2500` | the proposer shortens `CHANGE.md` and registers again (the brief gives a length check); the refusal is logged as `add_refused` |
| launcher prints `manager_hint must be a string of at most 1500 characters` | `manager_hint` is too long or not a string; shorten it to 1,500 characters or less |
| `__pycache__` appears in the scenario directory | the evaluator or the hidden check imports a Python file and writes bytecode; add `-B` to the child process or set `sys.dont_write_bytecode = True` |
