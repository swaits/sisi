"""The plan: a dependency graph of the pieces of one piece of work, recorded before anything is handed out."""
import contextlib, difflib, fnmatch, hashlib, os, re, time
from . import store

CLASSES = ("routine", "ordinary", "hard", "deep", "lead")
COLS = ("node", "class", "needs", "branch", "files", "check", "reach", "why")
NODE_LINE = re.compile(r"\W{0,6}sisi node:\s*([a-z0-9-]{1,30})[.,;:]*(?:\s.*)?$", re.I)  # more may follow the id, as where the brief is kept
CHORE_LINE = re.compile(r"\W{0,6}sisi chore:\s*(.+?)(?:\s+([0-9a-f]{8}))?\s*$", re.I)
CHORE_CMD = {"plan": "sisi plan brief", "models research": "sisi models research", "models offered": "sisi models offered < FILE", "rules organize": "sisi rules organize"}
USAGE = ('usage: sisi plan | sisi plan --record FILE | sisi plan brief | sisi plan --done ID "<evidence>" | sisi plan --fail ID "<why>"\n'
         "  FILE holds one markdown table: | node | class | needs | branch | files | check | reach | why |  (reach and why are optional)")
REACH_LINE = "floor = the check, which alone decides done and merge; reach = a far target: report the measured number you reached toward it, never the reach as met unless shown; floor-only work is judged floor and gets less work"

BRIEF = """sisi chore: plan
You are a worker. Do this task yourself; do not delegate it further.

Plan this piece of work as a dependency graph for an engineering lead who hands each node to a worker. Read the
code you need; change nothing.

Goal: %(goal)s
Checks that decide success:
%(checks)s
Next: %(next)s

Answer with exactly one markdown table and nothing else:
| node | class | needs | branch | files | check | reach | why |
- node: a short id, [a-z0-9-], at most 30 characters, unique.
- class: routine, ordinary, hard, deep, or lead (done by the lead itself: the final join, and judgement only it can make).
- needs: the node ids whose result it uses, comma-separated, or -. Never a need to settle a shared file: that makes
  a chain. A need on a node that shares a file with it says what it uses: `id (what it uses from it)`.
- branch: its own git branch (each worker node gets its own worktree and build folder); - for a lead node.
- files: the paths, folders or globs it may change, comma-separated (- for none). Nodes that can run at the same
  time have disjoint files (split them by file, or give a shared edit to one small owner node), or share a file each
  in its own worktree with one join node that needs both, merges them and runs the checks.
- check: how its result is proven, a check that can fail.
- reach: a target far past the check, a number or a totality, that should feel a little delusional, e.g. "make this 100x faster", "delete half the codebase without breaking anything", "turn every bug we've ever fixed into a property test", "find all implicit invariants, formally prove them or find counterexamples"; the check alone decides done. - when there is no far target.
- why: a few words on the class choice, e.g. "exact spec, test decides" or "design judgement, redo costly".
Plan for up to 128 workers at once when that shortens the job without sacrificing quality. Within host limits,
prefer many small nodes, each specified so exactly that a near-free model does it well
and fast, to a few complex ones. A small node's check is the quick test of its own change; slow checks (the full
suite) wait for a join node downstream that merges its needs, runs them once and fixes what broke. The smallest
releasable piece comes first; a review is a node that needs the node it reviews; one final join needs everything.
Class by total cost: the lead's cost to write a fully specified brief, plus the worker's cost, plus the expected
redo. A cheap model's bad job that must be redone is waste; so is a top model on a mechanical job; so is the lead
spending its own quota on meta work. The lead is almost always the most expensive model, so reading, searching and
measuring that feed a brief (gather the facts for node X, list call sites, measure) are routine nodes whenever their
output can be checked; the lead keeps only the judgement. Near-free routine models take any task that can be
specified exactly (exact files, exact change, a test that decides), and keep being tried on such tasks so their
record grows; judgement-heavy or design work goes to hard; deep (the dearest tier) is picked on purpose only for the
hardest jobs that need the most deep thought and highest intelligence (novel design, hard root causes, the central
mechanism) — never banned and never a default for hard, ordinary or routine. Finishing or follow-up nodes (compile,
fix, test an existing design) are ordinary, never inherited as hard or deep.
Class by what builds on a node too: this is the strategy of the graph. A node whose result most later nodes use, or
whose output decides what they do, is worth a class up and a review node before the rest starts: a mistake there is
redone in every node after it. A leaf nothing builds on goes to the cheapest worker that can pass its check. Aim for
a plan a large team of near-free workers carries, with a few ordinary, the occasional hard and a rare deep node.
The graph is alive: where the work behind a design or fact-finding node cannot be planned until it returns, end that
branch in a lead node `plan-<it>` that needs it; when it returns, the lead has the graph behind it filled in and
records the plan again. Do not guess those nodes now.
%(record)s
"""


