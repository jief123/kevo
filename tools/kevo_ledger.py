#!/usr/bin/env python3
"""EXAMPLE hidden-score ledger. Lives in HIDDEN/setup/tools/ and writes HIDDEN/records/ only (ledger.jsonl,
journal.jsonl); it is run by the verifier agent alone. The builder may adapt fields; it must never write
under RUN.

  add   --id ID --hidden X --baseline Y --ok true|false [--public Z] [--kind verify|final]
  dump  [--kind verify|final]     (latest entry per id)
  journal --call LABEL --json TEXT  (v7.3: the verifier's call summary -> HIDDEN/journal.jsonl)
"""
from __future__ import annotations

import argparse
import fcntl
import json
import sys
import time
from pathlib import Path

HIDDEN = Path(__file__).resolve().parents[2]  # v7.7: this file lives in HIDDEN/setup/tools/
LEDGER = HIDDEN / "records" / "ledger.jsonl"
LEDGER.parent.mkdir(parents=True, exist_ok=True)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("--id", required=True)
    p.add_argument("--hidden", type=float, required=True)
    p.add_argument("--baseline", type=float, required=True)
    p.add_argument("--ok", choices=["true", "false"], required=True)
    p.add_argument("--public", type=float)
    p.add_argument("--kind", default="verify", choices=["verify", "final"])
    p = sub.add_parser("dump")
    p.add_argument("--kind", default="verify", choices=["verify", "final"])
    p = sub.add_parser("journal")  # v7.3: the verifier's own call summary, kept in HIDDEN (it may hold hidden numbers)
    p.add_argument("--call", required=True)
    p.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "journal":
        try:
            j = json.loads(a.json)
            assert isinstance(j, dict) and str(j.get("summary", "")).strip() and isinstance(j.get("ran"), list)
        except (json.JSONDecodeError, AssertionError):
            print(json.dumps({"ok": False, "error": "journal needs a JSON object with summary and ran (list)"}))
            return 1
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "call": a.call[:80], **j}
        with open(HIDDEN / "records" / "journal.jsonl", "a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            fcntl.flock(f, fcntl.LOCK_UN)
        print(json.dumps({"ok": True, "call": row["call"]}))
        return 0
    if a.cmd == "add":
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": a.kind, "id": a.id,
               "hidden": a.hidden, "baseline": a.baseline, "ok": a.ok == "true", "public": a.public}
        with open(LEDGER, "a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(json.dumps(row) + "\n")
            fcntl.flock(f, fcntl.LOCK_UN)
        print(json.dumps({"ok": True, "id": a.id}))
        return 0
    latest = {}
    first = None
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("kind", "verify") == a.kind:
                    latest[r["id"]] = r
                    first = r["baseline"] if first is None else first
    # baseline_hidden: the baseline of the first entry, which the run used as its reference
    print(json.dumps({"ok": True, "baseline_hidden": first, "entries": list(latest.values())}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
