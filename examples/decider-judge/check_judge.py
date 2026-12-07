"""Validate the judge against human labels before a scenario uses it (MANUAL section 3.1).

Usage: python check_judge.py [pairs.json] [--thresholds 0.3,0.5,0.7]
pairs.json: a list of {"question", "reference", "candidate", "label"} with label 1 (equivalent) or 0.
Prints one line per pair, then agreement per threshold, token F1 >= 0.5 as a comparison, and latency.
Exit 2 if the decider cannot be reached.
"""
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decider_judge import DeciderError, judge, normalize  # noqa: E402


def token_f1(pred: str, gold: str) -> float:
    p, g = normalize(pred), normalize(gold)
    if p in ("yes", "no") or g in ("yes", "no"):
        return float(p == g)
    common = sum((Counter(p.split()) & Counter(g.split())).values())
    if common == 0:
        return 0.0
    pr, rc = common / len(p.split()), common / len(g.split())
    return 2 * pr * rc / (pr + rc)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = Path(args[0]) if args else Path(__file__).resolve().parent / "pairs.json"
    ths = [0.3, 0.5, 0.7]
    if "--thresholds" in sys.argv:
        ths = [float(x) for x in sys.argv[sys.argv.index("--thresholds") + 1].split(",")]
    pairs = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for it in pairs:
        try:
            r = judge(it["question"], it["reference"], it["candidate"])
        except DeciderError as e:
            print(json.dumps({"error": str(e)}))
            return 2
        r.update(label=int(it["label"]), f1=round(token_f1(it["candidate"], it["reference"]), 3),
                 reference=it["reference"], candidate=it["candidate"])
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False))
    n = len(rows)
    for t in ths:
        ok = sum((r["p"] >= t) == bool(r["label"]) for r in rows)
        print(f"judge threshold {t}: {ok}/{n} agree with labels")
    print(f"token F1 >= 0.5: {sum((r['f1'] >= 0.5) == bool(r['label']) for r in rows)}/{n} agree with labels")
    ms = [r["ms"] for r in rows if r["method"] == "decider"]
    if ms:
        print(f"decider calls: {len(ms)}, median {statistics.median(ms):.0f} ms, max {max(ms):.0f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