def _cells(line): return [c.strip() for c in line.strip().strip("|").split("|")]
def _list(cell): return [] if cell.strip() in ("", "-") else [x.strip() for x in cell.split(",") if x.strip()]
def _brace(x):
    m = re.search(r"\{([^{}]*)\}", x)
    return [y for alt in m.group(1).split(",") for y in _brace(x[:m.start()] + alt.strip() + x[m.end():])] if m else [x]
def _files(cell): return [y for x in re.split(r",(?![^{}]*\})", cell) if x.strip() not in ("", "-") for y in _brace(x.strip())]  # `a/{b,c}.py` is a/b.py and a/c.py
SPLIT = "split the nodes so their files differ, or give the shared edit to one small owner node"
CHAIN = ("sisi: the plan is a chain: %d nodes wait behind %d that can run. Re-plan what is left as a wide graph of small, exactly specified nodes now: `sisi plan brief` "
         "to a hard worker, then `sisi plan --record FILE`. A need is only for a result the node uses; nodes that share a file are split, or run in their own worktrees under one join.")


def _needs(cell):
    """(the ids a needs cell names, {id: what the node uses from it}) from `a, b (what it uses), c`."""
    got = [(i.strip(), store.clean(u)) for i, u in re.findall(r"([^,()]+)(?:\(([^)]*)\))?", "" if cell.strip() == "-" else cell) if i.strip()]
    return [i for i, _ in got], {i: u for i, u in got if u}


def parse(text):
    """(nodes, "") from the table in `text`, or (None, why)."""
    cols, nodes = None, []
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            continue
        c = _cells(line)
        if c and c[0].lower() == "node":
            cols = [x.lower() for x in c]
            if cols[:6] != list(COLS[:6]) or cols[6:] not in ([], ["why"], ["reach"], ["reach", "why"]):
                return None, "the header must be | node | class | needs | branch | files | check | (and optionally | reach | why |)"
        elif cols and not set("".join(c)) <= set("-: "):
            if len(c) != len(cols):
                return None, "row %r has %d cells, the header %d" % (c[0], len(c), len(cols))
            r = dict(zip(cols, c))
            needs, uses = _needs(r["needs"])
            nodes.append({"id": r["node"], "cls": r["class"].lower(), "needs": needs, "branch": r["branch"], **({"uses": uses} if uses else {}),
                          "files": _files(r["files"]), "check": store.clean(r["check"]), "reach": store.clean(r.get("reach", "")), "why": store.clean(r.get("why", ""))})
    return (nodes, "") if nodes else (None, "no table found (a `| node | class | needs | branch | files | check |` header and rows)")


def reach(nodes):
    """{id: every id it needs, directly or not}; None when the needs hold a cycle."""
    by, out, busy = {n["id"]: n for n in nodes}, {}, set()
    def walk(i):
        if i in busy: raise ValueError(i)
        if i not in out:
            busy.add(i)
            out[i] = set(by[i]["needs"]).union(*(walk(j) for j in by[i]["needs"]))
            busy.discard(i)
        return out[i]
    try: return {i: walk(i) for i in by}
    except ValueError: return None


