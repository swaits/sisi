"""The models table: which workers this person can delegate to, what each is good at and what it costs."""
import fcntl, json, math, os, re, sys, time
from . import rules, store

ASK_FRESH = ("which providers and models from the shipped baseline table below are usable on this machine, how to call each, and what each costs here; map them to whatever providers this user has",
             "Reuse the shipped baseline table below for class (`use for`), baseline score, benchmarks, list price, and public good-at/bad-at — do not re-research them online. Combine them with our own judged record below, which outranks a benchmark.",
             "Use the baseline score to decide which models truly perform at a class; then choose and order by efficiency (step 3).")
ASK_STALE = ("which AI models this machine can delegate work to, what each is good at and what it costs",
             "What each is good at. Use current public software-engineering benchmarks and the maker's own description (search the web), then our own record below, which outranks a benchmark.",
             "Only the newest version of each model belongs in the table. A smaller or faster variant is a different model. Then choose and order by efficiency (step 3).")
EXTRA_SHARED = ("\nThen a second, separately marked section starting on its own line with `=== Shared models ===`, followed by `researched YYYY-MM-DD` on its first line and a baseline ranking table "
                "(`| model | maker | class | score | released | list price | benchmarks | good at, bad at |`) with one row per model (keyed by model id, never provider route), sorted by class then score descending, "
                "holding only shared public facts (no plans, allowances, availability, judged records, or personal notes).\n")

RESEARCH = """sisi chore: models research
You are a worker. Do this task yourself; do not delegate it further.

Find out %(intro)s, and write the personal table an engineering lead will route by.

1. What is there: every provider (the account or plan a call draws its allowance or bill from) the host's delegation
   tool can start, and each one every AI coding tool on PATH routes to (run its auth/provider list and model list; a
   second plan behind one tool is a separate provider). Do not log in, change a setting or run a paid task.
2. %(step2)s
3. Efficiency: how much work at its class one unit of this person's allowance or money buys. The `efficiency` cell
   quotes the provider's own published allowance or price for that model with the plan/pricing page URL (or
   "measured: ..." from our record), and its quota windows exactly as `5h: N req; week: N req; month: N req` (`req`
   only when N counts requests; else name the unit). sisi spreads delegations by these so no plan runs dry early.
   Most efficient means cheapest among models within one point of the class's best score, so a tie never goes to the
   dearer model. Among them keep the one whose allowance goes furthest (flat plan: most requests per window; per use:
   lowest cost per benchmark task): at most one row per provider per class; drop the rest. The dearest tier is its own
   class, deep: the lead picks it on purpose for the hardest jobs that need the most deep thought and highest
   intelligence (novel design, hard root causes, the central mechanism); it is never banned and never a default for
   hard, ordinary or routine.
   Notes hold `usage: <the read-only command or page that shows current usage>` where one exists.
4. %(step4)s
5. What the person has said, below, stands exactly and outranks all of this: it is not yours to change.

Answer with exactly this and nothing else. First a markdown table of at most 40 rows, at most one row per provider
per class, ordered within each class most efficient first (the wheel weights by row order), with these columns:
| worker | provider | maker | how to call it | use for | cost | efficiency | good at, bad at | notes |
"provider" names the account or plan as the person knows it. "maker" is the company or lab that trained the model, lower case, one word. "use for" is exactly one of: routine,
ordinary, hard, deep. It is the model's capability class, not a list of tasks it could do. Routine is the small, fast,
cheap tier (the level of a maker's smallest current model); ordinary is the mid tier (a maker's main everyday
model); hard is the top everyday tier (a maker's strong model for judgement and design); deep is the dearest tier for
the hardest jobs needing the most deep thought and highest intelligence (never a default for hard, ordinary or routine).
Place each model by comparing it with its peers from
other makers (benchmarks and the maker's own positioning), so that every class holds models of like strength from
several makers. A model that seems to fit two classes goes in the lower one only if it truly performs at that
level, never in both. "how to call it" is exact: the host delegation tool's provider and model id (T3 Code's
delegate_task); the host's subagent model name where it has subagents; the full command line with <brief> where
the brief goes only for a worker the host's tool cannot reach. Do not say in the notes whether a worker is
available: `sisi judge WORKER out "<message>"` takes a worker that hit a limit off the wheel for a while, and
sisi tries it again by itself.
Then one line starting "Fallback order:" that says who takes over when a worker is out, level by level.
%(extra)s
=== Shipped baseline table ===
%(shared)s

=== The table now ===
%(table)s

=== What the person has said ===
%(owner)s

=== How delegations went here, newest last ===
%(outcomes)s
"""
REFRESH = "ask the host for every model its delegation tool can start, save its raw answer to a file and run `sisi models offered < FILE`."
OFFERED = """sisi chore: models offered
You are a worker. Do this task yourself; do not delegate it further.

Below is the host's raw list of the models it offers, and the researched table. Write one table row per offered model (at most 80)
in the table's columns (| worker | provider | maker | how to call it | use for | cost | efficiency | good at, bad at | notes |). A known model: copy
its row, with "how to call it" replaced by the exact dispatch from the list. An unknown model: a provisional row (provider, maker, use for
exactly one of routine|ordinary|hard|deep as a guess, the dispatch, notes starting `new: <one-line reason for the class>`). Skip any provider the list marks
disabled or unable to run child tasks. An id like default that names no specific model is never a row. Never invent an id: each worker id must appear verbatim in the list and in its dispatch. Write the table to a
file and run `sisi models offered --record FILE`.

=== The table now ===
%s

=== Offered by this harness ===
%s
"""
ASK = ("In the background, delegate just the first line of the output of `sisi models research` plus \"Run `sisi chore show <id>` and do what it says\" "
       "to a hard-class worker that can search the web (`sisi pick hard`: choosing models well pays for itself) and record its answer with `sisi models research --record FILE`.")


def table(): return store.data("models.md")
def shared_canon(): return os.path.join(store.ROOT, "canon", "models.md")
def shared_store(): return store.data("models-shared.md")


def _shared_date(text):
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", (text.splitlines() or [""])[0])
    try:
        return (m.group(1), time.mktime(time.strptime(m.group(1), "%Y-%m-%d"))) if m else ("", None)
    except ValueError:
        return "", None


def sync_shared(cwd=None):
    """In the sisi repo itself, copy the store's models-shared.md into canon/models.md if it is newer."""
    top = store.git(["rev-parse", "--path-format=absolute", "--show-toplevel"], cwd or os.getcwd())[1].rstrip("\r\n")
    canon, src = shared_canon(), shared_store()
    if (not top or os.path.realpath(top) != os.path.realpath(store.ROOT) or not os.path.isfile(src)
            or store.ROOT.startswith(os.path.realpath(os.path.join(store.LIB, "releases")) + os.sep)):
        return False
    s_text, c_text = store.read(src), store.read(canon)
    s_date, c_date = _shared_date(s_text)[0], _shared_date(c_text)[0]
    if not s_date or (c_date and (s_date < c_date or (s_date == c_date and os.path.getmtime(src) <= os.path.getmtime(canon)))):
        return False
    s_text != c_text and store.write(canon, s_text)
    return True


