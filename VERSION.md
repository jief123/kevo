# Kiro Evolve versions

## v7.20 (2026-12-04)

First version of this repository.

- **Template**: one Workflow script, `template/kiro_evolve_v7.py`; every run submits its packed copy
  `template/kiro_evolve_v7.packed.py` unchanged. Lineages run asynchronously: each open lineage has at most one
  candidate in flight and claims the next of M regular candidates when it is free. A synthesis stage (optional,
  at most `synthesis_max` candidates) combines lineage champions. The evaluator agent may publish new public
  evaluator versions after `eval_evidence` new verdicts; the hidden check never changes.
- **Roles**: proposer, evaluator, verifier, recorder, lineage manager, reporter (`agents/kevo-*.json`); the
  launcher installs each as a workspace agent in its own working directory and records a sha256 manifest.
- **Scenario format** (`SCENARIO.md`): the program is a directory (`program_dir`); `editable` declares the files
  that may change, and EVOLVE-BLOCK markers limit changes inside an editable file. `eval_cmd`, `score_key` and
  `scenario_python` set the public evaluator command, the score field and the scenario's interpreter. Optional
  texts for the agents: `evaluator_hint`, `proposer_guidance`, `manager_hint`.
- **Version store** (`tools/kevo_db.py`): append-only event log; every candidate's program, `CHANGE.md` (at most
  2,500 characters), `EVAL.md` and call records. `add` refuses a program that breaks the editable rules and logs
  every refusal as `add_refused`. A stored program keeps its digest (`program_sha`), stays free of caches and is
  never changed after `add`. `checkout` and `check-program` copy and check programs.
- **Hidden scores** reach only the verifier's ledger in HIDDEN and the report directory; RUN never holds them.
- **Results**: the Workflow result (champion, baseline, fresh check, per-lineage history), an evolution map and a
  bilingual run report (`report.html`) with one section per setup, manage, optimize and synthesis step.
- **Tests**: `dev/mock_v7.py` and `dev/repeat_mock.sh` (the template against the real store with concurrent,
  randomly delayed fake agents, two scenario formats), `dev/check_db.sh` (store rules).
