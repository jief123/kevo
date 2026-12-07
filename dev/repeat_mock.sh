#!/bin/bash
# Repeat mock_v7.py over seeds on the commented and the packed template; call timing varies between runs,
# so repeats cover different interleavings. Usage: repeat_mock.sh [runs_per_variant]
set -u
cd "$(dirname "$0")/.."
N=${1:-10}
PY=.venv/bin/python
TMP=${KIROCREW_SCRATCH:-.tmp}/kevo7-repeat
mkdir -p "$TMP"
cp template/kiro_evolve_v7.py "$TMP/t.py"
$PY tools/kevo_pack.py "$TMP/t.py" > /dev/null || { echo "pack failed"; exit 1; }
fails=0
total=0
for i in $(seq 1 "$N"); do
  for T in template/kiro_evolve_v7.py "$TMP/t.packed.py"; do
    for sc in main single; do
      total=$((total + 1))
      if ! $PY dev/mock_v7.py "$T" "$i" "$sc" > "$TMP/run-$total.log" 2>&1; then
        fails=$((fails + 1))
        echo "FAIL seed $i $sc $(basename "$T"): $(tail -1 "$TMP/run-$total.log" | cut -c1-200)"
      fi
    done
  done
done
echo "REPEAT runs=$total fails=$fails"
# v7.17: the tracked packed template (what every run submits) must equal a fresh pack of the commented one
if ! cmp -s "$TMP/t.packed.py" template/kiro_evolve_v7.packed.py; then
  echo "FAIL template/kiro_evolve_v7.packed.py is stale: run tools/kevo_pack.py template/kiro_evolve_v7.py"
  fails=$((fails + 1))
fi
[ "$fails" = 0 ]
