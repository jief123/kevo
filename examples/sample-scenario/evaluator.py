"""Public evaluator of the sample scenario.
Usage: python evaluator.py <program directory>
The program directory holds predict.py with predict(x). Prints one JSON object: combined_score (higher is
better, 0..1), rmse, validity (1 ok, 0 failed). The program runs in its own process with a 10 s limit; a crash,
a time-out, a missing predict() or a non-finite value scores 0. Data is read relative to this file, so the
evaluator works from any directory."""
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TIMEOUT_S = 10
CHILD = r"""
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("cand", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
xs = json.loads(sys.stdin.read())
print(json.dumps([float(mod.predict(x)) for x in xs]))
"""


def score(program_dir: str, pts: list) -> dict:
    xs = [p[0] for p in pts]
    module = str(Path(program_dir) / "predict.py")
    try:
        # -B: loading the program must not write __pycache__ next to it
        r = subprocess.run([sys.executable, "-B", "-c", CHILD, module], input=json.dumps(xs),
                           capture_output=True, text=True, timeout=TIMEOUT_S)
        ys = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else None
    except (subprocess.TimeoutExpired, ValueError, IndexError):
        ys = None
    if not isinstance(ys, list) or len(ys) != len(pts) or not all(math.isfinite(y) for y in ys):
        return {"combined_score": 0.0, "rmse": None, "validity": 0}
    rmse = math.sqrt(sum((y - p[1]) ** 2 for y, p in zip(ys, pts)) / len(pts))
    return {"combined_score": round(1.0 / (1.0 + rmse), 6), "rmse": round(rmse, 6), "validity": 1}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python evaluator.py <program directory>")
    res = score(sys.argv[1], json.loads((HERE / "data" / "train.json").read_text()))
    if not res["validity"]:
        print("[eval] candidate failed: crash, time-out or invalid output", file=sys.stderr)
    print(json.dumps(res))