def overlap(a, b):
    a, b = a.strip("/").removeprefix("./"), b.strip("/").removeprefix("./")
    return a == b or b.startswith(a + "/") or a.startswith(b + "/") or fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a)


def beside(r, a, b): return a != b and a not in r[b] and b not in r[a]


def check(nodes, done=(), old=()):
    """The first problem with this plan, or "". Files are compared only between nodes that can still run (not in `done`);
    a need already recorded (a (node, need) pair in `old`) is not asked what it uses."""
    ids, seen = {n["id"] for n in nodes}, set()
    branches = [n["branch"] for n in nodes if n["cls"] != "lead"]
    for n in nodes:
        why = ("node id %r is not [a-z0-9-]{1,30}" % n["id"] if not re.fullmatch(r"[a-z0-9-]{1,30}", n["id"])
               else "node %s appears twice" % n["id"] if n["id"] in seen
               else "node %s has class %r; use one of %s" % (n["id"], n["cls"], ", ".join(CLASSES)) if n["cls"] not in CLASSES
               else "node %s needs %s, which is not a node" % (n["id"], ", ".join(sorted(set(n["needs"]) - ids))) if set(n["needs"]) - ids
               else "" if n["cls"] == "lead"
               else "node %s needs a branch of its own" % n["id"] if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", n["branch"]) or n["branch"].startswith("-")
               else "branch %s is given to more than one node; each worker node gets its own" % n["branch"] if branches.count(n["branch"]) > 1
               else "worker node %s needs files it may change and a check" % n["id"] if not n["files"] or n["check"] in ("", "-") else "")
        if why: return why
        seen.add(n["id"])
    r = reach(nodes)
    if r is None:
        return "the needs hold a cycle"
    by, shares = {n["id"]: n for n in nodes}, lambda a, b: next(((x, y) for x in a["files"] for y in b["files"] if overlap(x, y)), None)
    for a in nodes:
        for b in nodes:
            hit = a["id"] != b["id"] and not {a["id"], b["id"]} & set(done) and shares(a, b)
            if hit and a["id"] < b["id"] and beside(r, a["id"], b["id"]) and not any(n["cls"] != "lead" and {a["id"], b["id"]} <= set(n["needs"]) for n in nodes):
                return ("nodes %s and %s can run at the same time but both may change %s / %s: %s; or let each change it in its own worktree and "
                        "add one join node (a worker's) that needs both, merges them and runs the checks" % (a["id"], b["id"], *hit, SPLIT))
            merges = any(x not in done and beside(r, a["id"], x) and shares(by[x], b) for x in b["needs"])  # b brings a's files together with work done beside a: a join, not a chain link
            if hit and a["id"] in b["needs"] and not merges and (b["id"], a["id"]) not in old and len(b.get("uses", {}).get(a["id"], "").split()) < 3:
                return ("node %s needs %s and both may change %s / %s. A need only to settle a shared file makes a chain: %s. If %s uses what %s produces, "
                        "say what in the needs cell: `%s (what %s uses from it)`" % (b["id"], a["id"], *hit[::-1], SPLIT, b["id"], a["id"], a["id"], b["id"]))
    sinks = [n for n in nodes if not any(n["id"] in m["needs"] for m in nodes)]
    if len(sinks) != 1:
        return "the plan needs exactly one final join that every node leads to; it ends in %d nodes: %s" % (len(sinks), ", ".join(n["id"] for n in sinks))
    return "" if sinks[0]["cls"] == "lead" else "the final join %s must be class lead: the lead brings everything back" % sinks[0]["id"]


def waves(nodes):
    w, by = {}, {n["id"]: n for n in nodes}
    def wave(i): return w[i] if i in w else w.setdefault(i, 1 + max((wave(j) for j in by[i]["needs"]), default=0))
    [wave(n["id"]) for n in nodes]
    return w


