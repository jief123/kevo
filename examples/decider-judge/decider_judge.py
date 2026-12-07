"""Answer-equivalence judge for evaluators and hidden checks: exact match first, then a Strands Decider yes/no.

Standard library only, so any scenario Python can import it. The decider server is started separately
(serve.sh). Environment:
  DECIDER_URL        server address, default http://127.0.0.1:8765
  DECIDER_QUESTION   the yes/no question (fix it per scenario; the default is the one validated in README.md)
  DECIDER_TIMEOUT    seconds per request, default 60

A failed call raises DeciderError. Let it end the evaluator with a non-zero exit: a score of 0 would be
read as a bad candidate (MANUAL section 3.1).

CLI:  python decider_judge.py --question Q --reference R --candidate C   (prints one JSON object)
"""
import argparse
import json
import os
import re
import string
import sys
import time
import urllib.error
import urllib.request

DEFAULT_QUESTION = "Does the candidate answer give the same answer to the question as the reference answer?"
MAX_CHARS = 300  # longer candidate answers are judged not equivalent without a model call
_PUNCT = set(string.punctuation)


class DeciderError(RuntimeError):
    """The decider server could not be reached or returned an unexpected answer."""


def normalize(s: str) -> str:
    """Lower case, no punctuation, no articles, single spaces."""
    s = "".join(ch for ch in s.lower() if ch not in _PUNCT)
    s = re.sub(r"\b(a|an|the)\b", " ", s)
    return " ".join(s.split())


def ask_noul(state: str, question: str, url: str = "", timeout: float = 0) -> float:
    """P(yes) for one noul question about state."""
    url = (url or os.environ.get("DECIDER_URL", "http://127.0.0.1:8765")).rstrip("/") + "/v1/systemone"
    timeout = timeout or float(os.environ.get("DECIDER_TIMEOUT", "60"))
    body = json.dumps({"state": state, "questions": {"q": {"type": "noul", "instructions": question}}}).encode()
    req = urllib.request.Request(url, body, {"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
        p = float(out["answers"]["q"]["noul"])
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
        raise DeciderError(f"decider call to {url} failed: {e}") from e
    if not 0.0 <= p <= 1.0:
        raise DeciderError(f"decider returned P(yes)={p}")
    return p


def judge(question: str, reference: str, candidate: str, threshold: float = 0.5, url: str = "") -> dict:
    """{'equivalent': bool, 'p': float, 'method': 'exact' | 'too_long' | 'empty' | 'decider', 'ms': float}."""
    t = time.time()
    cand, ref = candidate.strip(), reference.strip()
    if not cand:
        return {"equivalent": False, "p": 0.0, "method": "empty", "ms": 0.0}
    if normalize(cand) == normalize(ref):
        return {"equivalent": True, "p": 1.0, "method": "exact", "ms": 0.0}
    if len(cand) > MAX_CHARS:
        return {"equivalent": False, "p": 0.0, "method": "too_long", "ms": 0.0}
    state = f"Question: {question.strip()}\nReference answer: {ref}\nCandidate answer: {cand}"
    p = ask_noul(state, os.environ.get("DECIDER_QUESTION", DEFAULT_QUESTION), url)
    return {"equivalent": p >= threshold, "p": round(p, 4), "method": "decider",
            "ms": round((time.time() - t) * 1000, 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--question", required=True)
    ap.add_argument("--reference", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--threshold", type=float, default=0.5)
    a = ap.parse_args()
    try:
        print(json.dumps(judge(a.question, a.reference, a.candidate, a.threshold)))
    except DeciderError as e:
        print(json.dumps({"error": str(e)}))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