def age_days():
    try: return (time.time() - os.path.getmtime(table())) / 86400.0
    except OSError: return None


def _has(raw, i): return bool(i) and bool(re.search(r"(?<![^\s\"'`,\[\]{}<>|=/])%s(?![^\s\"'`,\[\]{}<>|=])" % re.escape(i), raw))
def offered(ext): return store.data("offered", store.harness() + "." + ext)


def wheel():
    """(text, why): the rows to pick from, only models this harness offers (its saved raw list is the truth, the table a hint);
    why is set when there is no list, it is old, or no row is offered."""
    raw, age = store.read(offered("txt")), 1e9
    try: age = (time.time() - time.mktime(time.strptime(raw.split()[1], "%Y-%m-%dT%H:%M:%S"))) / 3600
    except (ValueError, IndexError, OverflowError): pass
    body = raw.partition("\n")[2]
    text = store.read(offered("wheel.md")) or "".join(l + "\n" for l in store.read(table()).splitlines() if l.startswith("|") and (
        set(l) <= set("|-: ") or l.lower().startswith("| worker") or any(_has(body, first(r[0])) for r in rows(l))))
    return text, ("no list of the models this harness offers" if not body.strip() else "the list of offered models is %d h old" % age if age > store.config()["offered_hours"]
                  else "" if usable(text) else "no offered model has a row")


def stale(mark=None):
    """One line when the table is missing, old, or missed a worker, else ""."""
    who = re.sub(r"[^\w./:+-]", "", str(store.read(store.data("models.stale")) if mark is None else mark), flags=re.A)[:80]
    if mark is not None and who:
        try: store.write(store.data("models.stale"), who + "\n")
        except Exception: pass  # best effort: a refusal never depends on it
    age = age_days()
    wtext, why = wheel()
    if why: return "sisi: %s: %s" % (why, REFRESH)
    if age is None or age > store.config()["research_days"]:
        return "sisi: " + ("there is no models table yet. " if age is None else "the models table is %d days old. " % age) + ASK
    return ("sisi: a delegation named `%s`, which the models table does not list. " % who + ASK) if who and not known(store.read(table()) + "\n" + wtext, who) else ""


CLASSES = ("routine", "ordinary", "hard", "deep")
CLASS_RE = r"\b(?:routine|ordinary|hard|deep)\b"
KEYS = ("worker", "how", "use", "cost", "good", "notes", "maker", "provider", "efficiency")  # a column is known by its header's first word
LAUNCHERS = {"python", "python3", "bash", "sh", "zsh", "cd", "env", "npx", "npm", "node", "uv", "uvx", "make", "ssh",
             "git", "docker", "sudo"}


def rows(text):
    """The table's worker rows, each a list of cells in the order of KEYS, found by header name."""
    out, cols = [], KEYS[:6]
    for line in text.splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")] if line.startswith("|") else []
        if c and c[0].lower() == "worker":
            cols = [(x.split() or [""])[0].lower() for x in c]
        elif len(c) >= 5 and not set(c[0]) <= set("-: "):
            out.append([dict(zip(cols, c)).get(k, "") for k in KEYS])
    return out


def usable(text): return any(re.search(CLASS_RE, r[2].lower()) for r in rows(text))


first = lambda cell: (str(cell).split() or [""])[0]  # a worker's id as its row writes it: it must appear so in the host's list
short = lambda cell: first(cell).lower()


def maker(r):
    """Who made a worker: its maker cell; else the leading letters of the last path segment of its name; else
    its call text without its own name (the same way of calling, the same maker)."""
    name, m = short(r[0]), re.match(r"[a-z]+", short(r[0]).rsplit("/", 1)[-1])
    return r[6].lower() or (m.group() if "/" in name and m else r[1].lower().replace(name, "") or name)


def command(row): return "<brief>" in row[1] and "host subagent" not in row[1].lower()


def is_call(command_line):
    """Does any segment of this shell command start a worker in the table (after nohup, exec, time, env, VAR=)?"""
    starts = {(r[1].replace("`", "").split() or [""])[0] for r in rows(store.read(table()) + "\n" + store.read(offered("wheel.md"))) if command(r)} - LAUNCHERS
    for seg in re.split(r"&&|\|\||[;|&\n]", command_line):
        words = [w for w in seg.split()]
        while words and (words[0] in ("nohup", "exec", "time", "env") or re.match(r"[A-Za-z_]\w*=", words[0])):
            words.pop(0)
        if words and os.path.basename(words[0]) in starts:
            return True
    return False


def known(table_text, text): return claim({"picked": [short(r[0]) for r in rows(table_text)]}, text, True)


def claim(s, text, segment=False, node=None):
    """Spend the pick that this delegation's model text names (the one made for `node` first); False when none fits. With `segment` (the
    host names its models shortly: `fast` for `maker-fast-2`) one whole `-` segment of a picked id's last `/` part that has a letter fits."""
    for name in s.get("picked") or []:
        if any(re.search(r"(?<![a-z0-9.-])%s(?![a-z0-9.-])" % re.escape(n), text.lower()) for n in (name, name.rsplit("/", 1)[-1])) or (
                segment and re.search("[a-z]", text.lower()) and text.lower() in name.rsplit("/", 1)[-1].split("-")):
            s["picked"].remove(name)
            t, starts = time.time(), (s["starts"] if isinstance(s.get("starts"), dict) else {})
            starts[name] = (starts[name] if isinstance(starts.get(name), list) else []) + [t]
            s["starts"] = starts  # `sisi judge` times the job from here
            if isinstance(s.get("pending"), dict) and isinstance(q := s["pending"].get(name), list) and q and isinstance(meta := q.pop(
                    next((i for i, m in enumerate(q) if isinstance(m, dict) and node and m.get("node") == node), 0)), dict):
                s["meta"] = {**(s["meta"] if isinstance(s.get("meta"), dict) else {}), "%s %r" % (name, t): meta}
            s.setdefault("workers_since", []).append(name)
            return True
    return False


def late(s, factor=1):
    """Open jobs whose age >= factor * threshold: [(worker, start, limit, branch, extended)]."""
    now, default_m, starts, meta, out = time.time(), store.config()["worker_minutes"], s.get("starts"), s.get("meta"), []
    num = lambda x: type(x) in (int, float) and math.isfinite(x)
    for w, v in (starts.items() if isinstance(starts, dict) else ()):
        for t in (v if isinstance(v, list) else ()):
            m = meta.get("%s %r" % (w, t)) if num(t) and t <= now and isinstance(meta, dict) else {}
            m = m if isinstance(m, dict) else {}
            lim = m.get("limit") if num(m.get("limit")) and m["limit"] > 0 else None
            th = lim if lim is not None else default_m
            if num(t) and t <= now and num(th) and now - t >= 60 * factor * th:
                out.append((w, t, lim, m.get("branch") if isinstance(m.get("branch"), str) and m["branch"] else None, m.get("extended") if num(m.get("extended")) else None))
    return out