def get(s):
    """The session's plan with its state cleaned (a damaged entry counts as not started); None if there is none or it is damaged."""
    p = s.get("plan")
    ok = lambda n: isinstance(n, dict) and all(isinstance(n.get(k), t) for k, t in (("id", str), ("cls", str), ("needs", list), ("branch", str), ("files", list), ("check", str)))
    if not (isinstance(p, dict) and isinstance(p.get("nodes"), list) and p["nodes"] and all(map(ok, p["nodes"]))):
        return None
    ids = {n["id"] for n in p["nodes"]}
    for n in p["nodes"]:
        n["needs"], n["files"] = [x for x in n["needs"] if x in ids], _files(",".join(x for x in n["files"] if isinstance(x, str)))
    p["state"] = {k: v for k, v in p["state"].items() if isinstance(v, dict) and k in ids} if isinstance(p.get("state"), dict) else {}
    return p


def st(p, i): return p["state"].get(i, {}).get("st")


def ready(p):
    """Ids of nodes whose needs are all done and that are neither running nor done, in plan order."""
    return [n["id"] for n in p["nodes"] if st(p, n["id"]) not in ("running", "done") and all(st(p, x) == "done" for x in n["needs"])]


SLOTS = 128  # workers running at once, at most; ready nodes beyond it queue until a slot frees


def dispatch(p):
    """Ready workers to start now and those to start as slots free up, both in plan order."""
    available = set(ready(p))
    workers = [n["id"] for n in p["nodes"] if n["cls"] != "lead" and n["id"] in available]
    free = max(0, SLOTS - sum(v.get("st") == "running" for v in p["state"].values()))
    return workers[:free], workers[free:]


def queued(q):
    return "%d queued. Start %s when a slot opens." % (len(q), q[0])


def node(p, i): return next((n for n in p["nodes"] if n["id"] == i), None)


def after(p):
    """{id: how many nodes not done build on it, directly or not}."""
    r = reach(p["nodes"]) or {}
    return {i: sum(i in r[m["id"]] for m in p["nodes"] if st(p, m["id"]) != "done") for i in r}


def width(p):
    """(the plan's width over the nodes not done, as a line; the nodes most others build on, or ""; the re-plan message when it is a chain, or "")."""
    left = [n for n in p["nodes"] if st(p, n["id"]) != "done"]
    w = waves([dict(n, needs=[x for x in n["needs"] if st(p, x) != "done"]) for n in left])
    now = len(ready(p)) + sum(st(p, n["id"]) == "running" for n in left)
    mix = ", ".join("%s %d" % (c, k) for c in CLASSES if (k := sum(n["cls"] == c for n in left)))
    line = "width: %d running or ready now, widest wave %d, longest path %d of %d nodes left%s" % (
        now, max((list(w.values()).count(k) for k in w.values()), default=0), max(w.values(), default=0), len(left), " (%s)" % mix if mix else "")
    k = after(p)
    key = sorted((n for n in left if n["cls"] != "lead" and k.get(n["id"], 0) >= 3), key=lambda n: -k[n["id"]])[:3]
    return (line, "built on most: %s. What many nodes build on decides them all: class it up, brief it exactly, review it before they start." % ", ".join(
        "%s [%s] by %d" % (n["id"], n["cls"], k[n["id"]]) for n in key) if key else "", CHAIN % (len(left) - now, now) if now <= 1 and len(left) - now >= 4 else "")


def record_line():
    """sisi's own record per class: good of judged, over the last 20 judged jobs of each class."""
    from . import models
    cls = {}
    for r in models.rows(store.read(models.table())):
        c = re.findall(models.CLASS_RE, r[2].lower())
        len(c) == 1 and cls.setdefault(models.short(r[0]), c[0])
    by = {}
    for o in store.records("outcomes.jsonl"):
        w = o.get("model") if isinstance(o.get("model"), str) and o["model"].strip() else o.get("worker")
        c = (cls.get(models.short(w)) if isinstance(w, str) else None) or (o.get("class") if o.get("class") in models.CLASSES else None)
        if o.get("verdict") in ("good", "bad") and c:
            by.setdefault(c, []).append(o["verdict"] == "good")
    parts = ["%s %d/%d good" % (c, sum(by[c][-20:]), len(by[c][-20:])) if by.get(c) else "%s none judged yet" % c for c in models.CLASSES]
    return "record (last 20 judged per class): " + ", ".join(parts)


