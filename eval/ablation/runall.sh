#!/bin/bash
set -u
cd "$(dirname "$0")"
step(){ echo "== $(date +%H:%M:%S) $*"; }
step canary; prlimit --core=1:1 -- bash sbx/canary.sh || { echo CANARY FAILED; exit 1; }
step conditions; for t in T1 T3; do python3 build_conditions.py $t || exit 1; done
step controls
for t in T1 T3; do for c in parent commit; do prlimit --core=1:1 -- ./run.sh $t $c 1 && : > runs/$t-$c-1-none/transcript.jsonl; done; BUDGET=1 prlimit --core=1:1 -- ./run.sh $t D base claude-opus-5-5; done
ls -d runs/T?-{parent,commit}-1-none | xargs -P4 -I{} sh -c 'prlimit --core=1:1 -- python3 grade.py {} > {}/grade.log 2>&1'
for d in runs/T?-{parent,commit}-1-none; do echo "$d: $(cat $d/grade.json 2>/dev/null | head -c 300)"; done
step agent runs
for t in T1 T3; do for c in A B C D; do for r in 1 2 3; do echo $t $c $r claude-opus-5-5; done; done; done | xargs -P4 -L1 prlimit --core=1:1 -- ./run.sh
step grade
ls -d runs/T?-[ABCD]-[1-9]-opus-5-5 | xargs -P4 -I{} sh -c '[ -e {}/grade.json ] || prlimit --core=1:1 -- python3 grade.py {} > {}/grade.log 2>&1'
step audit; python3 audit.py runs/T?-[ABCD]-[1-9]-opus-5-5
step judge; python3 judge.py pack runs/T?-[ABCD]-[1-9]-opus-5-5 && python3 judge.py run && python3 judge.py merge
step scorecard; python3 scorecard.py opus-5-5
grep -rlE 'sk-ant-' runs judge || echo "no token text"
step done
