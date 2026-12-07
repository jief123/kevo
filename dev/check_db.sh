#!/bin/bash
# Exercise the V7 kevo_db.py / kevo_ledger.py on a throwaway RUN tree. Lines marked "expect fail"
# must print ok false; the script counts them and exits 1 if any rule was not enforced.
set -u
KIT=$(cd "$(dirname "$0")/.." && pwd)
T=${KIROCREW_SCRATCH:-$KIT/.tmp}/kevo7-dbtest
rm -rf "$T"; mkdir -p "$T/RUN/setup/tools" "$T/RUN/work/evaluator" "$T/RUN/work/manager" "$T/HIDDEN/setup/tools"
cp $KIT/tools/kevo_db.py "$T/RUN/setup/tools/"; cp $KIT/tools/kevo_ledger.py "$T/HIDDEN/setup/tools/"
echo "print(1)" > "$T/RUN/work/evaluator/evaluator.py"; mkdir -p "$T/init"; printf 'x=0\n# EVOLVE-BLOCK-START\na=1\nb=2\n# EVOLVE-BLOCK-END\n' > "$T/init/prog.py"; echo frozen > "$T/init/data.txt"
echo '{"editable": ["prog.py"]}' > "$T/RUN/setup/scenario.json"   # v7.19: prog.py editable, data.txt not
DB="python3 $T/RUN/setup/tools/kevo_db.py"
BAD=0
ok()   { out=$("$@"); echo "$out" | head -c 220; echo; echo "$out" | grep -q '"ok": true' || { echo "!! expected ok"; BAD=1; }; }
fail() { out=$("$@"); echo "  -> $(echo "$out" | head -c 200)"; echo "$out" | grep -q '"ok": false' || { echo "!! rule not enforced"; BAD=1; }; }
mk()   { mkdir -p "$T/RUN/work/proposer/$1"; rm -rf "$T/RUN/work/proposer/$1/program"; cp -r "$T/init" "$T/RUN/work/proposer/$1/program"; printf 'x=0\n# EVOLVE-BLOCK-START\na=%s\nb=2\n# EVOLVE-BLOCK-END\n' "$2" > "$T/RUN/work/proposer/$1/program/prog.py"; echo "Changed a to $2" > "$T/RUN/work/proposer/$1/CHANGE.md"; }
W=$T/RUN/work/proposer
add()  { $DB add --id $1 --round $2 --lineage $3 --mode $4 --parent $5 --read $6 --program $W/$1/program --change $W/$1/CHANGE.md ${7:-}; }

