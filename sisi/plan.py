"""The plan: a dependency graph of the pieces of one piece of work, recorded before anything is handed out.

Each node says what it needs first, its own branch, the files it may change and its check; one join brings everything
back. The hooks hold the lead to it: no delegation outside the plan or out of order, no turn ending while a node is
ready and not started. The plan lives in the session state and closes with the piece of work."""
import fnmatch, json, re, time
from . import store

CLASSES = ("routine", "ordinary", "hard", "lead")
COLS = ("node", "class", "needs", "branch", "files", "check", "why")
NODE_LINE = re.compile(r"(?im)^\W{0,6}sisi node:\s*([a-z0-9-]{1,30})\b")
CHORE_LINE = re.compile(r"(?im)^\W{0,6}sisi chore:\s*\S")
USAGE = ('usage: sisi plan | sisi plan --record FILE | sisi plan brief | sisi plan --done ID "<evidence>" | sisi plan --fail ID "<why>"\n'
         "  FILE holds one markdown table: | node | class | needs | branch | files | check | why |  (why is optional)")

BRIEF = """sisi chore: plan
You are a worker. Do this task yourself; do not delegate it further.

Plan this piece of work as a dependency graph for an engineering lead who hands each node to a worker. Read the
code you need; change nothing.

Goal: %(goal)s
Checks that decide success:
%(checks)s
Next: %(next)s

Answer with exactly one markdown table and nothing else:
| node | class | needs | branch | files | check | why |
- node: a short id, [a-z0-9-], at most 30 characters, unique.
- class: routine, ordinary, hard, or lead (done by the lead itself: the final join, and judgement only it can make).
- needs: the node ids that must be done first, comma-separated, or -.
- branch: its own git branch (each worker node gets its own worktree and build folder); - for a lead node.
- files: the paths, folders or globs it may change, comma-separated (- for none). Nodes that can run at the same
  time must have disjoint files.
- check: how its result is proven, a check that can fail.
- why: a few words on the class choice, e.g. "exact spec, test decides" or "design judgement, redo costly".
Shape: maximize parallelism (as many nodes in each wave as the work allows); the smallest piece that can be released
on its own comes first; reviews are nodes of their own (a review needs the node it reviews); exactly one final node,
the join, needs everything and brings it back together.
Class by total cost: the lead's cost to write a fully specified brief, plus the worker's cost, plus the expected
redo. A cheap model's bad job that must be redone is waste; so is a top model on a mechanical job; so is the lead
spending its own quota on meta work. The lead is almost always the most expensive model, so reading, searching and
measuring that feed a brief (gather the facts for node X, list call sites, measure) are routine nodes whenever their
output can be checked; the lead keeps only the judgement. Near-free routine models take any task that can be
specified exactly (exact files, exact change, a test that decides), and keep being tried on such tasks so their
record grows; judgement-heavy or design work goes straight to hard.
%(record)s
"""


def _cells(line): return [c.strip() for c in line.strip().strip("|").split("|")]
def _list(cell): return [] if cell.strip() in ("", "-") else [x.strip() for x in cell.split(",") if x.strip()]


def parse(text):
    """(nodes, "") from the table in `text`, or (None, why)."""
    cols, nodes = None, []
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            continue
        c = _cells(line)
        if c and c[0].lower() == "node":
            cols = [x.lower() for x in c]
            if cols[:6] != list(COLS[:6]) or cols[6:] not in ([], ["why"]):
                return None, "the header must be | node | class | needs | branch | files | check | (and optionally | why |)"
        elif cols and not set("".join(c)) <= set("-: "):
            if len(c) != len(cols):
                return None, "row %r has %d cells, the header %d" % (c[0], len(c), len(cols))
            r = dict(zip(cols, c))
            nodes.append({"id": r["node"], "cls": r["class"].lower(), "needs": _list(r["needs"]), "branch": r["branch"],
                          "files": _list(r["files"]), "check": store.clean(r["check"]), "why": store.clean(r.get("why", ""))})
    return (nodes, "") if nodes else (None, "no table found (a `| node | class | needs | branch | files | check |` header and rows)")