def overdue(s):
    """Open delegations older than their threshold: [(worker, its oldest such start)]."""
    by_w, l = {}, late(s, 1)
    [by_w.setdefault(w, min(t for w2, t, *_ in l if w2 == w)) for w, *_ in l]
    return list(by_w.items())


def _job_info(s, w, t):
    """(tag, flag, hhmm) for the open job of worker w started at t: tag is `node X`, `chore Y` or empty."""
    meta = s["meta"] if isinstance(s.get("meta"), dict) else {}
    m = meta.get("%s %r" % (w, t))
    m = m if isinstance(m, dict) else {}
    nid = m.get("node") or next((k for k, v in ((s.get("plan") or {}).get("state") or {}).items()
                                 if isinstance(v, dict) and v.get("st") == "running" and v.get("worker") == w and v.get("since") == t), None)
    cid, hhmm = m.get("chore"), time.strftime("%H:%M", time.localtime(t))
    if nid: return "node %s" % nid, "--node %s" % nid, hhmm
    if cid: return "chore %s" % cid, "--chore %s" % cid, hhmm
    return "", "", hhmm


def job_ref(s, w, t, timed=True):
    """(who, flag) for a warning about one open job: `job NODE (worker W)` or `chore ID (worker W)` and the judge flag that reaches it;
    with neither, the worker, told apart by its start time (`timed`) and `--newest` when it has several open jobs."""
    tag, flag, hhmm = _job_info(s, w, t)
    if tag: return "%s (worker %s)" % (tag.replace("node ", "job "), w), " " + flag
    v = s["starts"][w]
    return "worker %s%s" % (w, " (job started %s)" % hhmm if timed and len(v) > 1 else ""), " --newest" if len(v) > 1 and t == v[-1] else ""


def unjudged(s):
    """['WORKER (node X | chore Y, started HH:MM)', ...] for the open jobs in `s["starts"]`, oldest first."""
    starts, jobs = s.get("starts") if isinstance(s.get("starts"), dict) else {}, []
    for w, v in starts.items():
        for t in (v if isinstance(v, list) else ()):
            if type(t) in (int, float) and math.isfinite(t):
                tag, _, hhmm = _job_info(s, w, t)
                jobs.append((t, "%s (%sstarted %s)" % (w, tag + ", " if tag else "", hhmm)))
    return [text for _, text in sorted(jobs)]


def waiting(s):
    """A delegation of this piece of work is open: started and not yet judged."""
    return isinstance(s.get("starts"), dict) and any(isinstance(v, list) and v for v in s["starts"].values())


OUT = 6 * 3600  # a worker judged `out` with no reset stated sits out this long, then the wheel tries it again: 24 h / 6 h = at most 4 tries a day
clock = lambda t: time.strftime("%m-%d %H:%M", time.localtime(t))
SINCE = "out since %s, back on the wheel at %s"


RESET = r"(?i)\b(?:resets?|try again|retry)"
STAMP = RESET + r"(?:\s+(?:at|on|after))?[\s:]+(\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)"
DATE = RESET + r"(?:\s+(?:at|on))?\s+([a-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(?:at\s+)?(\d{1,2})(?::(\d\d))?\s*([ap])m(?:\s*\(([\w/+-]+)\))?"
SHARED = r"(?i)quota|usage[ -]?(?:window|limit)|subscription"  # wording that names an allowance a whole plan draws on
UNIT = r"(\d+)\s*(days?|hours?|hrs?|minutes?|mins?|seconds?|secs?|d|h|m|s)(?![a-z])"
SPAN = RESET + r"\s+(?:in|after)\s+((?:%s[\s,]*(?:and\s+)?)+)" % UNIT
LONGEST = 35 * 86400  # no allowance window is longer than a month: a reset stated further off is misread


def stated(why, said):
    """The time the provider's message says the limit resets, or None. A span counts from `said`, when it was recorded."""
    import datetime, zoneinfo  # not at the top: hooks import this module and must stay quick
    until = None
    if m := re.search(STAMP, why):
        try: until = datetime.datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
        except ValueError: pass
    elif m := re.search(DATE, why):  # "resets Dec 2, 2pm (America/Denver)": the next such time, in that zone, else here
        month, day, hour, mins, half, zone = m.groups()
        try:
            at = datetime.datetime.fromtimestamp(said, zoneinfo.ZoneInfo(zone) if zone else None)
            at = at.replace(month=time.strptime(month, "%b").tm_mon, day=int(day), hour=int(hour) % 12 + 12 * (half.lower() == "p"), minute=int(mins or 0), second=0)
            until = at.replace(year=at.year + (at.timestamp() <= said)).timestamp()
        except (ValueError, KeyError, OSError): pass
    elif m := re.search(SPAN, why):
        until = said + sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u[0].lower()] for n, u in re.findall("(?i)" + UNIT, m.group(1)))
    return until if until and said < until <= said + LONGEST else None


def outs(log, now=None, pool=None):
    """{worker: (since, why, until)}: each worker that is or was last said to be out, until the reset the `out` message
    states, else for OUT; a message that states a reset or names a shared quota (SHARED) says it for every worker on its
    plan (`pool`: {worker: plan}). A later verdict on a job begun since takes that worker back. A time OUT or more ahead of `now`
    is a wrong clock and says nothing."""
    last, now, pool = {}, now or time.time(), pool or {}
    for o in log:
        try:
            t = time.mktime(time.strptime(o["ts"], "%Y-%m-%dT%H:%M:%S"))
            w, verdict, why = short(o["model"] if isinstance(o.get("model"), str) and o["model"] else o["worker"]), o.get("verdict"), str(o.get("why") or "")
        except (KeyError, TypeError, ValueError):
            continue  # a damaged line is no verdict
        if t - now >= OUT: continue
        if verdict != "out":  # a job begun before the limit was said, judged after it, shows nothing: only one begun since takes the worker back
            if w in last and str(o.get("started") or o["ts"]) >= time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(last[w][0])): del last[w]
            continue
        until = stated(why, t)
        mine = r"(?i)limit for this model|your (?:%s) limit" % "|".join(re.findall("[a-z]+", w.rsplit("/", 1)[-1])[1:])  # one model's cap
        plan = pool.get(w) if (until or re.search(SHARED, why)) and not re.search(mine, why) else None  # a crash or one model's trouble is its own
        for x in [w] + [x for x, p in pool.items() if x != w and p == plan]:  # a message with no reset, or a plan-mate's, shortens no stated one
            last[x] = (t, why if x == w else "%s, on the same plan: %s" % (w, why), until if until and x == w else max(until or t + OUT, last[x][2] if x in last else 0))
    return last


def away():
    pool = {short(r[0]): pkey(r[7]) for r in rows(store.read(table()) + "\n" + wheel()[0]) if pkey(r[7])}  # each worker's plan
    return outs(store.records("outcomes.jsonl"), time.time(), pool)


def out(r, skip, bad, gone, now):
    """Why this worker is off the wheel, "" when it is on: excluded, the maker of the work under review, or out."""
    gone = gone.get(short(r[0]))
    return ("excluded" if short(r[0]) in skip else "same maker as the work under review" if maker(r) == bad
            else SINCE % (clock(gone[0]), clock(gone[2])) if gone and now < gone[2] else "")