ok $DB init --initial "$T/init"
grep -q program_sha "$T/RUN/records/candidates/init/meta.json" || { echo "!! init has no program_sha"; BAD=1; }
ok $DB lineage open --name L1 --slot a --from init --round 0 --direction "retrieval"
ok $DB lineage open --name L2 --slot b --from init --round 0 --direction "drift"
echo "-- expect fail: duplicate name / taken slot / no direction / from not accepted"
fail $DB lineage open --name L1 --slot c --from init --round 0 --direction x
fail $DB lineage open --name L3 --slot a --from init --round 0 --direction x
fail $DB lineage open --name L3 --slot c --from init --round 0 --direction " "
mk r1a 5; mk r1b 7
echo "-- v7.19 expect fail: change outside the EVOLVE-BLOCK / change a frozen file / new file outside editable"
mk r1c 3; sed -i 's/^x=0/x=5/' "$W/r1c/program/prog.py"; fail add r1c 1 L1 refine init init
mk r1c 3; echo changed > "$W/r1c/program/data.txt"; fail add r1c 1 L1 refine init init
mk r1c 3; echo new > "$W/r1c/program/extra.py"; fail add r1c 1 L1 refine init init
mk r1c 3; rm "$W/r1c/program/prog.py"; fail add r1c 1 L1 refine init init
test -e "$T/RUN/records/candidates/r1c" && { echo "!! a refused add left a candidate directory"; BAD=1; }
echo "-- v7.20 expect fail: CRLF outside the block / final newline removed"
mk r1c 3; sed -i 's/^x=0$/x=0\r/' "$W/r1c/program/prog.py"; fail add r1c 1 L1 refine init init
mk r1c 3; printf '%s' "$(cat "$W/r1c/program/prog.py")" > "$W/r1c/program/prog.py"; fail add r1c 1 L1 refine init init
n=$(grep -c '"event": "add_refused"' "$T/RUN/records/events.jsonl"); [ "$n" = 6 ] || { echo "!! add_refused events: $n, want 6"; BAD=1; }
echo "-- v7.20: check-program writes nothing; checkout copies without caches"
mk r1c 3; ok $DB check-program --program "$W/r1c/program"
echo changed > "$W/r1c/program/data.txt"; fail $DB check-program --program "$W/r1c/program"
n=$(grep -c '"event": "add_refused"' "$T/RUN/records/events.jsonl"); [ "$n" = 6 ] || { echo "!! check-program logged an event"; BAD=1; }
mkdir -p "$T/RUN/records/candidates/init/program/__pycache__"; touch "$T/RUN/records/candidates/init/program/__pycache__/x.pyc"
ok $DB checkout --id init --to "$W/co/program"
test -e "$W/co/program/__pycache__" && { echo "!! checkout copied a cache"; BAD=1; }
fail $DB checkout --id init --to "$W/co/elsewhere"
ok add r1a 1 L1 refine init init
echo "-- expect fail: parent not in --read / parent not champion / reads other lineage"
fail add r1b 1 L2 refine init r1a
fail add r1b 1 L2 refine r1a r1a,init
ok add r1b 1 L2 refine init init
mk r2a 6
fail add r2a 2 L1 refine init init,r1b
echo "-- v7.20: a cache in a stored program is scrubbed; a changed stored file stops score/show"
mkdir -p "$T/RUN/records/candidates/r1a/program/__pycache__"; touch "$T/RUN/records/candidates/r1a/program/__pycache__/p.pyc"
ok $DB show --id r1a
test -e "$T/RUN/records/candidates/r1a/program/__pycache__" && { echo "!! cache not scrubbed"; BAD=1; }
cp "$T/RUN/records/candidates/r1b/program/prog.py" "$T/r1b.keep"; echo "# edited" >> "$T/RUN/records/candidates/r1b/program/prog.py"
fail $DB score --id r1b --score 0.4 --evaluator-version e0
cp "$T/r1b.keep" "$T/RUN/records/candidates/r1b/program/prog.py"
ok $DB score --id r1a --score 0.5 --evaluator-version e0
ok $DB score --id r1b --score 0.4 --evaluator-version e0
ok $DB verdict --id r1a --status accepted
ok $DB verdict --id r1b --status rejected
ok $DB promote --lineage L1 --id r1a
echo "-- expect fail: open from a rejected program"
fail $DB lineage open --name L3 --slot c --from r1b --round 1 --direction x
ok $DB lineage open --name L3 --slot c --from r1a --round 1 --direction "cost"
ok $DB lineage close --name L2 --round 1 --reason "duplicate of L1"
echo "-- expect fail: add to closed lineage / close last open / promote in closed"
mk r2b 8
fail add r2b 2 L2 refine init init
ok $DB lineage close --name L3 --round 1 --reason test
fail $DB lineage close --name L1 --round 1 --reason "last one"
ok $DB lineage direct --name L1 --round 1 --direction "retrieval, then cost"
echo "manager note" > "$T/RUN/work/manager/d1.md"
ok $DB decision --round 1 --file "$T/RUN/work/manager/d1.md"
fail $DB decision --round 1 --file "$T/RUN/work/manager/d1.md"
ok $DB similar
ok $DB lineage open --name S --slot s --from r1a --round 2 --direction "synthesis" --kind synthesis
mk r2s1 9
echo "-- expect fail: synthesis must read every champion (L2 champion init, L3 champion r1a)"
fail $DB add --id r2s1 --round 2 --lineage S --mode synthesis --parent r1a --read r1a --program $W/r2s1/program --change $W/r2s1/CHANGE.md
fail $DB add --id r2s1 --round 2 --lineage L1 --mode synthesis --parent r1a --read r1a,init --program $W/r2s1/program --change $W/r2s1/CHANGE.md
ok $DB add --id r2s1 --round 2 --lineage S --mode synthesis --parent r1a --read r1a,init,r1b --program $W/r2s1/program --change $W/r2s1/CHANGE.md
ok $DB digest
echo "-- v6.1: verdict/decision --if-exists, finalize promotes an accepted candidate whose promote was cut off"
fail $DB verdict --id r9z --status invalid
ok $DB verdict --id r9z --status invalid --if-exists
ok $DB decision --if-exists --round 2 --file "$T/RUN/work/manager/d2.md"
ok $DB score --id r2s1 --score 0.6 --evaluator-version e0
ok $DB verdict --id r2s1 --status accepted
out=$($DB resume --finalize); echo "$out" | grep -q '"S": "r2s1"' || { echo "!! finalize did not promote r2s1"; BAD=1; }
grep -q '"event": "decision_missing"' "$T/RUN/records/events.jsonl" || { echo "!! decision_missing not logged"; BAD=1; }
ok $DB resume
echo "-- v7: a score under an older published version is kept; draft-reset; baseline-ref once; claims in resume"
echo "print(2)" > "$T/RUN/work/evaluator/evaluator.py"; echo '#!/bin/bash' > "$T/RUN/work/evaluator/run_eval.sh"; chmod 755 "$T/RUN/work/evaluator/run_eval.sh"
ok $DB snapshot --note "v7 test"
test -x "$T/RUN/records/evaluator/versions/e1/run_eval.sh" || { echo "!! snapshot lost the executable bit"; BAD=1; }
mk r3a 4
echo '{"editable": ["prog.py"], "task": "t", "eval_desc": "e", "evaluator_hint": "h", "python": "python3", "max_lineages": 3, "lineages": 2, "synthesis": true, "synthesis_max": 4, "eval_evidence": 3}' > "$T/RUN/setup/scenario.json"
out=$($DB brief proposer --round 3 --of 9 --id r3a --lineage L1 --mode refine); echo "$out" | grep -q "regular claim 3 of 9" || { echo "!! proposer brief: $(echo "$out" | tail -c 200)"; BAD=1; }
ok add r3a 3 L1 refine r1a r1a
ok $DB score --id r3a --score 0.5 --evaluator-version e0
fail $DB score --id r3a --score 0.5 --evaluator-version e0
echo "print(3)" > "$T/RUN/work/evaluator/evaluator.py"
ok $DB draft-reset
grep -q "print(2)" "$T/RUN/work/evaluator/evaluator.py" || { echo "!! draft-reset did not restore e1"; BAD=1; }
out=$($DB brief evaluator --round 0 --of 9 --mode score --ids r3a); echo "$out" | grep -q "frozen published version e1" || { echo "!! score brief does not name e1"; BAD=1; }
ok $DB baseline-ref --id r1a
fail $DB baseline-ref --id r1b
out=$($DB resume); echo "$out" | grep -q '"issued": 3' || { echo "!! resume issued != 3: $(echo "$out" | head -c 300)"; BAD=1; }
echo "$out" | grep -q '"baseline_ref": "r1a"' || { echo "!! resume baseline_ref missing"; BAD=1; }
echo "-- v7.20: every refused add is logged (any rule, bad arguments); check-program needs scenario.json"
b=$(grep -c '"event": "add_refused"' "$T/RUN/records/events.jsonl")
mk r9a 1; fail add r9a 9 L1 refine r1a r1a,nosuch
mk r9c 1; python3 -c "print('x' * 2501)" > "$W/r9c/CHANGE.md"; fail add r9c 9 L1 refine r1a r1a
$DB add --id r9b --lineage L1 > /dev/null 2>&1 && { echo "!! add without arguments passed"; BAD=1; }
n=$(grep -c '"event": "add_refused"' "$T/RUN/records/events.jsonl"); [ "$n" = $((b + 3)) ] || { echo "!! add_refused $n, want $((b + 3))"; BAD=1; }
grep -q '"id": "r9b".*bad arguments' "$T/RUN/records/events.jsonl" || { echo "!! bad-arguments refusal not logged"; BAD=1; }
mv "$T/RUN/setup/scenario.json" "$T/scen.keep"; fail $DB check-program --program "$W/r9a/program"; mv "$T/scen.keep" "$T/RUN/setup/scenario.json"
echo "-- v7.20: a repeated journal command for the same call is not recorded twice"
J='{"summary":"s","read":[],"ran":[],"evidence":[],"decision":"d","unverified":""}'
ok $DB journal --call "optimize o9" --role kevo-evaluator --json "$J"
out=$($DB journal --call "optimize o9" --role kevo-evaluator --json "$J"); echo "$out" | grep -q already_recorded || { echo "!! repeated journal: $out"; BAD=1; }
n=$(grep -c '"optimize o9"' "$T/RUN/records/evaluator/journal.jsonl"); [ "$n" = 1 ] || { echo "!! optimize o9 recorded $n times"; BAD=1; }
python3 $T/HIDDEN/setup/tools/kevo_ledger.py add --id r1a --hidden 0.7 --baseline 0.3 --ok true
echo "-- grep for 0.7 under RUN (expect nothing):"; grep -rl "0\.7" "$T/RUN" && BAD=1 || echo none
rm -rf "$T"
[ $BAD = 0 ] && echo "CHECK_DB PASS" || { echo "CHECK_DB FAIL"; exit 1; }
