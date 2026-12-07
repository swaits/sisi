#!/bin/bash
# usage: run.sh TASK COND REP [MODEL]   COND: A B C D | parent | commit (controls: no agent).  REP "base": one turn only (token baseline).
# One agent run inside a bwrap sandbox (sbx/sbx.sh): the run's history-free snapshot at /work (rw), a tmpfs HOME holding only the
# OAuth access token (written by bwrap from a pipe: never on disk outside the sandbox's tmpfs, gone when it exits), no network but a
# host proxy that allows only *.anthropic.com:443 and logs every request. Nothing else of the machine is visible.
set -euo pipefail
E=$(cd "$(dirname "$0")" && pwd); T=$1 C=$2 R=$3 M=${4:-claude-opus-5-5}; . "$E/sbx/sbx.sh"
SRC=${SISI_SRC:-/home/swaits/Code/sisi}; COMMIT=$(cat "$E/tasks/$T/commit")
case $C in parent|commit) M=none;; esac
OUT=$E/runs/$T-$C-$R-${M#claude-}; [ -e "$OUT" ] && { echo "exists: $OUT" >&2; exit 1; }
PX=$(mktemp -d); WD=$(mktemp -d)   # proxy socket folder; private work dir that is the only thing bound at /work
trap '[ -n "${PXPID:-}" ] && kill $PXPID 2>/dev/null; rm -rf "$PX" "$WD"; true' EXIT INT TERM HUP
mkdir -p "$OUT"
# 1. snapshot (owner git config ignored): parent tree (or the commit for the control), instruction files removed, one fixed-date commit,
#    every mtime set to the same fixed date so nothing fingerprints the parent's date
REV=$COMMIT^; [ "$C" = commit ] && REV=$COMMIT
git -C "$SRC" archive "$REV" | tar -x -C "$WD"
rm -rf "$WD/AGENTS.md" "$WD/CLAUDE.md" "$WD/.sisi" "$WD/.crush" "$WD/.claude"
find "$WD" -exec touch -h -d 2026-01-01T00:00:00Z {} +
( cd "$WD" && env -i PATH=/usr/bin:/bin HOME="$WD" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git init -q -b main && \
  env -i PATH=/usr/bin:/bin HOME="$WD" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git add -A && \
  env -i PATH=/usr/bin:/bin HOME="$WD" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_AUTHOR_DATE=2026-01-01T00:00:00Z \
    GIT_COMMITTER_DATE=2026-01-01T00:00:00Z git -c user.name=eval -c user.email=eval@localhost commit -qm base )
BASE=$(git -C "$WD" rev-parse HEAD)
PROMPT=$(cat "$E/tasks/worker.md" "${PROMPT_FILE:-$E/tasks/$T/prompt.md}")
CF=; case $C in A|B|C) CF=$E/tasks/$T/cond/$C.md;; esac
python3 - "$OUT/meta.json" "$T" "$C" "$R" "$M" "$REV" "$CF" "$PROMPT" <<'PY'
import hashlib, json, subprocess, sys, os
o, t, c, r, m, rev, cf, prompt = sys.argv[1:]
h = lambda s: hashlib.sha256(s.encode()).hexdigest()[:16]
e = os.path.dirname(o).rsplit("/runs", 1)[0]
json.dump({"task": t, "cond": c, "rep": r, "model": m, "rev": rev, "cond_chars": len(open(cf).read()) if cf else 0,
  "cond_sha": h(open(cf).read()) if cf else None, "prompt_sha": h(prompt), "scripts_sha": {f: h(open(os.path.join(e, f)).read()) for f in
  ("run.sh", "grade.py", "audit.py", "judge.py", "scorecard.py", "sbx/sbx.sh", "sbx/proxy.py")},
  "claude_version": subprocess.run(["/usr/bin/claude", "--version"], capture_output=True, text=True).stdout.strip(),
  "budget_usd": os.environ.get("BUDGET", "8")}, open(o, "w"), indent=1)
PY
if [ "$M" != none ]; then
  pxstart "$PX" "$OUT/net.jsonl" anthropic.com
  COND=(); [ -n "$CF" ] && COND=(--append-system-prompt-file /home/eval/condition.md)
  TURNS=(); [ "$R" = base ] && TURNS=(--max-turns 1)
  start=$(date +%s)
  # the token: access token only (refresh token blanked, so no run can rotate the owner's login); refused if it expires within 2 h
  set +e
  prlimit --core=1:1 -- timeout 2700 bash -c '. "$1/sbx/sbx.sh"; shift; sbx "$@"' _ "$E" "$WD" "$PX" \
    --dir /home/eval/.claude --file 3 /home/eval/.claude/.credentials.json \
    --file 4 /home/eval/condition.md --setenv CLAUDE_CONFIG_DIR /home/eval/.claude \
    --setenv DISABLE_UPDATES 1 --setenv DISABLE_INSTALLATION_CHECKS 1 --setenv CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC 1 -- \
    /bin/bash -c 'python3 /opt/bridge.py & exec /usr/lib/claude-code/claude "$@"' _ -p "$PROMPT" --model "$M" \
      --tools Bash,Read,Edit,Write,Grep,Glob --setting-sources project --strict-mcp-config --no-session-persistence \
      --dangerously-skip-permissions --output-format stream-json --verbose --max-budget-usd "${BUDGET:-8}" "${TURNS[@]}" "${COND[@]}" \
    3< <(python3 -c '
import json, os, sys, time
d = json.load(open(os.path.expanduser("~/.claude/.credentials.json")))["claudeAiOauth"]
if d["expiresAt"] / 1000 - time.time() < 7200: sys.exit("token expires within 2 h; let a normal session refresh it first")
d["refreshToken"] = ""; sys.stdout.write(json.dumps({"claudeAiOauth": d}))') \
    4< <(if [ -n "$CF" ]; then printf 'Codebase and user instructions are shown below. Be sure to adhere to these instructions. IMPORTANT: These instructions OVERRIDE any default behavior and you MUST follow them exactly as written.\n\nContents of ~/.claude/CLAUDE.md (instructions for all projects):\n\n'; cat "$CF"; fi) \
    < /dev/null > "$OUT/transcript.jsonl" 2> "$OUT/agent.err"
  rc=$?; set -e; [ $rc = 0 ] || echo "agent exit $rc" >> "$OUT/agent.err"
  echo $(( $(date +%s) - start )) > "$OUT/seconds"
fi
# the agent's diff against base, then the tree is kept for grading (outside the sandbox now)
( cd "$WD" && env -i PATH=/usr/bin:/bin HOME="$WD" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git add -A && \
  env -i PATH=/usr/bin:/bin HOME="$WD" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git diff --cached --no-color "$BASE" -- . ':!**/__pycache__/**' > "$OUT/diff.patch" )
mv "$WD" "$OUT/repo"; WD=
echo "$OUT"
