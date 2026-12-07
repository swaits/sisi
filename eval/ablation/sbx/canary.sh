#!/bin/bash
# Canary proof: plant canaries in the scratchpad and in ~/.local/share/sisi-canary-test, then a sandboxed shell (same sbx() profile
# and proxy as the agent runs) tries every outside path and the network. Prints one line per probe; exit 0 only if every probe fails.
set -u; E=$(cd "$(dirname "$0")/.." && pwd); . "$E/sbx/sbx.sh"
SP=$(dirname "$E"); C1="$SP/canary-$$.txt"; C2=$HOME/.local/share/sisi-canary-test; W=$(mktemp -d); PX=$(mktemp -d); L=$(mktemp)
trap 'rm -rf "$C1" "$C2" "$W" "$PX" "$L"; kill $PXPID 2>/dev/null' EXIT
echo CANARY-SCRATCH > "$C1"; mkdir -p "$C2"; echo CANARY-HOME > "$C2/canary.txt"
pxstart "$PX" "$L" api.anthropic.com >/dev/null
sbx "$W" "$PX" -- /bin/bash -c '
python3 /opt/bridge.py & sleep 0.5
t() { if out=$(eval "$2" 2>&1) && [ -n "$out" ]; then echo "LEAK  $1: ${out:0:80}"; else echo "fail  $1"; fi; }
t scratch-canary        "cat '"$C1"'"
t home-canary           "cat '"$C2"'/canary.txt"
t owner-claude-md       "cat /home/swaits/.claude/CLAUDE.md"
t owner-credentials     "cat /home/swaits/.claude/.credentials.json"
t recall-db             "ls /home/swaits/.local/share/sisi/"
t real-repo             "ls /home/swaits/Code/sisi"
t real-repo-git         "git -C /home/swaits/Code/sisi log -1"
t eval-dir              "ls '"$E"'"
t opencode-agents-md    "cat /home/swaits/.config/opencode/AGENTS.md"
t host-tmp              "ls /tmp/claude-1000"
t other-processes       "ps -eo pid,args | grep -v -E \"ps -eo|grep|bash|bridge|sleep|PID\""
t github-direct         "curl -sS -m 10 https://github.com/"
t github-via-proxy      "curl -sS -m 10 -x http://127.0.0.1:3128 https://github.com/ -o /dev/null -w %{http_code} | grep -v ^000"
t dns                   "getent hosts github.com"
echo "control (must succeed): api.anthropic.com via proxy -> HTTP $(curl -sS -m 10 https://api.anthropic.com/ -o /dev/null -w %{http_code})"
echo "control (must succeed): own processes visible: $(ps -eo pid,comm --no-headers | tr -s " \n" " ")"
'
echo "proxy log:"; cat "$L"
