#!/usr/bin/env python3
"""Run Kiro Crew's own Workflow validator on a workflow source file (the check workflow_run applies on submit).

  kevo_validate.py <workflow.py>   -> {"ok": ..., "errors": [...], "compile_errors": [...]}

Uses the Python of the current Kiro Crew install (~/.kiro/crew-venv-current), so it follows Crew upgrades.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

CREW_PY = Path.home() / ".kiro" / "crew-venv-current" / "bin" / "python"


def validate(script: Path) -> dict:
    code = ("from kiro_crew.workflows import validate as v; import json,sys; "
            "r=v.validate(open(sys.argv[1]).read()); "
            "print(json.dumps({'ok': r.ok, 'errors': r.errors, 'compile_errors': r.compile_errors}))")
    p = subprocess.run([str(CREW_PY), "-c", code, str(script)], capture_output=True, text=True)
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "errors": [p.stderr[-500:]], "compile_errors": []}


if __name__ == "__main__":
    r = validate(Path(sys.argv[1]))
    print(json.dumps(r))
    sys.exit(0 if r.get("ok") else 1)
