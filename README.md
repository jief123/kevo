# Kiro Evolve

中文版：`README.zh.md`

Kiro Evolve is a Kiro Crew Workflow in which a team of AI agents improves a program step by step. You
bring a program and a way to score it; the Workflow tries many changes, measures each one, keeps the
ones that hold up on data the agents never see, and hands back the best program with a record of
every attempt.

## Why this workflow exists

Often, how well a program or an algorithm runs can be measured precisely. When it can, improving it
is trial and error: change something, measure, keep it or throw it away, repeat. An AI coding
agent can do the changes, and you can let one agent loop on its own. Three things tend to go wrong
when it does:

- **It fits the test.** The agent sees the data and the score it is pushing up, so it can learn the
  test data instead of the task. The score rises; the program does not get better on new data.
- **It stays on one idea.** One agent usually refines its first approach and rarely tries a different
  one in parallel.
- **Nobody can tell later what happened.** Which changes were tried, why, and which helped is lost in
  one long conversation.

**Evolutionary program search** is a known answer to this. Google DeepMind's
[AlphaEvolve](https://deepmind.google/discover/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/)
and its open-source counterpart [OpenEvolve](https://github.com/algorithmicsuperintelligence/openevolve)
keep a pool of programs, let a language model write changed versions of good ones, score every
version with an evaluator, and keep the better ones. OpenEvolve splits the pool into "islands" that
evolve separately, so several different ideas survive side by side. You do not need to know either project
to use this kit.

Kiro Evolve applies the same idea with Kiro Crew agents and adds three guards:

- **A hidden check decides.** Agents improve the program against a public evaluator, but a candidate is
  kept only if it holds up on hidden data that no working agent can read. The decision is made by fixed
  Workflow code, not by an agent.
- **Separate lineages.** Several independent lines of work (lineages, the counterpart of islands) run
  at once, each with its own direction. At the end, one more lineage combines what the others found.
- **Everything is recorded.** Each candidate comes with a `CHANGE.md` (why, what, how), its scores and
  its verdict; a report and an evolution map show the whole run.

## Where it fits

It fits when how well a program or an algorithm runs can be measured precisely on data you already
have. One measurement finishes in minutes, at an acceptable cost, and it can show that a change got
part of the way there. Typical programs are a rule or a heuristic, a parser, code that estimates or
implements a small model, and scheduling or packing logic. A prompt works the same way when its
output can be checked automatically. An evaluator may also call a model to score; `MANUAL.en.md`
section 3.1 covers it, and reads best after `SCENARIO.md`.

It does not fit problems that only people can judge, problems whose result is known only after a
change goes live, problems where one evaluation takes hours or costs a lot, or problems a first
attempt already solves fully. A problem that shows its result only after going live often contains a
part whose behavior can be measured precisely; that part can go to the kit. The manual's first
section, "Where the kit fits", gives the details.

## What you need to prepare

| Item | What it is |
|---|---|
| Program | a directory with the starting program; you declare which files agents may change (`editable`) |
| Public evaluator | a command that scores a program on public data and prints a JSON score, higher is better |
| Hidden check | a command that scores a candidate and the starting program on hidden data kept apart from the public data |
| Fresh set (optional) | a second hidden set, used once on the final champion for an unbiased score |
| Scenario file | `scenarios/<name>.json`: where the above are, the task text for the agents, the run size |
| Environment | Kiro Crew with Workflow support, Python 3.12, [uv](https://docs.astral.sh/uv/) |

`SCENARIO.md` describes each item; `examples/sample-scenario` is a complete small example (curve
fitting) you can run as it is.

## How it works

```mermaid
flowchart LR
    M[Lineage manager] -- direction --> P[Proposer]
    P -- candidate program --> E[Evaluator<br/>public evaluator]
    E -- public score --> V[Verifier<br/>hidden check]
    V -- hidden score --> W{{Workflow code<br/>accept rule}}
    W -- accept / reject<br/>hidden ranking only --> M
    W --> R[Recorder<br/>version store]
    R -. after the run .-> T[Reporter<br/>report]
```

| Role | What it does | What it can see |
|---|---|---|
| Proposer | copies the parent program, changes the files the scenario marks editable, writes `CHANGE.md` (why, what, how) | the run directory (RUN) |
| Evaluator | scores each candidate with a frozen version of the public evaluator; from time to time publishes an improved evaluator version when past verdicts support it | RUN |
| Verifier | runs the scenario's original hidden check on the candidate | the hidden directory (HIDDEN) |
| Recorder | writes every verdict and accepted program into the version store | RUN |
| Lineage manager | plans the lineages (independent lines of work, each with its own direction), then keeps, opens, closes or redirects them | RUN, plus the order of the lineage champions on the hidden check, never their scores |
| Reporter | after the run, writes a Chinese and English report of every stage | RUN, HIDDEN, the report directory |

A candidate is accepted by fixed Workflow code, not by an agent: its hidden score must be at least that
of its lineage's champion. Agents that work in RUN only ever learn accept or reject. A run has three
stages:

1. **Regular stage**: each open lineage works on one candidate at a time and takes the next one as soon
   as it is free, until M candidates are used.
2. **Synthesis stage**: one more lineage starts from the best champion. Its proposers must read the
   champion of every other lineage, so they can combine what the lineages found separately. The
   manager chooses the batch sizes, up to a set limit.
3. **Final phase**: the champion is checked once on a fresh set (if the scenario has one), and the
   evolution map and the report are written.

Each proposal comes with a mode, such as fixing the parent's weakness (refine), trying a different approach
(bold) or borrowing an idea from a rejected attempt of the lineage (recombine). The Workflow picks it from
how many times the lineage has stalled; see `MANUAL.en.md` section 2.1.

Each role is a Kiro Crew agent built before the run with only its own prompt and tools. The code
enforces the record rules: append-only events, unique ids, editable-file rules, frozen evaluator
versions per score.

## Results

Two scenarios built for testing the kit (their directories are not in this repository):

| Scenario | Program | Runs | Hidden score, initial -> champion | Workflow time per run |
|---|---|---|---|---|
| delivery-eta | four files that parse free-text delivery records and estimate delivery minutes; two files editable | 6 | 0.3848 -> 0.9701-0.9842 | 32.1-45.7 min |
| sensor-anomaly | rules that flag anomalies in sensor series | 1 | 0.4402 -> 0.9936 | 28.6 min |

All runs used M=8 regular candidates, 2 lineages and at most 2 synthesis candidates; both evaluators
are free and deterministic. Each champion was rescored outside the Workflow with the scenario's
original check and gave the same numbers. Hidden scores take part in acceptance, so they read high;
the fresh-set score of the last delivery-eta run was 0.985.

### What a run looks like

The screenshots below are from the last delivery-eta run (`deta-v720-r5`). The user sends one message
in a Kiro Crew session; the session starts the Workflow and, about 46 minutes later, hands back the
champion, the result of each check, and the evolution map and report below.

**While it runs** (the Kiro Crew Workflow page, Chinese UI): each row is one agent call, in the order it
started, with its duration on the right. A candidate goes through propose, score (public evaluation),
verify (hidden check) and record; manage is a lineage manager decision. Two lineages run at once, so the
calls of c1a and c1b interleave. A proposal usually takes minutes; scoring, verifying and recording take
tens of seconds each.

![Workflow running](docs/images/workflow-run.png)

**Evolution map** (`evolution.html`): one column per lineage, one card per candidate with its mode,
hidden score, public score and what it changed. This run opened L1 (parser) and L2 (estimator); after the
first batch the manager opened L3 from c1b to replace L1, and closed L1 at its next decision. Four refine candidates in L2 raised the hidden
score from 0.9491 to 0.9842. Both candidates of the synthesis lineage S tied with the champion.

![Evolution map](docs/images/evolution-map.png)

**Run report** (`report.html`, Chinese and English): the overview names the champion, where the gain came
from and which work did not help; below it, every stage of the run with its time and outcome.

![Run report](docs/images/report-en.png)

## Where things are

| You want to see | Where |
|---|---|
| The agents' prompts | `agents/kevo-*.json`, field `prompt` (one file per role). The per-call assignment each agent receives (paths, reading list, exact store commands) is assembled by `tools/kevo_db.py brief` |
| The Workflow itself | `template/kiro_evolve_v7.py` (commented source); `template/kiro_evolve_v7.packed.py` is the same code packed for submission |
| A complete scenario to try | `examples/sample-scenario` (curve fitting: program, public points, hidden points, evaluator, hidden check) and its scenario file `scenarios/sample.json` |
| Run sizes and directories | `params.json` |
| The launcher, version store, ledger, map and report tools | `tools/`, see the next subsection |
| Tests of the kit (mock Workflow, version store) | `dev/` |
| An answer-equivalence judge for QA evaluators | `examples/decider-judge` (optional, uses a local Strands Decider) |
| What a run produced | outside the repository: `~/workspace/kiro-evolve-work/<run_id>` (RUN), `~/workspace/kiro-evolve-verify/<run_id>` (HIDDEN), `~/workspace/kiro-evolve-reports/<run_id>` (`report.html`, `evolution.html`) |

### The tools in `tools/`

Agents do not edit the run's records directly or judge the rules themselves; they call these command-line
tools. Every command prints JSON and refuses anything that breaks a rule. The launcher copies the tools a run
needs into RUN and HIDDEN (`RUN/setup/tools/`, `HIDDEN/setup/tools/`), and the agents run those copies. A
scenario author never changes them.

| Tool | Who uses it, and when | What it does |
|---|---|---|
| `kevo_launch.py` | you or a Kiro Crew session, before the Workflow is submitted | reads the scenario file, checks its fields, creates RUN and HIDDEN, prints the arguments for `workflow_run` |
| `kevo_db.py` | the agents in RUN, during the whole run | the version store, the only way anything is written into RUN's records: registers candidates (`add`, which also checks the editable files and EVOLVE-BLOCK rules, see `SCENARIO.md` section 2.2), prints the store's summary (`digest`, without hidden scores), copies a program out (`checkout`), records scores (`score`) and verdicts (`verdict`, `promote`), opens and closes lineages (`lineage`), publishes evaluator versions (`snapshot`), and writes each call's assignment (`brief`) |
| `kevo_ledger.py` | the verifier, during the whole run | writes hidden scores into the ledger in HIDDEN; RUN only records accepted or rejected |
| `kevo_graph.py` | the verifier, at the end | draws the evolution map `evolution.html` |
| `kevo_report.py` | the reporter, at the end | builds the report outline and `report.html` |
| `kevo_pack.py`, `kevo_validate.py` | only when changing the kit itself | pack the Workflow template and check the packed file with Kiro Crew's validator |

## Quick start

Requirements: Kiro Crew with Workflow support (`workflow_run`), Python 3.12 and
[uv](https://docs.astral.sh/uv/).

Open a Kiro Crew session in the repository root and send:

```
Read KIRO_CREW.md and follow it.
```

The session installs the Python environment if needed, runs the sample scenario, rescores the champion
and reports the result with the path of `report.html`. `KIRO_CREW.md` lists every step it takes.

To run your own problem, write a scenario directory and a scenario file as `SCENARIO.md` describes (中文 `SCENARIO.zh.md`), and
name the scenario file in the message (for example `Read KIRO_CREW.md and follow it for
scenarios/<name>.json.`). The kit's code and template stay the same for every scenario. To launch
without an agent, see `MANUAL.en.md` section 4.

## Documentation

| File | For | Content |
|---|---|---|
| `MANUAL.en.md` / `MANUAL.zh.md` | people using the kit | where it fits, preparing a scenario, evaluators that call a model, launching, results and validity checks, known limits |
| `SCENARIO.md` / `SCENARIO.zh.md` | whoever prepares a scenario | scenario directory layout, evaluator and hidden-check interfaces, every scenario-file field |
| `KIRO_CREW.md` | the Kiro Crew session that runs the kit | the steps of a run, what it decides, how to launch, the rules it must follow |
| `CONTRACT.md` | kit developers | roles, run flow, required reading, record layout, result fields |
| `VERSION.md` | everyone | what the current version provides |

The manual, this README and the scenario brief have Chinese versions; the other files are in English only.

## Requirements and limits

- Kiro Crew runs Workflow agents only in directories under `~/workspace(s)` or `~/workplace(s)`, so the
  run directories default to `~/workspace`.
- A Workflow runs at most 4 agent calls at once, so a run has at most 4 lineages open.
- The score must be higher-is-better; `normalised_gain` in the result assumes scores of at most 1.
- Every candidate costs one proposal, one public evaluation and one hidden check. When evaluations cost
  money, set `eval_budget` in the scenario file.
- All 6 role agents call a model (`claude-opus-5.5` by default), billed by Kiro Crew. The 7 runs under
  "Results" (M=8) made 57-62 agent calls each; this repository has not measured that model cost. The
  sample scenario has not yet had a full run with real models, so it has no timing data.
- The hidden set takes part in acceptance, so the champion's hidden score is optimistic. Only the fresh
  set (`final_cmd`) is untouched by selection.
