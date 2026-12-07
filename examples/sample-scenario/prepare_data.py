"""Writes the public and the hidden point sets of the sample scenario (run once; not given to the run).
Target curve: y = sin(3x) + 0.5 x^2 + noise, x in [-2, 2]. The hidden points come from the same curve but
from other x values, so a program that only memorises the public points does not gain on the hidden check."""
import json
import math
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent


def points(seed: int, n: int) -> list[list[float]]:
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        x = rnd.uniform(-2.0, 2.0)
        y = math.sin(3 * x) + 0.5 * x * x + rnd.gauss(0.0, 0.05)
        out.append([round(x, 6), round(y, 6)])
    return out


if __name__ == "__main__":
    (HERE / "data").mkdir(exist_ok=True)
    (HERE / "hidden").mkdir(exist_ok=True)
    (HERE / "data" / "train.json").write_text(json.dumps(points(1, 40)) + "\n")
    (HERE / "hidden" / "test.json").write_text(json.dumps(points(2, 200)) + "\n")
    print("wrote data/train.json (40 points) and hidden/test.json (200 points)")