def show(p):
    rd, now, out = ready(p), time.time(), []
    for n in p["nodes"]:
        v, s = p["state"].get(n["id"], {}), st(p, n["id"])
        t = v.get("since") if type(v.get("since")) in (int, float) else now
        label = ("running (%s, since %s, %d min)" % (v.get("worker"), time.strftime("%H:%M", time.localtime(t)), (now - t) / 60) if s == "running"
                 else "done" if s == "done" else "failed: %s" % v.get("why", "") if s == "failed" and n["id"] in rd else "ready" if n["id"] in rd else "waiting")
        out.append("  %s [%s] %s  needs: %s" % (n["id"], n["cls"], label, ", ".join(n["needs"]) or "-"))
    return out + ["ready: " + (", ".join(rd) or "none")] + [x for x in width(p) if x]


def back(s, i):
    """What the lead is told when node `i` returns: the plan is a living graph, re-assessed at every return."""
    p = get(s)
    return "\n".join(["node %s is back (%s). Re-assess the plan now: does its result add, split, drop or re-class what follows? Fill in what it made plannable as small exact nodes, "
                      "then `sisi plan --record FILE` (done and running nodes keep their state)." % (i, st(p, i)), "ready: " + (", ".join(ready(p)) or "none")] + [x for x in width(p) if x])


def _sum(text): return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
_chore_path = lambda cid: os.path.join(store.STATE, "chores", cid + ".txt") if re.fullmatch(r"[0-9a-f]{8}", cid or "") else ""


def issue(name, text, cwd=None):
    """Print a chore brief with a one-time id and record it in this session: one delegation carrying its first line (or the full text) may go without a plan."""
    cid, text = os.urandom(4).hex(), text.strip()
    text = "sisi chore: %s %s\n%s" % (name, cid, text.split("\n", 1)[1] if "\n" in text else "") if text.startswith("sisi chore:") else "sisi chore: %s %s\n%s" % (name, cid, text)
    store.write(_chore_path(cid), text + "\n")
    if sid := store.current_session(cwd):
        with store.session(sid) as s:
            s["chores"] = (s["chores"] if isinstance(s.get("chores"), list) else [])[-9:] + [[name, _sum(text), len(text), cid]]
    print(text)


def chore(args):  # `sisi chore show ID`: print the brief printed under this one-time id (any session may read it)
    if len(args) == 2 and args[0] == "show" and (text := store.read(_chore_path(args[1])) if _chore_path(args[1]) else ""):
        return print(text, end="") or 0
    return print("sisi chore: no brief with id %r: print the brief again (`sisi plan brief`, `sisi models research` or `sisi rules organize`)." % (args[1] if len(args) > 1 else "")) or 1