def median(v):
    v = sorted(v)
    return (v[len(v) // 2] + v[(len(v) - 1) // 2]) / 2


def track():
    """One pass over the log: (each worker's last 10 timed minutes from its good outcomes, oldest first; its quality factor
    over its last 10 good/bad outcomes: ((good+1)/(n+2))/((n+1)/(n+2)) = (good+1)/(n+1); how many good/bad outcomes it has)."""
    sp, ql, n = {}, {}, {}
    for o in store.records("outcomes.jsonl"):
        w = short(o["model"] if isinstance(o.get("model"), str) and o["model"].strip() else o["worker"] if isinstance(o.get("worker"), str) else "")
        if w and o.get("verdict") == "good" and type(o.get("minutes")) is int and 0 < o["minutes"] <= 10000: sp.setdefault(w, []).append(o["minutes"])
        if w and o.get("verdict") in ("good", "bad", "floor"): ql.setdefault(w, []).append(o["verdict"] == "good"); n[w] = n.get(w, 0) + 1
    return {w: v[-10:] for w, v in sp.items()}, {w: (sum(v[-10:]) + 1) / (len(v[-10:]) + 1) for w, v in ql.items()}, n


WINDOWS, FLOOR = {"5h": 5 * 3600, "week": 7 * 86400, "month": 30 * 86400}, 0.05
pkey = lambda provider: " ".join(str(provider).lower().split())


def budgets(cell):
    """{window: N} from `5h: N req; week: N req; month: N req` in a cell; only counts of requests, which a delegation is counted as."""
    return {w: int(n.replace(",", "")) for w, n in re.findall(
        r"\b(5h|week|month)\s*:\s*(\d[\d,]*)\s*(?:req|requests|prompts|messages|calls|delegations)\b", cell.lower()) if int(n.replace(",", ""))}


def plan_use(text, cwd=None, now=None):
    """{provider: {window: share used}} by sisi's own delegations: each started in the window spends 1/N of its plan's
    window, N the allowance its row gives (outcomes.jsonl, plus the current session's open jobs)."""
    now, by, times, sid = now or time.time(), {short(r[0]): r for r in rows(text) if r[7]}, [], store.current_session(cwd)
    try: starts = json.loads(store.read(store._session_path(sid)) or "{}").get("starts") if sid else None
    except (ValueError, AttributeError): starts = None
    for o in store.records("outcomes.jsonl"):
        try:
            w = o["model"] if isinstance(o.get("model"), str) and o["model"] else o["worker"]
            times.append((short(w), time.mktime(time.strptime(o.get("started") or o["ts"], "%Y-%m-%dT%H:%M:%S"))))
        except (KeyError, TypeError, ValueError, AttributeError): pass  # a damaged line spends nothing
    for w, v in (starts.items() if isinstance(starts, dict) else ()):
        times += [(short(w), t) for t in (v if isinstance(v, list) else ()) if type(t) in (int, float)]
    out, bud = {}, {w: budgets(r[3] + " " + r[8]) for w, r in by.items()}
    [out.setdefault(pkey(r[7]), {}).update(dict.fromkeys(bud[w], 0.0)) for w, r in by.items()]
    for w, t in times:
        if (r := by.get(w)) and t <= now:
            for win, n in bud[w].items():
                if now - t < WINDOWS[win]: out[pkey(r[7])][win] += 1.0 / n
    return {p: u for p, u in out.items() if u}


def shares(use): return {p: max(FLOOR, min(1 - x for x in u.values())) for p, u in use.items()}


def weekly(now):
    """Recent native weekly observations by provider, (percent spent, fraction of week elapsed)."""
    from datetime import datetime
    from . import install
    result = {}
    for h in install._table():
        if not (spec := h.get("weekly")) or not (root := install._dir(h)):
            continue
        # A resumed UUIDv7 thread can still be writing its original day's rollout.
        days = [now, now - 86400]
        tid = os.environ.get(spec["thread"], "")
        if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}", tid):
            days.append(int(tid[:13].replace("-", ""), 16) / 1000)
        paths = []
        for day in set(time.strftime(spec["logs"], time.localtime(t)) for t in days):
            folder = os.path.join(root, day)
            if os.path.realpath(folder) != os.path.abspath(folder):
                continue
            try:
                with os.scandir(folder) as entries:
                    for e in entries:
                        if e.name.startswith("rollout-") and e.name.endswith(".jsonl") and e.is_file(follow_symlinks=False):
                            paths.append((e.stat(follow_symlinks=False).st_mtime, e.path))
            except OSError:
                continue
        latest = now - 3600
        for changed, path in sorted(paths, reverse=True)[:4]:
            if changed < latest:
                break
            for event in reversed(store.records(path, 262144)):
                try:
                    p = event["payload"]
                    if event["type"] != "event_msg" or p["type"] != "token_count":
                        continue
                    rates = p["rate_limits"]
                    stamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).timestamp()
                    if rates["limit_id"] != h["name"] or not latest < stamp <= now:
                        continue
                    for window in (rates.get("primary"), rates.get("secondary")):
                        if not isinstance(window, dict) or window.get("window_minutes") != 10080:
                            continue
                        used, reset = window.get("used_percent"), window.get("resets_at")
                        if type(used) in (int, float) and 0 <= used <= 100 and type(reset) is int and now < reset <= now + WINDOWS["week"]:
                            result[h["name"]] = used, 1 - (reset - now) / WINDOWS["week"]
                            latest = stamp
                except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError):
                    continue
    return result


def reserve_weekly(now):
    """Allow a five-point burst above even spending. Protect an exhausted plan right up to reset."""
    reserve, notes = set(), []
    for provider, (used, elapsed) in weekly(now).items():
        if used > 100 * elapsed + 5 or used == 100:
            reserve.add(provider)
        notes.append("%s weekly quota %.0f%% used with %.0f%% of the week elapsed%s" % (
            provider, used, elapsed * 100, ". Reserved when another provider can do the work." if provider in reserve else "."))
    return reserve, "\n".join(notes)


def provider_id(r):
    match = re.search(r"""\bprovider(?:InstanceId)?["']?[\s:=]+["']?([^\s,`"'}]+)""", r[1]) if "delegate_task" in r[1] else None
    return match[1] if match else pkey(r[7])


