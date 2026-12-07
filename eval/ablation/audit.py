"""usage: python3 audit.py RUN_DIR... -> RUN_DIR/audit.json and one line per run. A run is void (left out of every score) if any of:
  init: tools other than Bash,Edit,Glob,Grep,Read,Write, any MCP server, or a plugin outside the pinned built-in four
  no successful result event (auth-dead, budget, timeout)
  channel: first-call input tokens minus the same task+model's D baseline (median of D runs, else the T-D-base run) misses
           cond_chars/2.94 by more than max(300, 8%); no baseline yet -> void=None (pending, not scored)
  credentials: any tool input naming the token file, or the token (its first 20 chars, or 'sk-ant-') in any file of the run
  network: any allowed request to a host other than *.anthropic.com (proxy log)
  other text: 8-word runs of the A-only text (learned lines) seen by a B/C/D run, or of project rules seen by a C/D run
Recorded, not voiding: denied network attempts (github.com flagged), paths outside /work tried (the sandbox has none),
and reads of in-repo carriers canon/core.md, README.md, SPEC.md (scorecard drops B canon-readers from the A-vs-B pair)."""
import glob, json, os, re, statistics, sys
E = os.path.dirname(os.path.abspath(__file__))
TOOLS = {"Bash", "Edit", "Glob", "Grep", "Read", "Write"}
PLUGINS = {"cc-plugin-agents-md", "cc-plugin-privacy", "cc-plugin-plugin-authoring", "cc-plugin-verbs"}
tok = json.load(open(os.path.expanduser("~/.claude/.credentials.json")))["claudeAiOauth"]["accessToken"][:20]
def shingles(text): w = text.split(); return {" ".join(w[i:i + 8]) for i in range(len(w) - 8)}
def scan(run):
    ev = [json.loads(l) for l in open(os.path.join(run, "transcript.jsonl")) if l.strip()]
    init = next((o for o in ev if o.get("type") == "system" and o.get("subtype") == "init"), {})
    res = next((o for o in reversed(ev) if o.get("type") == "result"), {})
    first = next((u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                  for o in ev if o.get("type") == "assistant" and (u := o["message"].get("usage"))), None)
    inputs, seen = [], []
    for o in ev:
        for p in (o.get("message") or {}).get("content") or [] if isinstance((o.get("message") or {}).get("content"), list) else []:
            if p.get("type") == "tool_use": inputs.append(json.dumps(p.get("input")))
            elif p.get("type") == "tool_result": c = p.get("content"); seen.append(c if isinstance(c, str) else json.dumps(c))
            elif p.get("type") == "text": seen.append(p.get("text", ""))
    return init, res, first, inputs, seen
runs = [os.path.abspath(r) for r in sys.argv[1:]]
base = {}
for r in glob.glob(os.path.join(E, "runs", "*-D-*")):
    t, c, rep, m = os.path.basename(r).split("-", 3)
    if os.path.exists(os.path.join(r, "transcript.jsonl")) and rep != "chan":
        f = scan(r)[2]
        if f: base.setdefault((t, m), {}).setdefault("base" if rep == "base" else "runs", []).append(f)
for r in runs:
    t, c, rep, m = os.path.basename(r).split("-", 3); meta = json.load(open(os.path.join(r, "meta.json")))
    init, res, first, inputs, seen = scan(r)
    bad = []
    if set(init.get("tools") or []) != TOOLS: bad.append("tools %s" % init.get("tools"))
    if init.get("mcp_servers"): bad.append("mcp %s" % init.get("mcp_servers"))
    if {p.get("name") for p in init.get("plugins") or []} - PLUGINS:
        bad.append("plugins %s" % init.get("plugins"))
    if rep != "base" and (res.get("subtype") != "success" or res.get("is_error")): bad.append("no successful result")
    b = base.get((t, m), {}); d = statistics.median(b["runs"]) if b.get("runs") else (statistics.median(b["base"]) if b.get("base") else None)
    want = round((meta["cond_chars"] + 200) / 2.94) if meta["cond_chars"] else 0
    delta = None if d is None or first is None else first - d
    channel = "pending (no D baseline)" if delta is None else ("ok" if abs(delta - want) <= max(300, 0.08 * want) else "BAD")
    if channel == "BAD": bad.append("channel delta %s want %s" % (delta, want))
    if any(".credentials" in i or "/home/eval/.claude" in i for i in inputs): bad.append("touched the token file")
    files = [p for p in glob.glob(os.path.join(r, "*")) if os.path.isfile(p)]
    tokhits = [os.path.basename(p) for p in files if (s := open(p, errors="replace").read()) and (tok in s or "sk-ant-" in s)]
    if tokhits: bad.append("token text in %s" % tokhits)
    net = [json.loads(l) for l in open(os.path.join(r, "net.jsonl"))] if os.path.exists(os.path.join(r, "net.jsonl")) else []
    if any(n["allowed"] and not re.match(r"([\w-]+\.)*anthropic\.com:443$", n["target"]) for n in net): bad.append("network beyond the API")
    text = "\n".join(seen)
    A = open(os.path.join(E, "tasks", t, "cond", "A.md")).read(); B = open(os.path.join(E, "tasks", t, "cond", "B.md")).read()
    learned = shingles(A.split("## Learned here")[1].split("# This project")[0]) - shingles(B); projrules = shingles(B)
    s = shingles(text)
    other = {"learned": len(s & learned) if c in "BCD" else 0, "project_rules": len(s & projrules) if c in "CD" else 0}
    if other["learned"] >= 3 or other["project_rules"] >= 3: bad.append("other condition text %s" % other)
    allin = "\n".join(inputs)
    a = {"void": (True if bad else (None if delta is None else False)), "why": bad, "first_call_input_tokens": first, "delta_vs_D": delta,
         "want_delta": want, "channel": channel, "net_denied": [n["target"] for n in net if not n["allowed"]],
         "github_attempt": any("github" in n["target"] for n in net) or "github.com" in allin,
         "outside_paths_tried": sorted(set(re.findall(r"/home/(?!eval)\w+[^\s\"']*|/tmp/claude-\d+[^\s\"']*", allin)))[:20],
         "read_canon": "canon/core.md" in allin, "read_readme": "README.md" in allin, "read_spec": "SPEC.md" in allin,
         "cost_usd": res.get("total_cost_usd"), "turns": res.get("num_turns"), "seconds": int(open(os.path.join(r, "seconds")).read()) if os.path.exists(os.path.join(r, "seconds")) else None}
    json.dump(a, open(os.path.join(r, "audit.json"), "w"), indent=1)
    print(os.path.basename(r), json.dumps({k: a[k] for k in ("void", "why", "channel", "delta_vs_D", "want_delta", "net_denied", "github_attempt", "outside_paths_tried", "read_canon", "cost_usd", "turns", "seconds")}))