def reach(nodes):
    """{id: every id it needs, directly or not}; None when the needs hold a cycle."""
    by, out = {n["id"]: n for n in nodes}, {}
    def walk(i, path):
        if i in path:
            return None
        if i not in out:
            acc = set()
            for j in by[i]["needs"]:
                r = walk(j, path | {i})
                if r is None:
                    return None
                acc |= r | {j}
            out[i] = acc
        return out[i]
    return out if all(walk(i, frozenset()) is not None for i in by) else None


def overlap(a, b):
    a, b = a.strip("/").removeprefix("./"), b.strip("/").removeprefix("./")
    return a == b or b.startswith(a + "/") or a.startswith(b + "/") or fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a)


def check(nodes):
    """The first problem with this plan, or ""."""
    ids = [n["id"] for n in nodes]
    for n in nodes:
        if not re.fullmatch(r"[a-z0-9-]{1,30}", n["id"]):
            return "node id %r is not [a-z0-9-]{1,30}" % n["id"]
        if ids.count(n["id"]) > 1:
            return "node %s appears twice" % n["id"]
        if n["cls"] not in CLASSES:
            return "node %s has class %r; use one of %s" % (n["id"], n["cls"], ", ".join(CLASSES))
        if miss := [x for x in n["needs"] if x not in ids]:
            return "node %s needs %s, which is not a node" % (n["id"], ", ".join(miss))
        if n["cls"] != "lead" and (not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", n["branch"]) or n["branch"].startswith("-")):
            return "node %s needs a branch of its own" % n["id"]
    branches = [n["branch"] for n in nodes if n["cls"] != "lead"]
    if dup := sorted({b for b in branches if branches.count(b) > 1}):
        return "branch %s is given to more than one node; each worker node gets its own" % dup[0]
    r = reach(nodes)
    if r is None:
        return "the needs hold a cycle"
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            if a["id"] not in r[b["id"]] and b["id"] not in r[a["id"]]:
                hit = next(((x, y) for x in a["files"] for y in b["files"] if overlap(x, y)), None)
                if hit:
                    return "nodes %s and %s can run at the same time but both may change %s / %s: make the files disjoint or make one need the other" % (a["id"], b["id"], *hit)
    sinks = [n["id"] for n in nodes if not any(n["id"] in m["needs"] for m in nodes)]
    if len(sinks) != 1:
        return "the plan needs exactly one final join that every node leads to; it ends in %d nodes: %s" % (len(sinks), ", ".join(sinks))
    return ""


def waves(nodes):
    w, by = {}, {n["id"]: n for n in nodes}
    def wave(i): return w[i] if i in w else w.setdefault(i, 1 + max((wave(j) for j in by[i]["needs"]), default=0))
    [wave(n["id"]) for n in nodes]
    return w


def ready(p):
    """Ids of nodes whose needs are all done and that are neither running nor done, in plan order."""
    st = p.get("state") or {}
    done = {i for i, v in st.items() if v.get("st") == "done"}
    return [n["id"] for n in p["nodes"] if st.get(n["id"], {}).get("st") not in ("running", "done") and set(n["needs"]) <= done]


def node(p, i): return next((n for n in p["nodes"] if n["id"] == i), None)


def record_line():
    """sisi's own record per class: good of judged, over the last 20 judged jobs of each class."""
    from . import models
    cls = {}
    for r in models.rows(store.read(models.table())):
        c = re.findall(r"routine|ordinary|hard", r[2].lower())
        len(c) == 1 and cls.setdefault(models.short(r[0]), c[0])
    by = {}
    for o in store.records("outcomes.jsonl"):
        w = o.get("model") if isinstance(o.get("model"), str) and o["model"].strip() else o.get("worker")
        if o.get("verdict") in ("good", "bad") and isinstance(w, str) and (c := cls.get(models.short(w))):
            by.setdefault(c, []).append(o["verdict"] == "good")
    parts = ["%s %d/%d good" % (c, sum(by[c][-20:]), len(by[c][-20:])) if by.get(c) else "%s none judged yet" % c for c in CLASSES[:3]]
    return "record (last 20 judged per class): " + ", ".join(parts)


def show(p):
    st, rd, now = p.get("state") or {}, ready(p), time.time()
    out = []
    for n in p["nodes"]:
        v = st.get(n["id"], {})
        s = v.get("st")
        label = ("running (%s, since %s, %d min)" % (v.get("worker"), time.strftime("%H:%M", time.localtime(v.get("since", now))), (now - v.get("since", now)) / 60)
                 if s == "running" else "done" if s == "done" else "failed: %s" % v.get("why", "") if s == "failed" and n["id"] in rd
                 else "ready" if n["id"] in rd else "waiting")
        out.append("  %s [%s] %s  needs: %s" % (n["id"], n["cls"], label, ", ".join(n["needs"]) or "-"))
    return out + ["ready: " + (", ".join(rd) or "none")]


def run(args, cwd=None):
    sid = store.current_session(cwd)
    if args == ["brief"]:
        if not sid:
            return print("sisi plan: no session; run this from the agent's session.") or 1
        with store.session(sid) as s:
            d = s.get("done") or {}
        if not d:
            return print('sisi plan: record done first (`sisi done --goal ... --check ... --next ...`); the planning brief is built from it.') or 1
        return print(BRIEF % {"goal": d["goal"], "next": d["next"], "record": "sisi's " + record_line(),
                              "checks": "\n".join("  %d. %s" % (i, c["text"]) for i, c in enumerate(d["checks"], 1))}) or 0
    if len(args) == 2 and args[0] == "--record":
        nodes, why = parse(store.read(args[1]))
        why = why or check(nodes)
        if why:
            return print("sisi plan: %s. Nothing was recorded." % why) or 1
        if not sid:
            return print("sisi plan: no session; run this from the agent's session. Nothing was recorded.") or 1
        with store.session(sid) as s:
            old = s.get("plan") if isinstance(s.get("plan"), dict) else {}
            keep = {n["id"] for n in nodes if node(old, n["id"]) == n} if old.get("nodes") else set()
            s["plan"] = p = {"nodes": nodes, "state": {i: v for i, v in (old.get("state") or {}).items() if i in keep}}
        w = waves(nodes)
        print("plan recorded: %d nodes, critical path %d wave(s)." % (len(nodes), max(w.values())))
        for k in range(1, max(w.values()) + 1):
            print("  wave %d: %s" % (k, ", ".join("%s (%s%s)" % (n["id"], n["cls"], ": " + n["why"] if n["why"] else "") for n in nodes if w[n["id"]] == k)))
        rd = ready(p)
        go, mine = [i for i in rd if node(p, i)["cls"] != "lead"], [i for i in rd if node(p, i)["cls"] == "lead"]
        go and print("dispatch wave 1 now, all in one message: %s  (`sisi pick --node ID` for each)" % ", ".join(go))
        mine and print("yours to do now: %s" % ", ".join(mine))
        print(record_line())
        return 0
    if len(args) == 3 and args[0] in ("--done", "--fail") and len(args[2].split()) >= 3:
        if not sid:
            return print("sisi plan: no session.") or 1
        with store.session(sid) as s:
            p = s.get("plan") if isinstance(s.get("plan"), dict) else None
            if not p or not node(p, args[1]):
                return print("sisi plan: no node %r in the plan." % args[1]) or 1
            p.setdefault("state", {})[args[1]] = {"st": "done" if args[0] == "--done" else "failed", ("evidence" if args[0] == "--done" else "why"): store.clean(args[2])}
            print("\n".join(show(p)))
        return 0
    if not args:
        p = None
        if sid:
            with store.session(sid) as s:
                p = s.get("plan") if isinstance(s.get("plan"), dict) else None
        if not p:
            return print("no plan recorded. `sisi plan brief` prints the brief for a planning worker; `sisi plan --record FILE` records its table.") or 0
        return print("\n".join(show(p))) or 0
    print(USAGE)
    return 1


def for_pick(args, cwd=None):
    """`sisi pick --node ID [rest]` as (the class pick's args, the node id), or (None, None) after saying why."""
    i, sid = (args[1] if len(args) > 1 else ""), store.current_session(cwd)
    p = None
    if sid:
        with store.session(sid) as s:
            p = s.get("plan") if isinstance(s.get("plan"), dict) else None
    n = node(p, i) if p else None
    why = ("no plan is recorded: `sisi plan brief`, then `sisi plan --record FILE`" if not p else "no node %r in the plan" % i if not n
           else "node %s is the lead's own: do it and run `sisi plan --done %s \"<evidence>\"`" % (i, i) if n["cls"] == "lead"
           else "node %s is not ready (%s)" % (i, (p.get("state") or {}).get(i, {}).get("st") or "needs not done: " + ", ".join(
               x for x in n["needs"] if (p.get("state") or {}).get(x, {}).get("st") != "done")) if i not in ready(p) else "")
    if why:
        print("sisi pick: %s." % why)
        return None, None
    return [n["cls"]] + args[2:] + ["--branch", n["branch"]], i


def header(p, i):
    n, st = node(p, i), p.get("state") or {}
    return "\n".join(["paste at the top of the brief:", "sisi node: " + i, "branch: %s (its own worktree and build folder)" % n["branch"],
                      "may change: " + (", ".join(n["files"]) or "nothing"), "check: " + n["check"],
                      "needs done: " + (", ".join("%s (%s)" % (x, st.get(x, {}).get("evidence", "")) for x in n["needs"]) or "-")])


def start(s, i, worker, t):
    p = s.get("plan")
    if isinstance(p, dict) and node(p, i):
        p.setdefault("state", {})[i] = {"st": "running", "worker": worker, "since": t}


def judged(s, worker, t, verdict):
    """A verdict on a worker's job moves its node: good to done, bad or out back to ready."""
    p = s.get("plan")
    if not isinstance(p, dict):
        return
    st = p.get("state") or {}
    mine = sorted((v.get("since", 0), i) for i, v in st.items() if v.get("st") == "running" and v.get("worker") == worker)
    hit = next((i for since, i in mine if since == t), mine[0][1] if mine else None)
    if hit:
        st[hit] = {"st": "done", "evidence": "judged good"} if verdict == "good" else {"st": "failed", "why": "judged " + verdict}


def deny(s, brief, chore):
    """Why this delegation is outside the plan, or "" (the node id it starts is returned too)."""
    p = s.get("plan") if isinstance(s.get("plan"), dict) else None
    if chore:
        return "", None
    if not p:
        return ("sisi: no plan is recorded. Before handing out work, plan it: `sisi plan brief` prints the brief for a hard planning worker "
                "(that delegation carries its `sisi chore: plan` line), then `sisi plan --record FILE`. Housekeeping briefs sisi prints carry a `sisi chore: <name>` line."), None
    m = NODE_LINE.search(brief)
    if not m:
        return "sisi: this brief names no plan node. Pick with `sisi pick --node ID` and paste the header it prints (its first line is `sisi node: ID`) at the top of the brief. Ready: %s." % (", ".join(ready(p)) or "none"), None
    i = m.group(1)
    if not node(p, i):
        return "sisi: the brief names node %s, which is not in the plan (`sisi plan` shows it)." % i, None
    if node(p, i)["cls"] == "lead":
        return "sisi: node %s is the lead's own; do it yourself and run `sisi plan --done %s \"<evidence>\"`." % (i, i), None
    if i not in ready(p):
        st = (p.get("state") or {}).get(i, {}).get("st")
        return "sisi: node %s is not ready (%s). Ready now: %s (`sisi plan` shows all)." % (i, "already " + st if st else "needs not done: " + ", ".join(
            x for x in node(p, i)["needs"] if (p.get("state") or {}).get(x, {}).get("st") != "done"), ", ".join(ready(p)) or "none"), None
    return "", i


def gate(s):
    """End of turn: the ready nodes not started, as a message, or ""."""
    p = s.get("plan") if isinstance(s.get("plan"), dict) else None
    if not p:
        return ""
    rd = ready(p)
    go = [i for i in rd if node(p, i)["cls"] != "lead"]
    if go:
        return "sisi: nodes %s are ready and not started: pick and dispatch them all now in one message (%s)." % (
            ", ".join(go), " ".join("`sisi pick --node %s`" % i for i in go))
    if rd:
        return "sisi: node %s is yours and ready: %s. Do it, then `sisi plan --done %s \"<evidence>\"`." % (rd[0], node(p, rd[0])["check"], rd[0])
    return ""