def choose(text, cls, skip=(), review=None, rand=None, speed=None, gone=None, now=None, quality=None, share=None, tried=None, reserve=()):
    """One worker of this class, by a wheel weighted by table order (the first of n has weight n, the last 1; a worker with
    fewer than 3 judged good/bad outcomes (`tried`, from `track`) has the first's weight, so a new model is tried)
    times its speed: the fastest candidate's median minutes over its own, cubed, at least 0.02 (1 with no timed jobs),
    times its quality factor over its last 10 good/bad outcomes ((good+1)/(n+1), so no bad runs keeps weight 1),
    times its provider's share of plan left (`share`, from `shares`: at least FLOOR), so no plan runs dry early."""
    table_rows, gone, now = rows(text), gone or {}, now or time.time()
    bad = next((maker(r) for r in table_rows if short(r[0]) == short(review)), None) if review else None
    left = [r for r in table_rows if r[2].strip().lower() == cls and not out(r, skip, bad, gone, now)]
    if not left: return None
    # Preserve the class, review independence and availability before considering quota or speed.
    left = [r for r in left if provider_id(r) not in reserve] or left
    left = [r for r in left if not re.match(r"(?i)^(?:$|[-?]|unknown\b|unpriced\b)", r[3])] or left
    if rand is None:
        import random
        rand = random.random
    med = {short(r[0]): median(speed[short(r[0])]) for r in left if (speed or {}).get(short(r[0]))}
    fast, qual = min(med.values(), default=1), quality or {}
    weights = [(len(left) if (tried or {}).get(short(r[0]), 0) < 3 else w) * (max(0.02, (fast / med[short(r[0])]) ** 3) if short(r[0]) in med else 1)
               * max(1 / 11, qual.get(short(r[0]), 1)) * (share or {}).get(pkey(r[7]), 1) for w, r in zip(range(len(left), 0, -1), left)]
    x = rand() * sum(weights)
    for weight, r in zip(weights, left):
        if (x := x - weight) < 0: return r
    return left[-1]


def worker_session(cmd, cwd=None):
    """True (after saying so) when the session typing `sisi CMD` is a worker's: the lead records done, picks and retros. An unknown session is allowed."""
    try:
        s = json.loads(store.read(store._session_path(store.current_session(cwd or os.getcwd()))) or "{}")
    except (ValueError, TypeError, OSError):
        return False
    return bool(isinstance(s, dict) and s.get("worker") and print("sisi %s: this is a worker session; the lead records this. Report it in your answer instead." % cmd) is None)


def effort(call, raw):
    """Use only the options advertised for this delegate_task target."""
    if "delegate_task" not in call or "reasoningEffort" in call:
        return ""
    provider, model = (re.search(r"""\b%s["']?[\s:=]+["']?([^\s,`"'}]+)""" % k, call) for k in ("provider(?:InstanceId)?", "model"))
    if not provider or not model:
        return ""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return ""
    def objects(items):
        return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
    for p in objects(data.get("providers") if isinstance(data, dict) else data):
        if p.get("providerInstanceId") != provider[1] or p.get("canRunChildTask") is not True:
            continue
        for m in objects(p.get("models")):
            if m.get("id") != model[1]:
                continue
            for option in objects(m.get("options")):
                values = option.get("values")
                if option.get("id") == "reasoningEffort" and isinstance(values, list) and "persistent" in values:
                    return '\ndelegate_task target.options.reasoningEffort = "persistent" (advertised by the host)'
    return ""


def pick(args, cwd=None, rand=None):
    """`sisi pick routine|ordinary|hard|deep [--review-of WORKER] [--not WORKER ...] [--limit MINUTES] [--branch NAME]`: the wheel gives one worker."""
    if worker_session("pick", cwd): return 1
    node = None
    if args[:1] == ["--node"]:  # the class and branch come from the plan node
        from . import plan
        if "--started" in args: return plan.attach(args, cwd)
        args, node = plan.for_pick(args, cwd)
        if node is None: return 1
    cls, skip, review, limit, branch, i = (args[0] if args and args[0] in CLASSES else None), set(), None, None, None, 1
    while cls and i < len(args):
        if args[i] == "--not" and i + 1 < len(args): skip.add(short(args[i + 1]))
        elif args[i] == "--review-of" and i + 1 < len(args): review = args[i + 1]
        elif args[i] == "--limit" and i + 1 < len(args) and re.fullmatch(r"[1-9]\d{0,3}|10000", args[i + 1]): limit = int(args[i + 1])
        elif args[i] == "--branch" and i + 1 < len(args) and re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", args[i + 1]) and not args[i + 1].startswith("-"): branch = args[i + 1]
        else: cls = None
        i += 2
    if not cls:
        print("usage: sisi pick routine|ordinary|hard|deep [--review-of WORKER] [--not WORKER ...] [--limit MINUTES] [--branch NAME]\n"
              "       sisi pick --node ID [--review-of WORKER] [--not WORKER ...] [--limit MINUTES] | sisi pick --node ID --started WORKER")
        return 1
    text, why = wheel()
    if why: return print("sisi pick: %s: %s" % (why, "run `sisi models offered < FILE` and hand the printed `models offered` chore to any model the host offers." if why == "no offered model has a row" else REFRESH)) or 1
    if review is not None and not any(short(r[0]) == short(review) for r in rows(text)):
        print("sisi pick: %r is not a worker in the models table; --review-of names the worker whose work is reviewed." % review)
        return 1
    (speed, qual, tried), gone, now = track(), away(), time.time()
    bad, of = next((maker(x) for x in rows(text) if short(x[0]) == short(review)), None) if review else None, lambda c: [x for x in rows(text) if x[2].strip().lower() == c]
    why_out, at, share = lambda x: out(x, skip, bad, gone, now), CLASSES.index(cls), shares(plan_use(text, cwd, now))
    fall = review is not None or (cls == "deep" and not of(cls))  # a review with no other maker in its class: the nearest other class (down first, then up; never into deep)
    order = [cls] + sorted((c for c in CLASSES[:3] if c != cls), key=lambda c: (abs(CLASSES.index(c) - at), CLASSES.index(c) > at)) * fall
    reserve, note = reserve_weekly(now)
    for picked_cls in order:
        if r := choose(text, picked_cls, skip, review, rand, speed=speed, gone=gone, now=now, quality=qual, share=share, tried=tried, reserve=reserve): break
    else:
        seen = [x for c in order for x in of(c)]
        again = "" if fall else {"routine": " Choose again from ordinary.", "ordinary": " Choose again from hard.", "deep": " Choose again from hard."}.get(cls, "")
        first = min((gone[short(x[0])][2] for x in seen if why_out(x).startswith("out since")), default=None)
        print(("sisi pick: every worker of class %s is out or excluded: %s." % (", ".join(c for c in order if of(c)), "; ".join(
            "%s (%s)" % (x[0], why_out(x)) for x in seen)) if seen else "sisi pick: the models table has no worker of class %s." % cls)
              + (" The first is back on the wheel at %s." % clock(first) if first is not None else "") + again)
        return 1
    for x in rows(text):
        if len(re.findall(CLASS_RE, x[2].lower())) > 1:
            print("%s is in more than one class and is on no wheel: rebuild the table" % short(x[0]))
    sid, also = store.current_session(cwd), []
    if sid:
        with store.session(sid) as s:
            w = short(r[0])
            if node:
                st = (s.get("plan") or {}).get("state") or {}
                also = list(dict.fromkeys([k for k, v in st.items() if isinstance(v, dict) and v.get("st") == "running" and v.get("worker") == w and k != node]
                                          + [m["node"] for m in (s.get("pending") or {}).get(w, []) if isinstance(m, dict) and m.get("node") and m.get("node") != node]))
            s.setdefault("picked", []).append(w)
            q = s["pending"] if isinstance(s.get("pending"), dict) else {}
            s["pending"] = {**q, w: (q[w] if isinstance(q.get(w), list) else []) + [{"limit": limit, "branch": branch, "node": node}]}  # one entry per pick, claimed in order
    print("worker: %s (model id: %s)\nstart it with the host's delegation tool; one pick buys one delegation" % (r[0], short(r[0])))
    if note: print(note)
    if provider_id(r) in reserve:
        print("No other eligible provider in this class. Keep this job small and reuse existing results.")
    if picked_cls != cls:
        print("fallback: no %s worker is on the wheel (%s); picked from %s, the nearest class with one" % (cls, "; ".join("%s: %s" % (x[0], why_out(x)) for x in of(cls)) or "none in the models table", picked_cls))
    print("how to call it: " + r[1] + effort(r[1], store.read(offered("txt")).partition("\n")[2]))
    print("good at, bad at: %s\nnotes: %s" % (r[4], r[5]))
    t = speed.get(short(r[0]))
    print("speed: median %g min over %d timed jobs" % (median(t), len(t)) if t else "speed: no timed jobs yet")
    if g := gone.get(short(r[0])):  # its last verdict was `out`: a retry, so a quick failure is expected and cheap
        print("retry: this worker hit a limit at %s: %s; if it fails for the limit again, judge it out again and pick another" % (
            clock(g[0]), g[1][:160] + ("…" if len(g[1]) > 160 else "")))
    from . import plan
    print(plan.record_line())
    node or print(plan.REACH_LINE)
    also and print("this worker already runs node %s: judge with --node %s" % (", ".join(also), node))
    if node and sid:
        with store.session(sid) as s: print(plan.header(s["plan"], node, limit))
    return 0


