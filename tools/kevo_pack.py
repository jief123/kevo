#!/usr/bin/env python3
"""Pack the V7 workflow template for workflow_run: strip comments and blank-line runs (code and strings are
unchanged), check the size against the workflow_run source limit, and write <file>.packed.py.

  kevo_pack.py template/kiro_evolve_v7.py     (kit development: after any template change)

The commented template stays the file kit developers edit and read; every run submits the packed file's
text as `source`.
Prints JSON: ok, out, chars (packed), saved, limit.
"""
from __future__ import annotations

import io
import json
import sys
import tokenize
from pathlib import Path

LIMIT = 50000  # workflow_run rejects longer source (measured with the V6 build, 2026-12-01)


def pack(src: str) -> str:
    lines = src.splitlines(keepends=True)
    cut = {}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            cut[tok.start[0]] = tok.start[1]
    out = []
    for i, line in enumerate(lines, 1):
        if i in cut:
            kept = line[:cut[i]].rstrip()
            if not kept:
                continue  # a comment-only line
            line = kept + "\n"
        if not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    return "".join(out)


def reindent(src: str) -> str:
    """One space per block level; continuation lines inside brackets get one space. Lines inside a
    multi-line string are left alone. The caller checks that the AST is unchanged."""
    lines = src.splitlines(keepends=True)
    depth_at = {}
    keep = set()
    depth = 0
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        r = tok.start[0]
        depth_at.setdefault(r, depth)
        if tok.type == tokenize.STRING and tok.end[0] > r:
            keep.update(range(r + 1, tok.end[0] + 1))
        if tok.type == tokenize.OP and tok.string in "([{":
            depth += 1
        elif tok.type == tokenize.OP and tok.string in ")]}":
            depth -= 1
    out, stack, prev_cont = [], [0], False
    for i, line in enumerate(lines, 1):
        body = line.lstrip(" ")
        if i in keep or not body.strip():
            out.append(line)
            prev_cont = False
            continue
        width = len(line) - len(body)
        if depth_at.get(i, 0) > 0 or prev_cont:
            out.append(" " + body)
        else:
            while width < stack[-1]:
                stack.pop()
            if width > stack[-1]:
                stack.append(width)
            out.append(" " * (len(stack) - 1) + body)
        prev_cont = line.rstrip("\n").endswith("\\")
    return "".join(out)


def main() -> int:
    import ast
    p = Path(sys.argv[1])
    src = p.read_text(encoding="utf-8")
    packed = reindent(pack(src))
    compile(packed, str(p), "exec")  # the packed text must still be valid Python
    if ast.dump(ast.parse(packed)) != ast.dump(ast.parse(src)):  # and the same program
        print(json.dumps({"ok": False, "error": "packing changed the program (AST differs)"}))
        return 1
    out = p.with_suffix(".packed.py")
    out.write_text(packed, encoding="utf-8")
    ok = len(packed) <= LIMIT
    print(json.dumps({"ok": ok, "out": str(out), "chars": len(packed), "saved": len(src) - len(packed), "limit": LIMIT,
                      **({} if ok else {"error": "packed source is over the workflow_run limit"})}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