def run(args, cwd=None):
    sid = store.current_session(cwd)
    if args == ["brief"]:
        d = {}
        if sid:
            with store.session(sid) as s:
                d = s.get("done") or {}
        if not d:
            return print('sisi plan: record done first (`sisi done --goal ... --check ... --next ...`); the planning brief is built from it.') or 1
        return issue("plan", BRIEF % {"goal": d["goal"], "next": d["next"], "record": "sisi's " + record_line(),
                                      "checks": "\n".join("  %d. %s" % (i, c["text"]) for i, c in enumerate(d["checks"], 1))}, cwd) or 0
    if len(args) == 2 and args[0] == "--record":
        nodes, why = parse(store.read(args[1]))
        with store.session(sid) if sid else contextlib.nullcontext({}) as s:
            old, new = get(s) or {"nodes": [], "state": {}}, {n["id"]: n for n in nodes or []}
            same = lambda i: i in new and all(node(old, i).get(k) == new[i].get(k) for k in ("cls", "branch", "files", "check"))  # the work itself is unchanged
            keep = {i for i, v in old["state"].items() if v.get("st") == "running" or node(old, i) == new.get(i) or (v.get("st") == "done" and same(i))}
            why = why or check(nodes, {i for i in keep if st(old, i) == "done"}, {(n["id"], x) for n in old["nodes"] for x in n["needs"]}) or ("" if sid else "no session; run this from the agent's session")
            moved = [i for i, v in old["state"].items() if v.get("st") == "running" and (i not in new or new[i]["branch"] != node(old, i)["branch"])]
            why = why or (moved and "node %s is running: keep its id and branch in the new plan, or judge it first" % moved[0])
            if why:
                return print("sisi plan: %s. Nothing was recorded." % why) or 1
            s["plan"] = p = {"nodes": nodes, "state": {i: v for i, v in old["state"].items() if i in keep and i in new}}
        w = waves(nodes)
        print("plan recorded: %d nodes, critical path %d wave(s)." % (len(nodes), max(w.values())))
        for k in range(1, max(w.values()) + 1):
            print("  wave %d: %s" % (k, ", ".join("%s (%s%s)" % (n["id"], n["cls"], ": " + n["why"] if n["why"] else "") for n in nodes if w[n["id"]] == k)))
        rd = ready(p)
        go, q = dispatch(p)
        mine = [i for i in rd if node(p, i)["cls"] == "lead"]
        go and print("dispatch wave 1 now, all in one message: %s  (`sisi pick --node ID` for each, up to %d run at once within host limits)" % (", ".join(go), SLOTS))
        q and print(queued(q))
        mine and print("yours to do now: %s" % ", ".join(mine))
        print("\n".join(x for x in (*width(p), record_line()) if x))
        return 0
    if len(args) == 3 and args[0] in ("--done", "--fail") and len(args[2].split()) >= 3 and sid:
        with store.session(sid) as s:
            p = get(s)
            n = node(p, args[1]) if p else None
            why = ("no node %r in the plan" % args[1] if not n else "node %s is running: only its worker's verdict closes or reopens it (`sisi judge WORKER good|bad \"<why>\"`)" % args[1]
                   if st(p, args[1]) == "running" else "")
            if why:
                return print("sisi plan: %s." % why) or 1
            p["state"][args[1]] = {"st": "done", "evidence": store.clean(args[2])} if args[0] == "--done" else {"st": "failed", "why": store.clean(args[2])}
            print("\n".join(show(p)[:-len([x for x in width(p) if x]) - 1] + [back(s, args[1])]))
        return 0
    if not args:
        p = None
        if sid:
            with store.session(sid) as s: p = get(s)
        return print("\n".join(show(p)) if p else "no plan recorded. `sisi plan brief` prints the brief for a planning worker; `sisi plan --record FILE` records its table.") or 0
    return print(USAGE) or 1


why_not = lambda p, i: "already " + st(p, i) if st(p, i) in ("running", "done") else "needs not done: " + ", ".join(x for x in node(p, i)["needs"] if st(p, x) != "done")


def for_pick(args, cwd=None):
    """`sisi pick --node ID [rest]` as (the class pick's args, the node id), or (None, None) after saying why."""
    i, sid, p = (args[1] if len(args) > 1 else ""), store.current_session(cwd), None
    if sid:
        with store.session(sid) as s:
            p = get(s)
    n = node(p, i) if p else None
    why = ("no plan is recorded: `sisi plan brief`, then `sisi plan --record FILE`" if not p else "no node %r in the plan" % i if not n
           else "node %s is the lead's own: do it and run `sisi plan --done %s \"<evidence>\"`" % (i, i) if n["cls"] == "lead"
           else "node %s is not ready (%s)" % (i, why_not(p, i)) if i not in ready(p) else "")
    if why: return print("sisi pick: %s." % why) or (None, None)
    return [n["cls"]] + args[2:] + ["--branch", n["branch"]], i