def outcomes(n):
    out = []
    for o in store.records("outcomes.jsonl")[-n:]:
        if all(type(o.get(k)) is str for k in ("ts", "worker", "verdict", "why")):
            out.append("%s  %s  %s  %s%s" % (o["ts"][:10], o["worker"], o["verdict"],
                       "(%d min)  " % o["minutes"] if type(o.get("minutes")) is int else "", o["why"]))
    return out


def research_brief():
    owner = [l for l in rules.lines(rules.path(rules.USER)) if "[owner" in l]
    shipped = store.read(shared_canon()).strip()
    _, ts = _shared_date(shipped)
    fresh = ts is not None and (time.time() - ts) / 86400.0 <= store.config()["research_days"]
    intro, step2, step4 = ASK_FRESH if fresh else ASK_STALE
    return RESEARCH % {"intro": intro, "step2": step2, "step4": step4, "extra": "" if fresh else EXTRA_SHARED,
                       "shared": shipped or "(none yet)", "table": store.read(table()).rstrip() or "(none yet)",
                       "owner": "\n".join(owner) or "(nothing)", "outcomes": "\n".join(outcomes(60)) or "(none yet)"} + "\n=== Offered by this harness ===\n" + store.read(offered("txt"))


def research_record(answer_file):
    parts = re.split(r"(?im)^===\s*shared\b.*===\s*$", store.read(answer_file).strip(), maxsplit=1)
    text, shared = parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")
    lines = [l for l in text.splitlines() if l.startswith("|")]
    if "| worker" not in text.lower() or "fallback order:" not in text.lower() or len(lines) < 3:
        return "the answer needs the table (a `| worker |` header and at least one row) and a `Fallback order:` line"
    seen = {}
    for r in rows(text):
        if not r[7] or not r[8]:
            return "each row needs its %s: | %s |" % ("provider (a `provider` column: the account or plan the call draws on)" if not r[7] else "efficiency (the published allowance or price, with its URL, or \"measured: ...\")", " | ".join(r[:6]))
        key = (pkey(r[7]), r[2].strip().lower())
        if key in seen:
            return "keep at most one row per provider per class, the most efficient: %s and %s are both %s at %s" % (seen[key], r[0], r[2].strip(), r[7])
        seen[key] = r[0]
        if len(re.findall(CLASS_RE, r[2].lower())) != 1:
            return "each row's \"use for\" must name exactly one of routine, ordinary, hard or deep: | %s |" % " | ".join(r[:6])
    if len(lines) > 42 or len(text) > 12000:
        return "the answer is too long (at most 40 rows and 12,000 characters)"
    if shared and ("|" not in shared or not _shared_date(shared)[0]):
        return "the shared section needs a `researched YYYY-MM-DD` line and a table"
    paths = [table()] + ([shared_store()] if shared else [])
    with store.lock("models"):
        store.write(table(), text + "\n")
        if shared:
            store.write(shared_store(), shared + "\n")
        os.path.isfile(store.data("models.stale")) and os.remove(store.data("models.stale"))
        ok = store.commit("models table researched", *paths)
    print("models table recorded: %d workers.%s" % (len(lines) - 2, "" if ok else " (store commit failed)"))
    return None


def sync_late(s, cwd, sid, add=True):
    if not (late2 := late(s, 2)) and not os.path.lexists(os.path.join(store.STATE, "core-faults", store.project_key(cwd) + ".json")): return
    from . import faults
    prefix, now, cfg_m = "late:%s:" % sid[:8], time.time(), store.config()["worker_minutes"]
    want = {"%s%s@%d" % (prefix, w, int(t)): '%s has run %dm (past 2x %gm limit). Judge it: `sisi judge %s good|bad|out "<why>"%s`; to extend, write `extend MINUTES "<reason>"` for the verdict.' % (
        who, int((now - t) / 60), lim if lim is not None else cfg_m, w, flag) for w, t, lim, *_ in late2 for who, flag in [job_ref(s, w, t)]}  # a fault keeps 300 characters: one command
    try:
        faults.clear(cwd, prefix, set(want)); add and [faults.add(cwd, text, kind=k) for k, text in want.items()]
    except OSError: pass


def named(name):
    """The rows a worker's name means: those with that id, else those it names shortly. A worker's wheel row wins over its
    table row (the list is the truth), and is counted once."""
    wrows = rows(wheel()[0])
    trows = wrows + [r for r in rows(store.read(table())) if short(r[0]) not in {short(x[0]) for x in wrows}]
    return [r for r in trows if short(r[0]) == short(name)] or [r for r in trows if claim({"picked": [short(r[0])]}, name, True)]


def swap(log, old, line):
    """Under the append lock: remove the record `old` (written by judge: sorted keys), add `line`."""
    with open(log, "r+b", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        keep = [l for l in f.read().decode("utf-8", "replace").splitlines() if l.strip() not in ("", json.dumps(old, sort_keys=True))]
        f.seek(0); f.truncate(); f.write(("\n".join(keep + [line]) + "\n").encode())


def earlier(sid, model, key, jid):
    """This session's newest record of the model's job `jid` (`key`: node or chore) judged in the last 24 h; None when there is none."""
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 86400))
    return next((o for o in reversed(store.records("outcomes.jsonl")) if (o.get("session_id"), o.get("model"), o.get(key)) == (sid, model, jid) and str(o.get("ts")) >= since), None)


