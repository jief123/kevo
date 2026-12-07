# Preparing a scenario

中文版：`SCENARIO.zh.md`

This file is the brief for whoever prepares a new scenario for Kiro Evolve (a person or an agent). A
scenario is two things: a **scenario directory** with the program, its public evaluator, the hidden check and
their data, and a **scenario file** `scenarios/<name>.json` that describes it. A working example of both is in
this repository: `examples/sample-scenario/` and `scenarios/sample.json` (fit a curve to 40 public points; the
hidden check scores 200 other points). Copy it and change it.

The order of work follows the sections of this file:

1. Lay out the scenario directory (section 1).
2. Put the program in it and decide which files may change (section 2).
3. Write the public evaluator (section 3) and the hidden check (section 4).
4. Write the scenario file (section 5).
5. Run the checks (section 6).

## 1. The scenario directory

```
<scenario dir>/
  program/               the program to improve: a directory, any files and languages (section 2)
  evaluator.py           the public evaluator (section 3)
  <public data>          anything the evaluator reads, e.g. data/train.json
  <hidden check>         a script that scores the baseline (normally the initial program) and a candidate on hidden data, e.g. check_hidden.py (section 4)
  <hidden data>          e.g. hidden/test.json
  <fresh check>          optional second hidden set, run once on the final champion (section 4)
```

The names are free; the scenario file says which is which. At launch the kit copies the program directory and
the public files (`public_files`) into the run directory RUN, where the agents work, and the whole scenario
directory into the hidden directory HIDDEN, where only the verifier works. It never changes the scenario
directory itself.

Your scenario files may stay in `scenarios/` (git ignores every file there except `sample.json`) or anywhere
else; the launcher takes a path.

## 2. The program

### 2.1 A directory

Every candidate is a full copy of the program directory (`RUN/records/candidates/<id>/program/`). Proposers
start from a copy of the parent's directory (`kevo_db.py checkout`; `tools/kevo_db.py` is the run's version
store, the tool the agents use to read and write the run's records, see "The tools in `tools/`" in
`README.md`).

- The directory has no size limit; the proposers decide which files to open.
- `__pycache__`, `.git`, `node_modules`, `.ipynb_checkpoints`, `.DS_Store` and `*.pyc` are ignored and not copied.
- A stored program does not change after `add`: the store keeps its digest in `meta.json` (`program_sha`),
  removes caches a later run wrote into it, and refuses `show`, `score`, an accepted verdict and `promote` when
  a file changed.
- No `forbidden` name (section 5) may appear inside it, since it is copied into RUN.

### 2.2 Which files may change

The scenario file declares the editable files (`editable`, section 5). The store checks every candidate
against the initial program when it is registered (`kevo_db.py add`) and refuses one that breaks a rule:

| Rule | Use |
|---|---|
| A file that matches no pattern in `editable` stays byte-identical and may not be removed. | frozen files: runners, configs, fixtures |
| An editable file with `EVOLVE-BLOCK-START` / `EVOLVE-BLOCK-END` lines may change only between the markers: everything outside them, the marker lines included, stays byte-identical (line endings and the final newline count); it may not be removed. A line that contains a marker string counts as a marker. | finer limits inside a file |
| An editable file without markers may change entirely. | |
| A new file is allowed only if it matches `editable`. | |

