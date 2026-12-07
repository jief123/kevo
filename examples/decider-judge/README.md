# Answer-equivalence judge with Strands Decider

A helper for scenarios whose evaluator or hidden check must decide whether an answer means the same as
the reference answer (QA: `NYC` against `New York City`). It is not a scenario and the kit does not
call it; a scenario's `evaluator.py` or hidden check imports it. Background and risks: `MANUAL.en.md`
section 3.1.

[Strands Decider](https://github.com/strands-labs/strands-decider) is an open-source decision model: it
reads a state and a typed question and returns a probability over the allowed answers in one forward
pass, without generating text. The default here is `strands-decider-2B-qwen3.5-v1-2610`
(`Qwen/Qwen3.5-2B-Base` with a LoRA adapter and a pointer head). The server speaks the System One API
(`POST /v1/systemone`), the same request format as TypeSafe's hosted Jev, so a scenario can switch to
Jev by changing the address and adding its API key.

| File | Content |
|---|---|
| `decider_judge.py` | `judge(question, reference, candidate)`: normalized exact match first, empty or over-long (300 characters) answers count as not equivalent, otherwise one yes/no question to the decider; standard library only; CLI for single checks |
| `check_judge.py` | agreement of the judge with human labels per threshold, token F1 as a comparison, latency |
| `pairs.json` | 14 hand-written labeled pairs (a smoke test, not an accuracy estimate) |
| `install.sh` | CPU install in its own virtual environment (`strands-decider==0.4.0`, torch CPU wheels) |
| `serve.sh` | starts the server on `127.0.0.1` and waits for `/health` |

## Steps

1. `bash install.sh` (a separate `.venv` here; the kit's `.venv` stays without torch).
2. `bash serve.sh`. The first start downloads 4.5 GB and warms up; the server then uses about 8.2 GB of
   memory. Start it from a terminal and keep it running for the whole Kiro Evolve run: the evaluator agent
   and the verifier call it for every candidate.
3. Validate the question on your own data before the run: write 50-100 labeled pairs in the
   `pairs.json` format and run `python check_judge.py my_pairs.json --thresholds 0.3,0.5,0.7`. Choose the
   threshold and record agreement and threshold in the scenario file's `_note`.
4. Use it in the evaluator (keep a copy of `decider_judge.py` in the scenario directory and list it in
   `public_files`):

```python
from decider_judge import judge   # raises DeciderError when the server cannot be reached

# final_answer() is the scenario's own extraction of the program's final answer
r = judge(item["question"], item["answer"], final_answer(program_output), threshold=0.5)
correct = r["equivalent"]          # or use r["p"] as a graded score
```

   Do not catch `DeciderError` inside the evaluator: a failed call must end it with a non-zero exit,
   not a score of 0 for the candidate.
5. Scenario file: `env_exports` sets `DECIDER_URL` for the public evaluator; `verify_env` sets
   `DECIDER_URL` and a different `DECIDER_QUESTION` for the hidden check, so a program that fits one
   wording does not pass both by that alone. The hidden check also reports the exact-match rate, which
   needs no model. `evaluator_hint` says that the judge question, threshold and model must not change.

## Measured on this setup

16-core aarch64 CPU, no GPU, `pairs.json`, default question: median 1.0 s per decider call, 5 repeated
calls on one input gave the same probability. Agreement with the labels was 12/14 at thresholds 0.3, 0.5
and 0.7, against 6/14 for token F1 ≥ 0.5. The two misses: `Apple Inc.` against `Apple Records` (P 0.80)
and `Marie Curie` against `Marie and Pierre Curie` (P 0.80, half of the answer, labeled not equivalent).

## Hosting elsewhere

- On a GPU host: install `strands-decider[cuda]` and pass `DECIDER_DEVICE=cuda` to `serve.sh`.
- The AWS post [Use decision models with Amazon Bedrock AgentCore Evaluations](https://aws.amazon.com/blogs/machine-learning/use-decision-models-with-amazon-bedrock-agentcore-evaluations/)
  runs the server on Amazon EC2 inside a VPC and calls it from a Lambda code-based evaluator.
- The Strands documentation describes a SageMaker deployment through JumpStart
  ([Strands Decider on SageMaker](https://strandsagents.com/docs/labs/strands-decider/deployment/sagemaker/)).