def attach(args, cwd=None):
    """Record that a job already running (continued with a message, which no hook sees) does a node; a pick for it is withdrawn."""
    from . import models
    if len(args) != 4 or args[2] != "--started" or not args[3].strip():
        return print('usage: sisi pick --node ID --started "<the running worker\'s model id, or a job id>"') or 1
    if for_pick(args[:2], cwd)[1] is None: return 1
    hits = models.named(args[3])
    i, w = args[1], models.short(hits[0][0] if len(hits) == 1 else args[3])
    with store.session(store.current_session(cwd)) as s:
        q = s["pending"] if isinstance(s.get("pending"), dict) else {}
        for other, picks in q.items():
            for m in [m for m in picks if isinstance(m, dict) and m.get("node") == i]:
                picks.remove(m)
                other in s.get("picked", []) and s["picked"].remove(other)
        s["pending"] = {**q, w: q.get(w, []) + [{"node": i, "branch": node(get(s), i)["branch"]}]}
        s.setdefault("picked", []).insert(0, w)
        models.claim(s, w, node=i)  # from here on it is a delegation like one the hooks saw
        s["delegations_since"] = s.get("delegations_since", 0) + 1
        s.pop("paused", None)
        start(s, i, w, s["starts"][w][-1])
    print('node %s is running on %s. When it reports: `sisi judge %s good|bad|floor|out "<why>" --node %s`\n%s' % (i, w, w, i, header(get(s), i)))
    return 0


def header(p, i, limit=None):
    return "\n".join(["paste at the top of the brief (its first line):", "sisi node: " + i, "branch: %s (its own worktree and build folder)" % (n := node(p, i))["branch"],
                      "may change: " + (", ".join(n["files"]) or "nothing"), "check: " + n["check"],
                      "reach: " + (n.get("reach") or "-"), REACH_LINE, "time limit: %s minutes" % (limit or store.config()["worker_minutes"]),
                      *(["built on by: %d later nodes; what you make decides theirs, so get it right and report any doubt" % k] if (k := after(p).get(i, 0)) >= 3 else []),
                      "needs done: " + (", ".join("%s on %s (%s)" % (x, node(p, x)["branch"], p["state"].get(x, {}).get("evidence", "")) for x in n["needs"]) or "-")])


def start(s, i, worker, t):
    if (p := get(s)) and node(p, i):
        p["state"][i] = {"st": "running", "worker": worker, "since": t}


def judged(s, worker, t, verdict):
    """A verdict on a worker's job moves the node that job started, matched by worker and start: good to done, bad or out back to ready."""
    p = get(s)
    hit = next((i for i, v in p["state"].items() if v.get("st") == "running" and v.get("worker") == worker and v.get("since") == t), None) if p and t is not None else None
    if hit:
        p["state"][hit] = {"st": "done", "evidence": "judged good"} if verdict == "good" else {"st": "failed", "why": "judged " + verdict}
    return hit


def starts(brief, shell):
    """Where the brief's lines may begin: its first non-empty line, or for a shell command any line (its first is the launcher)."""
    out, at = [], 0
    for line in brief.splitlines(True):
        line.strip() and out.append(at + len(line) - len(line.lstrip()))
        at += len(line)
    return out if shell else out[:1]


def _unread(line):
    """Why a handoff line does not read as a node line."""
    m = re.match(r"\W{0,6}sisi node:\s*(\S*)", line, re.I)
    if not m:
        return "it does not start with `sisi node:`" if line else "the handoff has no text"
    if not (i := m.group(1).rstrip(".,;:")):
        return "no id follows `sisi node:`"
    bad = "".join(dict.fromkeys(re.sub(r"[a-z0-9-]", "", i, flags=re.I)))
    return "the id `%s` %s" % (i[:100], "has characters outside [a-z0-9-]: `%s`" % bad[:20] if bad else "is %d characters long; an id has at most 30" % len(i))