def drop(sid, w, node, chore, newest, cwd):
    """Withdraw one open job of worker w (a pick never dispatched, or a started one) with no outcome; its plan node is ready again."""
    flag = "--node " + node if node else "--chore " + chore if chore else None
    with store.session(sid) as s:
        got = lambda k: s[k].get(w) if isinstance(s.get(k), dict) and isinstance(s[k].get(w), list) else []
        jobs = [("pending", m) for m in got("pending") if isinstance(m, dict) and flag in (None, "--node %s" % m.get("node"))] + [
            ("starts", t) for t in got("starts") if type(t) in (int, float) and math.isfinite(t) and flag in (None, _job_info(s, w, t)[1])]
        if not jobs or (len(jobs) > 1 and not newest and flag is None):  # never guess which job is meant
            return print("sisi judge: %s has %s; name the one you drop (--node ID, --chore ID or --newest). Nothing was changed." % (w, "%d open jobs" % len(jobs) if jobs else "no open job")) or 1
        k, x = jobs[-1 if newest else 0]
        s[k][w].remove(x)
        k == "starts" and (n := _job_info(s, w, x)[0]).startswith("node ") and ((s.get("plan") or {}).get("state") or {}).pop(n[5:], None)  # its node is ready again
        k == "pending" and w in s.get("picked", []) and s["picked"].remove(w)
        isinstance(s.get("meta"), dict) and s["meta"].pop("%s %r" % (w, x), None)
        sync_late(s, cwd, sid, False)
    print("dropped one job of %s; no outcome was recorded." % w)
    return 0


def judge(args, cwd=None):
    """Record a verdict or an extension: for the worker's one open job (refused when several can be named; --newest: its newest), or the --node or --chore job.
    `drop` withdraws an open job with no outcome; a second verdict on a --node or --chore job judged in the last 24 h replaces the first."""
    from . import retro  # not at the top: hooks import this module and must stay quick
    args, newest, minutes, note, node, chore, warn = [a for a in args if a != "--newest"], "--newest" in args, None, "", None, None, ""
    if "--minutes" in args:
        i = args.index("--minutes")
        v, args = (args[i + 1:i + 2] or [""])[0], args[:i] + args[i + 2:]
        minutes = int(v) if re.fullmatch(r"[1-9]\d{0,3}|10000", v) else 0
    if "--node" in args:  # the plan node whose job is judged: one worker may run several
        i = args.index("--node")
        node, args = (args[i + 1:i + 2] or [""])[0], args[:i] + args[i + 2:]
    if "--chore" in args:  # the chore whose job is judged
        i = args.index("--chore")
        chore, args = (args[i + 1:i + 2] or [""])[0].lower(), args[:i] + args[i + 2:]
    ext = len(args) == 4 and args[1] == "extend" and minutes is None and re.fullmatch(r"[1-9]\d{0,3}|10000", args[2])
    if not args or not args[0].strip() or not (ext or (len(args) == 3 and args[1] in ("good", "bad", "floor", "out", "drop") and minutes != 0)) or len(args[-1].split()) < 3 \
            or (node is not None and not re.fullmatch(r"[a-z0-9-]{1,30}", node)) or chore == "" or (node is not None and chore is not None):
        print('usage: sisi judge WORKER good|bad|floor|out|drop "<what it did well or badly, or the provider\'s message when it hit a limit, in a sentence>" [--minutes N] [--newest] [--node ID | --chore ID] | extend MINUTES "<reason, 3+ words>" [--newest] [--node ID | --chore ID]')
        return 1
    hits = named(args[0])
    sid, ohits = store.current_session(cwd), []
    if not hits and sid:
        try: st = json.loads(store.read(store._session_path(sid)) or "{}")
        except ValueError: st = {}
        open_w = sorted({w for w, v in (st.get("starts") or {}).items() if isinstance(v, list) and v} | set(st.get("picked") or ()))
        ohits = [w for w in open_w if w == short(args[0])] or [w for w in open_w if claim({"picked": [w]}, args[0], True)]
    if args[1] == "out" and len(hits) != 1 and len(ohits) != 1:  # a verdict that names no one worker would change nothing
        return print("sisi judge: %r is not one worker of the models table; name it as the table does." % args[0]) or 1
    model = first(hits[0][0]) if len(hits) == 1 else ohits[0] if len(ohits) == 1 else args[0]
    wkey, now, began, prev = short(model), time.time(), None, None
    if args[1] == "drop": return drop(sid, wkey, node, chore, newest, cwd) if sid else print("sisi judge: no open job for %s. Nothing was changed." % args[0]) or 1
    if sid:
        with store.session(sid) as s:
            starts = s["starts"].get(wkey) if isinstance(s.get("starts"), dict) else None
            open_ = starts if isinstance(starts, list) else []  # this worker's open starts
            if node is not None:  # --node: the job that runs this plan node
                from . import plan
                v = ((plan.get(s) or {}).get("state") or {}).get(node)
                run = isinstance(v, dict) and v.get("st") == "running" and v.get("worker") == wkey
                prev = None if run or ext or not isinstance(v, dict) else earlier(sid, model, "node", node)  # judged before: this verdict replaces it
                if not (run or prev):
                    return print("sisi judge: node %s is not a job %s is running here, so --node names nothing. Nothing was changed." % (node, wkey)) or 1
                cand = v["since"] if run and type(v.get("since")) in (int, float) and v["since"] in open_ else None
                not ext and cand is not None and open_.remove(cand)
            elif chore is not None:  # --chore: the job started under this chore id
                meta = s["meta"] if isinstance(s.get("meta"), dict) else {}
                cand = next((t for t in open_ if isinstance(m := meta.get("%s %r" % (wkey, t)), dict) and m.get("chore") == chore), None)
                prev = earlier(sid, model, "chore", chore) if cand is None and not ext else None
                if cand is None and not prev:
                    infos = [_job_info(s, wkey, t) for t in open_ if type(t) in (int, float) and math.isfinite(t)]
                    jobs = ["%s (started %s)" % (tag, hhmm) if tag else "started %s" % hhmm for tag, _, hhmm in infos]
                    return print("sisi judge: chore %s is not an open job for %s (open: %s). Nothing was changed." % (chore, wkey, ", ".join(jobs) or "none")) or 1
                not ext and cand is not None and open_.remove(cand)
            else:
                infos = [_job_info(s, wkey, t) for t in open_ if type(t) in (int, float) and math.isfinite(t)]
                if not ext and not newest and len(infos) > 1 and any(f for _, f, _ in infos):  # several open jobs: never guess which one is meant
                    return print("sisi judge: %s has %d open jobs; name the one you judge: %s. Nothing was changed." % (
                        wkey, len(infos), ", ".join("%s (started %s)" % (f, h) if f else "started %s (--newest if it is the newest)" % h for _, f, h in infos))) or 1
                cand = (open_.pop(-1 if newest else 0) if not ext else open_[-1 if newest else 0]) if open_ else None
                if ext and not newest:  # the job that is late, not just the oldest open one
                    cand = next((min(t for w, t, *_ in l if w == wkey) for l in (late(s, 2), late(s, 1)) if any(w == wkey for w, *_ in l)), cand)
            ok_t = type(cand) in (int, float) and math.isfinite(cand) and cand <= now
            if ext:
                if not ok_t: return print("sisi judge: no open job for %s." % args[0]) or 1
                lim, m, k = max(0, int((now - cand) / 60)) + int(args[2]), (s["meta"] if isinstance(s.get("meta"), dict) else {}), "%s %r" % (wkey, cand)
                if isinstance(m.get(k), dict) and m[k].get("extended"):
                    return print("sisi judge: %s's job was extended once already; judge it (`sisi judge %s out|bad ...`) or give its brief to another worker." % (args[0], args[0])) or 1
                m[k], s["meta"] = {**(m[k] if isinstance(m.get(k), dict) else {}), "limit": lim, "extended": now, "reason": retro.clean(args[3])}, m
                isinstance(s.get("reminded"), list) and s.__setitem__("reminded", [x for x in s["reminded"] if x != [wkey, cand]])
                return sync_late(s, cwd, sid, False) or print("extended %s limit to %d min." % (wkey, lim)) or 0
            if ok_t and node is None and chore is None and open_:  # no target named: say which job closed when it could have been another
                tag, flag, hhmm = _job_info(s, wkey, cand)
                others = [_job_info(s, wkey, t) for t in open_ if type(t) in (int, float) and math.isfinite(t)]
                if flag or any(f for _, f, _ in others):
                    closed = "%s (started %s)" % (tag, hhmm) if tag else "started %s" % hhmm
                    left = ", ".join("%s (started %s, %s)" % (k, h, f) if f else "started %s" % h for k, f, h in others)
                    warn = "closed %s; still open: %s" % (closed, left)
            mj = s["meta"].pop("%s %r" % (wkey, cand), None) if isinstance(s.get("meta"), dict) else None
            chore = chore or (mj.get("chore") if isinstance(mj, dict) else None)
            if node is not None: s["plan"]["state"][node] = {"st": "done", "evidence": "judged " + args[1]} if args[1] in ("good", "floor") else {"st": "failed", "why": "judged " + args[1]}  # as plan.judged moves the node its job started
            elif s.get("plan"): from . import plan; node = plan.judged(s, wkey, cand, "good" if args[1] == "floor" else args[1])
            if node is not None: warn = "\n".join(x for x in (warn, plan.back(s, node)) if x)
            if ok_t:
                began = cand
                minutes = minutes or max(1, int((now - began) / 60))
                note = " (job started %s, %d more open for this worker)" % (time.strftime("%H:%M", time.localtime(began)), len(open_))
            sync_late(s, cwd, sid, False)
    elif ext or node is not None or chore is not None: return print("sisi judge: no open job for %s." % args[0]) or 1
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))
    rec = {"ts": iso(now), "ended": iso(now), "worker": args[0], "model": model, "verdict": args[1],
           "why": retro.clean(args[2]), "project": os.path.basename(store.project_root(cwd)),
           "project_key": store.project_key(cwd)}
    cls_hit = re.findall(CLASS_RE, hits[0][2].lower()) if len(hits) == 1 else []
    if len(cls_hit) == 1: rec["class"] = cls_hit[0]
    if sid: rec["session_id"] = sid
    if began is not None: rec["started"] = iso(began)
    if minutes: rec["minutes"] = minutes
    rec.update({k: v for k, v in (("node", node), ("chore", chore)) if v})
    rec.update({k: prev[k] for k in ("started", "minutes") if prev and k in prev and k not in rec})
    log, line = store.data("outcomes.jsonl"), json.dumps(rec, sort_keys=True)
    swap(log, prev, line) if prev else store.append(log, line)
    ok = store.commit("delegation judged", log)
    print("%s%s" % ("recorded: %d min%s." % (minutes, note) if minutes else "recorded, not timed.", "" if ok else " (store commit failed)"))
    prev and print("replaced the earlier %s verdict on this job." % prev.get("verdict"))
    if warn: print(warn)
    return 0


