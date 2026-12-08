#!/bin/bash
cd "$(dirname "$0")"; G=../gtest
step(){ echo "== $(date +%H:%M:%S) $*"; }
step control-regrade; rm -rf $G; mkdir -p $G; cp -r runs/T3-parent-1-none $G/; rm -f $G/T3-parent-1-none/grade.json
prlimit --core=1:1 -- python3 grade.py $G/T3-parent-1-none > $G/log 2>&1
python3 -c "
import json,sys;a=json.load(open('runs/T3-parent-1-none/grade.json'));b=json.load(open('$G/T3-parent-1-none/grade.json'))
ks=['probe_pass','suite_ran','suite_pass','suite_fail_blocks']; d=[k for k in ks if a.get(k)!=b.get(k)]
print('CONTROL', 'MATCH' if not d else 'DIFF '+str([(k,a.get(k),b.get(k)) for k in d])); sys.exit(1 if d else 0)" || exit 1
step grade; ls -d runs/T?-[ABCD]-[1-9]-opus-5-5 | xargs -P4 -I{} sh -c '[ -e {}/grade.json ] || prlimit --core=1:1 -- python3 grade.py {} > {}/grade.log 2>&1; echo "graded {}"'
step audit; python3 audit.py runs/T?-[ABCD]-[1-9]-opus-5-5
step judge; python3 judge.py pack runs/T?-[ABCD]-[1-9]-opus-5-5 && python3 judge.py run && python3 judge.py merge
step scorecard; python3 scorecard.py opus-5-5
grep -rlE 'sk-ant-' runs judge || echo "no token text"
step done