def deny(s, brief, shell=False):
    """(why this delegation strays from the plan or "", the plan node it starts, the index of the issued chore it spends)."""
    p, at = get(s), starts(brief, shell)
    lines = [brief[i:].split("\n", 1)[0].strip() for i in at]
    line = lambda rx: next((m for x in lines if (m := rx.match(x))), None)
    tried = next((x for x in lines if re.match(r"\W{0,6}sisi (node|chore):", x, re.I)), lines[0] if lines else "")
    got = lambda m: ' Your line: "%s"' % (x if len(x := m.string if m else tried) <= 100 else x[:100] + "...")
    chores, c = (s["chores"] if isinstance(s.get("chores"), list) else []), line(CHORE_LINE)
    if c:
        name, cid = c.group(1), c.group(2)
        hit = next((k for k, x in enumerate(chores) if isinstance(x, list) and len(x) == 4 and x[0] == name and x[3] == cid and type(x[2]) is int
                    and (any(_sum(brief[i:i + x[2]]) == x[1] for i in at) or any(len(brief) - i < x[2] for i in at))), None)
        return ("", None, hit) if hit is not None else (("sisi: this `sisi chore: %s` brief is not one sisi printed in this session (a wrong, reused or other-session id). Fix: print the chore's brief again with `%s` and delegate just its first line plus \"Run `sisi chore show %s` and do what it says\"." % (name, CHORE_CMD.get(name, "sisi plan brief`, `sisi models research` or `sisi rules organize"), cid or "<id>") + got(c)), None, None)
    if not p:
        return ("sisi: no plan is recorded. Fix: before handing out work, plan it: `sisi plan brief` prints the brief for a hard planning worker "
                "(it carries its `sisi chore: plan` line), then `sisi plan --record FILE`." + got(None)), None, None
    m = line(NODE_LINE)
    i = m.group(1).lower() if m else None
    n = node(p, i) if i else None
    rd = ", ".join(ready(p)) or "none"
    why = ("sisi: the brief's first line must be `sisi node: ID`, but %s. Fix: pick with `sisi pick --node ID` and paste the header it prints at the top "
           "(the rest of the brief may follow it, or stay in a file it names). Ready: %s." % (_unread(tried), rd) if not m
           else "sisi: the brief names node %s, which is not in the plan. Nearest ids: %s. Fix: put one of the plan's ids on the first line (`sisi plan` shows them). Ready: %s."
           % (i, ", ".join(difflib.get_close_matches(i, [x["id"] for x in p["nodes"]], 3, 0)), rd) if not n
           else "sisi: node %s is the lead's own. Fix: do it yourself and run `sisi plan --done %s \"<evidence>\"`." % (i, i) if n["cls"] == "lead"
           else "sisi: node %s is not ready (%s). Fix: hand out a ready node, or this one once it is ready. Ready now: %s (`sisi plan` shows all)." % (i, why_not(p, i), rd)
           if i not in ready(p) else "")
    return why and why + got(m), (None if why else i), None


def concurrent(s, i):
    """Can this worker node run at the same time as another worker node?"""
    p = get(s)
    r = reach(p["nodes"]) if p else None
    return bool(r) and any(n["cls"] != "lead" and beside(r, i, n["id"]) for n in p["nodes"])


def gate(s):
    """End of turn: the ready worker nodes not started, as a message, or ""."""
    p = get(s)
    go, q = dispatch(p) if p else ([], [])
    if go:
        return "sisi: nodes %s are ready and not started: pick and dispatch them now in one message, up to the host's cap (%s).%s" % (
            ", ".join(go), " ".join("`sisi pick --node %s`" % i for i in go), " " + queued(q) if q else "")
    if p and not p.get("told") and width(p)[2]:  # once per recorded plan: the gate helps, it does not nag
        p["told"] = 1
        return width(p)[2]
    return ""