A marked file looks like this (the sample's `predict.py`):

```python
import math                       # outside the block: stays byte-identical

# EVOLVE-BLOCK-START
def predict(x: float) -> float:   # inside the block: may change
    return 0.5 * x + 0.5
# EVOLVE-BLOCK-END

if __name__ == "__main__":        # outside the block: stays byte-identical
    print([round(predict(x / 2), 3) for x in range(-4, 5)])
```

Every refused `add` (these rules, the reading rules, a `CHANGE.md` over 2,500 characters or malformed
arguments) is logged as an `add_refused` event in `RUN/records/events.jsonl`. EVOLVE-BLOCK regions are also what
the kit compares when it measures how similar two lineages are.

### 2.3 Its interface

The evaluator has to know how to run the program, and you define how: the entry point the evaluator calls (a
function, a script, a command), its inputs and outputs, and how it is run (imported, a child process, stdin and
stdout). Write it in `task` for the proposers and in `eval_desc`.

If you can, put the entry point where proposers cannot change it: in a frozen file (delivery-eta's frozen
`main.py` calls `parse_record` and `estimate`) or outside the EVOLVE-BLOCK. The sample keeps `predict` inside
the block and says "keep the function name predict" in `task`; a renamed function scores 0.

## 3. The public evaluator

### 3.1 What it is for

The evaluator agent runs it once on every candidate (`run_eval.sh <program directory>`, which runs `eval_cmd`)
and records the number in `score_key`. Proposers read that score and the agent's report (`EVAL.md`) to choose
their next change. Acceptance does not use it: the hidden check (section 4) decides. The evaluator agent may
publish improved copies (`e1`, `e2`, ...; ideas come from `evaluator_hint`), and every score names the version
it came from.

### 3.2 What one evaluation does

The sample's `evaluator.py`, line numbers in brackets:

1. Read the public data, found through the evaluator's own location (line 44).
2. Run the program the way the scenario defines (section 2.3), giving it only the inputs. The sample sends the
   x values on stdin to a child process that calls `predict(x)` (lines 15-21, 26-31); the answers stay in the
   evaluator.
3. Check the output: a crash, a time-out, a wrong number of values or a non-finite value scores 0 (lines 32-36).
4. Compare the output with the answers, or check it against the task's constraints, and turn the result into
   one score (lines 37-38: `1 / (1 + RMSE)`).
5. Print one JSON object with the score and diagnostics (lines 45-47).

### 3.3 Requirements

| Rule | Why |
|---|---|
| It takes the program **directory** and prints one JSON object on stdout with a numeric score in `score_key`; higher is better. | the evaluator agent records this number |
| It finds its data through `EVALDIR` or its own file location, never the working directory. | each evaluator version is a copy in its own directory, run from elsewhere |
| It and its data are self-contained: it runs with only the files listed in `public_files`. | only those files are copied into RUN |
| It gives the program the inputs only, never the answers. | the score must come from the program's own work |
| It runs the program with a time limit (the sample: a child process, 10 s); a crash, time-out or invalid output gives a low score (e.g. 0), not an evaluator crash. | the evaluator agent must be able to score every candidate, including one that hangs |
| The same program gets the same score, or the spread is known. | a rise smaller than the spread is not progress: set `rise_margin` and state the spread in `evaluator_hint` |

### 3.4 Recommended

- Put the scoring in one function (the sample's `score(program_dir, items)`) and let the hidden check import it,
  so both run the program and compute the score the same way and differ only in data (`check_hidden.py` line 12).
- Print diagnostics next to the score (the sample: `rmse`, `validity`) and a one-line reason on stderr when the
  program fails; the evaluator agent writes its report from them.
- Use a score that shows partial progress (an error size, a share of items right), not only pass or fail. The
  report's `normalised_gain` assumes the score is at most 1.
- Keep it short and plain: the evaluator agent reads it and edits copies of it.
- If it calls a model (LLM judge or decision model), print the cost of each call, and see `MANUAL.en.md`
  section 3.1 for judge validation, failed calls and keeping candidates from gaming the judge.

## 4. The hidden check

### 4.1 What it is for

The hidden check decides acceptance: a candidate is accepted when its hidden score is at least its lineage
champion's. The verifier runs it in the full copy of the scenario directory in HIDDEN and is the only role that
sees hidden data. It never changes during a run.

### 4.2 Requirements

- One shell command, `verify_cmd` in the scenario file. The word `CAND` is replaced by the absolute path of
  the candidate's program directory; `{PYTHON}` by the scenario's Python. It runs in the copy of the scenario
  directory, so relative paths work.
- It scores **both** the baseline (normally the initial program) and the candidate in the same call and
  prints both numbers, plus whether the candidate ran correctly. Higher is better. Any output format is
  allowed; `verify_desc` tells the verifier how to read it (the sample prints one JSON object).
- It uses other data than the public evaluator, so a program cannot gain by fitting the public data alone.
- It runs the program and computes the score the same way as the public evaluator; only the data differs (the
  sample imports `score()` from `evaluator.py`).
- It reads no file outside the scenario directory and never writes into it. The verifier runs it with
  `PYTHONDONTWRITEBYTECODE=1`; a check that starts its own Python processes should pass `-B` or set
  `sys.dont_write_bytecode`, so nothing is written next to the candidate.
- If it costs money (model calls), it prints the cost; the verifier reports it. A check that calls a model:
  see `MANUAL.en.md` section 3.1.

### 4.3 Fresh check (optional)

`final_cmd` has the same shape on a third data set (with `CAND` for the champion's program directory). It runs
once, on the final champion, so its score took no part in any selection; `final_desc` says how to read it.
Without it a run reports only hidden scores, which took part in acceptance and read optimistic.

## 5. The scenario file `scenarios/<name>.json`

Strings may use `{KIT}` (this repository), `{SCENARIOS}` (`paths.scenarios_root` in `params.json`) and `{PYTHON}`;
the launcher replaces them. Fields other agents read go to RUN, so none of them may contain hidden data,
hidden answers or values taken from hidden data. The launcher checks the fields of 5.1 before it creates any
directory.

### 5.1 Where things are

| Field | Required | Content |
|---|---|---|
| `scenario_dir` | yes | path of the scenario directory |
| `program_dir` | no, default `program` | the initial program directory, relative to the scenario directory (not the scenario directory itself) |
| `editable` | yes | glob patterns of the files that may change, as paths relative to `program_dir` (e.g. `["predict.py"]`, `["src/*.py", "prompts/*.txt"]`; `*` also matches `/`); at least one existing file must match (section 2.2) |
| `public_files` | yes | space-separated paths (files or directories) copied into RUN for the evaluator: the evaluator and its data (the program directory is copied separately; list files of it only if the evaluator needs them) |
| `forbidden` | yes | space-separated file or directory names (glob patterns allowed) that must never appear in RUN (hidden check, hidden data, data generators); they are matched against names, not file contents; setup fails if one is found among the copied public files (`work/evaluator`) or in the program directory; RUN is not scanned again later, so check it after the run (`MANUAL.en.md` section 6) |
| `eval_cmd` | no, default `{PYTHON} EVALDIR/evaluator.py PROGRAM` | the public evaluator command; `EVALDIR` = the directory of the evaluator version in use, `PROGRAM` = the candidate's program directory (required in the command) |
| `score_key` | no, default `combined_score` | the field of the evaluator's JSON output that holds the score |
| `scenario_python` | no, default `paths.python` of `params.json` | the scenario's own interpreter (for packages the kit's `.venv` lacks); `{PYTHON}` in this scenario file and the default `eval_cmd` use it, the kit's tools do not |
| `verify_cmd` | yes | the hidden check command, with `CAND` (section 4.2) |
| `final_cmd` | no | the fresh check command (section 4.3) |
| `env_exports` / `verify_env` | no | `export A=b && export C=d` for the public evaluator / the hidden check (e.g. region and model id) |

### 5.2 What the agents read

| Field | Required | Read by | Content |
|---|---|---|---|
| `task` | yes | proposers, evaluator agent, manager | what to change; the program's rules (allowed modules, time limit; the editable files and EVOLVE-BLOCK rule need not be repeated, every proposer brief prints them); what each program file does; how the evaluator runs the program (section 2.3); how the score is defined; the initial score; and that the evaluator agent runs evaluations, not the proposer |
| `eval_desc` | yes | evaluator agent, manager | what the evaluator prints and what each public file is |
| `evaluator_hint` | yes | evaluator agent | ideas for its own evaluator changes (it may improve the public evaluator, never the hidden check) |
| `verify_desc` | yes | verifier | how to read the hidden check's output: which number is `baseline_hidden`, which is `cand_hidden`, when `cand_ok` is false, how long it takes |
| `final_desc` | with `final_cmd` | verifier | how to read the fresh check's output |
| `proposer_guidance` | no | proposers | scenario knowledge: known good directions, main risks |
| `manager_hint` | no | manager | scenario knowledge, at most 1,500 characters; added to its PLAN, DECISION and SYNTHESIS calls only (`MANUAL.en.md` section 4) |

### 5.3 Run control

| Field | Required | Content |
|---|---|---|
| `rise_margin` | no, default 0 | the hidden-score rise that counts as progress (e.g. the value of one test item) |
| `eval_budget` | no | one sentence: spend limit for public evaluations and the cost of one evaluation |
| `free_check` | no | a free deterministic pre-check proposers may run (`EVAL0` = first evaluator's `run_eval.sh`, `CAND` = their draft); only if a crashing program must never reach the evaluator |
| `kit_tools` | no | a directory of modified kit tools to use instead of `paths.kit_tools` (for kit development only) |

### 5.4 `_note` (for people)

`_note` is optional free text for people who read the scenario file; the launcher ignores it and no agent
sees it. Write in it: why the score stands for what you want (a logical argument, or history showing offline
and real results rank the same way); for a model judge, its agreement with human labels and the threshold
chosen (`MANUAL.en.md` section 3.1); which optional texts you passed to the agents and why, and the launch
options used (`MANUAL.en.md` section 4.1).

Run sizes (`candidates`, `lineages`, ...) are not in the scenario file: they come from `params.json`
`defaults`, a preset (`--preset`), or launcher options.

## 6. Checks before handing over

Run these from the repository root (replace the names); all must succeed.

```
K=$(pwd); P=$K/.venv/bin/python; S=$K/examples/sample-scenario
$P $S/evaluator.py $S/program                   # one JSON line with combined_score
(cd /tmp && $P $S/evaluator.py $S/program)      # same result from another directory
(cd $S && $P check_hidden.py program program)   # baseline = candidate
# a program that crashes must score 0 in both, without a traceback from the evaluator itself
# launch a test run (setup only; nothing is submitted) and check the editable rules:
$P tools/kevo_launch.py scenarios/<name>.json <test_run_id> > /dev/null   # setup ok
DB="$P ~/workspace/kiro-evolve-work/<test_run_id>/setup/tools/kevo_db.py"; D=$K/.tmp/rule-test/program
$DB checkout --id init --to $D && $DB check-program --program $D               # unchanged copy: ok true
# change a frozen file, or code outside an EVOLVE-BLOCK, in $D: check-program must print ok false
# then remove $D and the three <test_run_id> directories
```

Also check by hand: no `forbidden` name is listed in `public_files`; `task` and `eval_desc` name no hidden
file or value; the initial score in `task` matches what the evaluator prints. The commands above are for the
default format; with your own `eval_cmd`, run it the same way with `EVALDIR` and `PROGRAM` filled in.
