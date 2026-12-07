"""Hidden check of the sample scenario (verifier only; never copied into RUN).
Usage: python check_hidden.py <baseline program directory> <candidate program directory>
Scores both programs with the original evaluator's score() on hidden/test.json and prints one JSON object:
baseline (combined_score of the baseline), candidate (combined_score of the candidate), candidate_valid."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # importing evaluator must not write __pycache__ into the scenario directory
sys.path.insert(0, str(HERE))
from evaluator import score  # noqa: E402  the scenario's original evaluator, not a published version

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python check_hidden.py <baseline dir> <candidate dir>")
    pts = json.loads((HERE / "hidden" / "test.json").read_text())
    b, c = score(sys.argv[1], pts), score(sys.argv[2], pts)
    print(json.dumps({"baseline": b["combined_score"], "candidate": c["combined_score"],
                      "candidate_valid": bool(c["validity"])}))
