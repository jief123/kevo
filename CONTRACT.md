# Kiro Evolve V7 contract

Fixed for every scenario. The builder writes the scenario file and chooses the run sizes (KIRO_CREW.md);
it changes neither this file, nor the template, nor the tools.
Markers such as **(V7)** or **(v7.9)** name the kit version that introduced a rule.

## 1. Roles

| Role | Agent definition | cwd | May read | May write |
|---|---|---|---|---|
| proposer | `kevo-proposer` | `RUN/work/proposer` | regular modes: its own lineage's candidates, `init`, `RUN/records/lineages`, `RUN/records/decisions`, the evaluator's `notes.md`, public files; synthesis mode: all of `RUN/records/candidates` | `RUN/work/proposer/<own id>/`; registers through `kevo_db.py add` |
| evaluator, SCORE call | `kevo-evaluator` | `RUN/work/evaluator` | everything under `RUN` | draft reports in its working directory; `kevo_db.py score` with the frozen version its brief names |
| evaluator, OPTIMIZE call | `kevo-evaluator` | `RUN/work/evaluator` | everything under `RUN` | the working copy and `notes.md`; `kevo_db.py snapshot/score/draft-reset` |
| verifier | `kevo-verifier` | `HIDDEN/scenario` | `HIDDEN/**`, `meta.json` and the program directory of the candidate it checks; in the final phase `RUN/records` through `kevo_graph.py` | `HIDDEN/records` through `kevo_ledger.py`; the run's report directory through `kevo_graph.py` |
| reporter (v7.14) | `kevo-reporter` | `HIDDEN/work/reporter` | everything under `RUN`, `HIDDEN/records`, the run's report directory; called once, after the map | `report.zh.md`, `report.en.md` in the run's report directory; `report.html` through `kevo_report.py render`; its journal through `kevo_ledger.py` |
| recorder | `kevo-recorder` | `RUN/work/recorder` | everything under `RUN` | `RUN/records` through `kevo_db.py` only |
| lineage manager | `kevo-manager` | `RUN/work/manager` | everything under `RUN` | its working directory only; its decisions are applied by the recorder |

Only the verifier and, after the run has ended, the reporter ever see HIDDEN or a hidden score. The Workflow script holds control flow, the
claim counter, the bounds on lineage decisions, the acceptance rule and the hidden scores (in
memory). It gives the lineage manager the **hidden ranking** of the open lineage champions (order
only), and, marked PRIVATE (for its decision and its JSON reason only, never in a note), which
acceptances were ties and how many candidates each lineage has finished since its hidden score rose
by more than the scenario's `rise_margin`. It gives the evaluator's OPTIMIZE call the **Pearson
correlation** between public and hidden scores under the newest version with 3 or more pairs. All
other agents see accept/reject only.

Isolation is by instruction, directory layout and **(v7.4) role agents**: no RUN agent is given the
HIDDEN path, the scenario source path (the launcher builds RUN) or the verify command, and nothing under
RUN holds them. The launcher builds each role's agent before the run, as a workspace agent in the role's
working directory (`<cwd>/.kiro/agents/<name>.json`, read-only): every call runs with that role's prompt
and tool list and no MCP servers. Their sha256 manifest is kept outside RUN and checked by the verifier in
the final phase (`role_agents.unchanged`). `--role-files` runs have no tool limits and must say why.
**(v7.6) Sessions:** a caller that never runs two calls at once keeps one named session for the run (each
lineage's proposer and scorer, the manager, the optimizer, each synthesis slot); verifier and recorder calls
get a fresh session each. **(v7.5)** After the synthesis stage the manager writes the stage summary
(`RUN/records/reports/synthesis-summary.md`). **(v7.8)** When the regular stage ends (all M candidates
judged, before lineage S opens) the manager writes the regular stage summary
(`RUN/records/reports/evolve-summary.md`: per lineage its direction, each candidate's change, verdict and
public evidence, how the lineage ended; across lineages what held up and what is left for synthesis). It is
written with verdicts, public scores and the hidden ranking order only, and is skipped after a stop.
**(v7.9) Effort:** each call asks for the reasoning effort the STRATEGY table `CALL_EFFORT` gives for its
label's first word, else for its role agent; a call in neither runs at the agent's default. Launch arg
`call_effort: false` turns the table off. **(v7.3) Journal:** every call except the recorder's writes its own summary (`summary`, `read`, `ran`,
`evidence`, `decision`, `unverified`) through `kevo_db.py journal` into the `journal.jsonl` of its object (v7.7), or the
verifier to `HIDDEN/records/journal.jsonl`.