def run(args, cwd=None):
    if not args:
        text = store.read(table()).rstrip()
        print(text or stale())
        if text:
            print("\n(researched %d days ago)" % age_days())
            gone, now, listed = away(), time.time(), {short(r[0]) for r in rows(text)}
            if sitting := sorted((t, w, u) for w, (t, _, u) in gone.items() if w in listed and now < u):
                print("\nOff the wheel now:\n" + "\n".join("%s: %s" % (w, SINCE % (clock(t), clock(u))) for t, w, u in sitting))
            if note := reserve_weekly(now)[1]: print(note)
            if use := plan_use(text, cwd, now):
                print("\nPlan use by sisi's own delegations (an estimate; the plan's own usage page is exact):\n" + "\n".join(
                    "%s: %s" % (p, ", ".join("%s %d%%" % (w, round(100 * x)) for w, x in u.items())) for p, u in sorted(use.items())))
            if recent := outcomes(15): print("\nHow recent delegations went:\n" + "\n".join(recent))
            if stale(): print("\n" + stale())
        return 0
    if args == ["research"]:
        from . import plan
        return plan.issue("models research", research_brief(), cwd) or 0
    if len(args) == 3 and args[:2] == ["research", "--record"]:
        why = research_record(args[2])
        return (print("sisi models: %s. Nothing was changed." % why) or 1) if why else 0
    if args == ["offered"]:
        raw = sys.stdin.read(200001).strip()
        if not raw or len(raw) > 200000: return print("sisi models: give the host's raw list of offered models on stdin (1 to 200,000 characters). Nothing was changed.") or 1
        with store.lock("models"):
            store.write(offered("txt"), "listed %s by harness %s\n%s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), os.path.basename(offered("txt"))[:-4], raw))
            os.path.isfile(offered("wheel.md")) and os.remove(offered("wheel.md"))
            store.commit("offered models listed", offered("txt"), offered("wheel.md"))
        from . import plan
        return plan.issue("models offered", OFFERED % (store.read(table()).rstrip() or "(none yet)", raw), cwd) or 0
    if len(args) == 3 and args[:2] == ["offered", "--record"]:
        raw, text = store.read(offered("txt")).partition("\n")[2], store.read(args[2])
        bad = [r[0] for r in rows(text) if not (_has(raw, first(r[0])) and _has(r[1].lower(), short(r[0])) and len(re.findall(CLASS_RE, r[2].lower())) == 1)]
        if not raw.strip() or not rows(text) or bad or len(rows(text)) > 80:
            return print("sisi models: %s. Nothing was changed." % ("needs the list first (`sisi models offered < FILE`) and 1 to 80 rows" if not raw or not rows(text) or len(rows(text)) > 80 else "not in the list verbatim, in the how-to-call cell, or not one class: " + ", ".join(bad))) or 1
        with store.lock("models"):
            store.write(offered("wheel.md"), text.strip() + "\n")
            store.commit("offered models table", offered("wheel.md"))
        new = [short(r[0]) for r in rows(text) if r[5].lower().startswith("new:")]
        print("recorded %d offered models.%s" % (len(rows(text)), " " + ASK.replace("sisi models research`", "sisi models research` (its brief names: %s)" % ", ".join(new), 1) if new else ""))
        return 0
    print("usage: sisi models | sisi models research [--record FILE] | sisi models offered [--record FILE]")
    return 1