## 2. Run flow (V7: asynchronous lineages)

Parameters fixed before the run: `candidates` (M, regular candidates in total), `max_lineages`,
`synthesis` (on/off), `synthesis_max` (S_max), `eval_evidence` (N), `rise_margin`.

0. **Plan.** After setup the lineage manager opens 1..`max_lineages` lineages from `init`, each with
   a direction; note `manager/d0.md`. The recorder applies it.
1. **Workers.** One worker per open lineage runs concurrently. A worker claims the next regular
   candidate only when its lineage has none in flight and fewer than M have been claimed (first
   come, first served; the claim and its check happen with no await in between, so M is never
   exceeded). **(v7.2)** The id is `c<k><slot>`, k = this lineage's k-th claim (each lineage counts
   its own candidates); the global claim number n is stored as the candidate's round. A worker stops when M is used up, its lineage is
   closed, or the run stopped.
2. **One candidate** (in the worker): propose (required reading, section 3; `CHANGE.md` starts with
   `Read:`, then **(v7.15)** sections Why, What, How, Not checked; **(v7.13)** it does not test the program; it may run `free_check` only
   if the scenario defines one, never the evaluator) -> SCORE call (frozen
   version eK named by the brief, one score) -> verify (the scenario's original hidden check) ->
   accept -> record.
3. **Accept** (Workflow code, unchangeable): accepted when the check reported the candidate valid
   and its hidden score is at least the hidden score of its lineage champion. Within one lineage the
   order is the claim order (one candidate in flight per lineage).
4. **Record.** One recorder call per candidate: `list --round <n>` (the id must appear), `verdict`
   (`--if-exists` when the candidate never got a score), `promote` if accepted, `list`; the script
   stops the run if the store's champion of that lineage differs from its memory, and on a failed
   call its memory follows the store. The first hidden check's baseline is the run's reference;
   its candidate id (never the number) is recorded with `baseline-ref`.
5. **Evaluator optimization (V7).** After a worker records a verdict, if N new accepted/rejected
   verdicts have come in since the last OPTIMIZE call, none is running and claims remain, an
   OPTIMIZE call starts concurrently. It edits the `RUN/work/evaluator` working copy, checks the change on
   past verdicts and either publishes (`snapshot` creates eN+1; it re-scores the open lineage
   champions under eN+1) or restores the working copy (`draft-reset`). SCORE calls that started
   before a publish keep their version. No optimization after M is claimed.
6. **Lineage management (V7: by verdict count).** After L new verdicts (L = open lineages) since the
   last decision, if no decision is running and claims remain, a DECISION call starts concurrently.
   The manager is shown only verdicts the store holds. It writes `manager/d<n>.md` and returns keep,
   open, close or replace plus direction rewrites. The script enforces: at most `max_lineages`
   open; at most one structural change per decision; a new lineage starts from `init` or a lineage
   champion; the last open lineage cannot be closed; no open or replace once M is claimed. A refused
   action becomes keep and is reported. The recorder applies `open` first; a closed lineage claims
   nothing more, finishes its in-flight candidate, and is then recorded closed (by its worker, or by
   the manager if the worker already left). A new lineage gets its own worker. Closed lineages keep
   their champion, which still competes for the final best.
7. **Synthesis stage (V7).** When every worker has stopped and `synthesis` is on, the recorder opens
   lineage `S` (`--kind synthesis`) from the best normal champion. Then repeatedly: a SYNTHESIS call
   writes `manager/d<n>.md` (the brief synthesis proposers read first) and returns a batch size b
   (0 ends the stage; capped by the S_max not yet used); b candidates `s<j>` run steps 2-3
   concurrently, are judged in id order against S's champion and recorded in one call. Synthesis
   candidates do not count in M.
8. **Final.** The global best is the highest-scoring champion over all lineages (S included; on
   equal scores the earliest lineage in opening order wins, so S never replaces a champion it only
   ties). If the scenario defines `final_cmd`, the verifier runs it once on the global best. Then
   the verifier draws the evolution map with `kevo_graph.py` into `<reports_parent>/<run_id>/evolution.html`
   (and `.json`); the map is drawn even when the run stopped. **(v7.14)** Last, the reporter writes the
   run report: `kevo_report.py outline` lists the sections in workflow order (overview, setup, plan d0,
   regular candidate segments (v7.16: a candidate belongs to the segment of the last
   decision recorded before its brief; within a segment by lineage, then number), each manage d<n> and
   optimize o<n> call (optimize does not cut segments), evolve summary, each synthesis
   decision and batch, synthesis summary, final) with their facts and files; the reporter writes
   `report.zh.md` and `report.en.md` with exactly those sections, each decision in it (every candidate in its own
   subsection, every manage and optimize call) written as Why, What, How and Result (v7.15); `kevo_report.py render` checks both files and writes `report.html` (language switch,
   section navigation, the evolution map). Also after a stop; `report: false` in the args skips it.

## 3. Required reading

The Workflow prompt of a proposer names its id, lineage, mode (with the STRATEGY mode text) and
inspiration, and tells it to run `kevo_db.py brief proposer ...`; the store prints the assignment:
parent, numbered reading list, task, free check (if any), registration command. **(V7)** That `brief` event
is also the claim record: resume counts claims from it.

**(v7.12) Incremental briefs.** The script passes `--session prop-<L>` (the lineage's proposer
session; `prop-S<i>` for synthesis slot i) and `--fresh` on the first call of that session in the
current workflow invocation (a new session or the first call after a resume). The `brief` event
records the session and the files the brief listed. On a later call the store splits the reading list
into items whose files are new or changed (modification time after the brief that last listed them)
and items read in this session and unchanged; commands (`digest`) are always listed as new; the
program and CHANGE.md the session registered itself count as unchanged. The `--read` rule is
unchanged: ids read anywhere in the session count.

| Mode | The proposer reads | `--read` rule enforced by the store |
|---|---|---|
| start, refine, explore, bold, recombine | parent's `program/` / `CHANGE.md` / `EVAL.md`; `digest --lineage <own>`; up to 3 recent rejected attempts of its lineage; the inspiration (recombine); the latest decision note; `eval/notes.md` | parent included; only ids of its own lineage (members and its champion history) and `init` |
| synthesis | `digest` of all lineages; every lineage champion; rejected attempts across lineages; every decision note; `eval/notes.md` | parent included; must include the current champion of every non-synthesis lineage |

## 4. File checks instead of tests

Every step starts by reading what the step before it must have produced; a missing or malformed
file makes the step report `inputs_ok: false` (candidate invalid, or the run stops for the
recorder). SCORE call: `kevo_db.py show --id`; verifier: `meta.json` with a score; recorder:
`kevo_db.py list --round <n>`; manager: `digest` and its own note (`test -s`); proposer: its lineage
file and parent; resume: `kevo_db.py resume` and `kevo_ledger.py dump`.

## 5. Directory structure

**(v7.7)** One rule for every tree: `setup/` is what the launcher prepared, `records/` is official and is
written only through the tools (grouped by object: everything about one candidate is in its directory),
`work/<role>/` is an agent's own working directory and holds drafts only.

```
RUN/
  setup/scenario.json       public scenario text and run parameters (launcher)
  setup/tools/kevo_db.py    the store (copied at setup)
  records/events.jsonl      append-only event log (add, score, verdict, promote, evaluator_version,
                            evaluator_draft_reset, lineage_open, lineage_close, lineage_direct, decision,
                            decision_missing, brief, baseline_ref, journal, stage_summary, add_refused)
  records/candidates/<id>/  program/ (the program directory; its digest is meta.program_sha and it never
                            changes after add), CHANGE.md, EVAL.md, meta.json (meta.round = claim number),
                            journal.jsonl (the candidate's propose and score call records)
  records/lineages/<L>.json kind, status, opened from, closed reason, directions, champions
  records/decisions/        d<n>.md (manager notes; d0 = plan; synthesis briefs included), journal.jsonl
  records/evaluator/        versions/eN/ (published, frozen), journal.jsonl (optimize calls), spend.jsonl
  records/reports/          evolve-summary.md (regular stage), synthesis-summary.md
  records/journal.jsonl     call records whose candidate never registered
  work/proposer/<id>/       proposer drafts          work/evaluator/   working copy, notes.md, draft reports
  work/manager/             draft notes, notes.md    work/recorder/    (empty: the recorder only runs commands)
HIDDEN/
  setup/                    launch_args.json, agents.sha256, tools/kevo_ledger.py, tools/kevo_graph.py,
                            tools/kevo_report.py
  scenario/                 full scenario incl. hidden data; the verifier's working directory
  records/                  ledger.jsonl (hidden scores), journal.jsonl (verifier and reporter call records)
  work/reporter/            the reporter's working directory (its agent spec and journal drafts)
<reports_parent>/<run_id>/  what the person reads: report.html (v7.14), report.zh.md, report.en.md,
                            report-outline.json, evolution.html, evolution.json, evolve-summary.md,
                            synthesis-summary.md
                            (outside RUN: it holds hidden scores)
```

Each role's agent spec is `<its working directory>/.kiro/agents/<name>.json`.

Nothing under RUN may name HIDDEN, the hidden check command or a hidden score. Candidate ids:
`c<k><slot>` for regular candidates (k counts the lineage's own claims; resume continues from the
highest k in `brief`/`add` events, `lineage_seq`), `s<j>` for synthesis; never reused. Lineage names
`L1, L2, ...` in opening order, `S` for synthesis; never reused.

## 6. Version notes

Every decision record answers Why, What and How (v7.15). Candidates: `CHANGE.md` (Read; Why: the parent weakness targeted and its evidence; What: the change; How: the mechanism and the metric expected to move; Not checked). Decision notes `d<n>.md`: Why, What, How, then lessons and directions. Optimize calls append Why, What, How to `notes.md`. Journal `decision` fields state the decision and its reason. Evaluator versions:
`records/evaluator/versions/eN/CHANGE.md` (what changed, why, the check on past verdicts). Lineage decisions:
`records/decisions/d<n>.md` and the lineage file's direction history. Scores of different
evaluator versions are not compared directly.

## 7. Resume (V7)

The version store is the only source; asynchronous calls are not replayed. `resume --finalize` marks
candidates without a verdict invalid and promotes an accepted candidate whose promote was cut off.
The script rebuilds the claim counter (highest claim number in `brief`/`add` events), the synthesis
count, the decision number, each lineage's finished candidates and its last strict hidden rise, and
the baseline (`baseline_ref`, else the first ledger entry). Running OPTIMIZE or DECISION calls are
treated as not having happened.

## 8. Returned summary

`run_root`, `stopped`, `candidates_budget` (M), `claimed`, `synthesis_used`, `candidates` (id,
claim, lineage, mode, parent, inspiration, read, eval_score, version, cand_hidden, status, tie, why,
change), `per_lineage` (candidates, accepted, ties, rejected per lineage), `lineages`,
`lineage_decisions` (decision, action, after_claims, close, open, directions, refused, reason,
`failed`; plan and synthesis decisions included), `evaluator_optimizations` (call, after_verdicts,
published, version, note), `pre_synthesis`, `synthesis` (batches, candidates, accepted, champion,
hidden_delta), `final_champion`, `baseline_hidden`, `baseline_from`, `final_champion_hidden`,
`normalised_gain`, `champion_paired_baseline`, `normalised_gain_paired`, `baseline_readings`
[count, mean, min, max], `final_check`, `evolution_map` (path in the report directory), `evolve_summary`
(`records/reports/evolve-summary.md`, or null), `timeline` (claim, id,
lineage, mode, status in recording order), `eval_vs_hidden_correlation`, `correlation_by_version`,
`hidden_cost_usd_reported`, `warnings`, `resumed`, `template_version`, `evaluator_versions`.
