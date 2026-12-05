"""Open faults per project: seen problems that must get a started fix, a named blocker, or evidence of a fix."""
import json, os, stat, subprocess, sys, time
from . import store

USAGE = 'usage: sisi fault "<what is wrong, 4+ words>" | --started N "<fix, 4+ words>" | --blocked N "<blocker and unblock, 4+ words>" | --fixed N "<evidence, 4+ words>"'
HEAD = 'sisi: open faults. Fix each now or say what blocks it (`sisi fault --started N "<fix>"` | `--blocked N "<blocker>"` | `--fixed N "<evidence>"`):'
BLOCK = 'sisi: open fault(s) with no fix started and no blocker named: %s. Start a fix (`sisi fault --started N "<fix>"`), name what blocks it (`sisi fault --blocked N "<blocker and unblock>"`), or close it (`sisi fault --fixed N "<evidence>"`).'
CLAIM = 'sisi: your last message says how a tool behaves or how long something takes, and no tool call this turn touched it: "%s". Check it with a command now and say what it showed, or say it again marked "(unverified)". This is asked once a turn.'
CLAIMS = (r"\b(?:(?:takes?|will take|should take|lasts?|runs? for|times? out after|waits?(?: for)?) (?:about |around |roughly |up to |at least |~)?\d[\d.,]* ?(?:ms|milliseconds?|s|secs?|seconds?|mins?|minutes?|h|hrs?|hours?|days?)\b"
          r"|by default\b|automatically\b|(?:always|never) \w+s\b|resets? (?:at|in|every|on)\b)")
HEDGED = r"unverified|from memory|not (?:checked|verified|measured)|untested|measured|\bi (?:ran|checked|timed|think|believe|assume)\b|probably|\?\s*$"
DULL = set("this that with from then when will should about around there here have been were they them their what which your into also only just than each every everything nothing still does done after before once more most some very over under until while because".split())
_path = lambda cwd=None: os.path.join(store.STATE, "core-faults", store.project_key(cwd) + ".json")
_gb = lambda b: "%d GB" % round(b / 1e9) if b >= 1e9 else "%.1f GB" % (b / 1e9)
_safe = lambda s: str(s).encode("utf-8", "replace").decode("utf-8")
_mine = lambda f, sid: not f.get("kind", "").startswith("late:") or bool(sid) and f["kind"].startswith("late:%s:" % sid[:8])  # a late fault belongs to the session that started the job
lines = lambda cwd=None, sid="": [_fmt(f) for f in _load(_path(cwd))[0]["items"] if _mine(f, sid)]

def _load(p):
    empty = {"next": 1, "items": []}
    try:
        d = os.path.dirname(p)
        why, raw = (("a symlink", None) if os.path.islink(d) else ("not a directory", None) if os.path.lexists(d) and not os.path.isdir(d) else store.regular(p, True))
        if why or raw is None:
            return empty, ("sisi: fault list %s could not be read (%s)." % (p, why) if why else "")
        doc = json.loads(raw.decode("utf-8", "replace"))
        if not (isinstance(doc, dict) and isinstance(doc.get("items"), list)):
            raise ValueError("unexpected format")
        items = [x for x in doc["items"] if isinstance(x, dict) and type(x.get("id")) is int and x.get("state") in ("open", "started", "blocked") and isinstance(x.get("text"), str)]
        return {"next": doc["next"] if type(doc.get("next")) is int and doc["next"] > 0 else max((x["id"] for x in items), default=0) + 1, "items": items,
                "root": doc["root"] if isinstance(doc.get("root"), str) else ""}, ""  # root: the project folder a list belongs to, once it has recorded it
    except (OSError, ValueError, RecursionError, UnicodeError, KeyError, TypeError) as e:
        return empty, "sisi: fault list %s could not be read (%s)." % (p, _safe(" ".join(str(e).split())) or type(e).__name__)

def _fmt(f):
    s = max(0, int(time.time() - f["at"])) if type(f.get("at")) in (int, float) and f["at"] == f["at"] and abs(f["at"]) < 1e12 else 0
    age = "%ds" % s if s < 60 else "%dm" % (s // 60) if s < 3600 else "%dh" % (s // 3600) if s < 86400 else "%dd" % (s // 86400)
    return "#%d [%s, %s] %s%s" % (f["id"], f["state"], age, _safe(f["text"]), " — " + _safe(f["note"]) if f.get("note") else "")

def gate(cwd=None, sid=""):
    opened = [f for f in _load(_path(cwd))[0]["items"] if f["state"] == "open" and _mine(f, sid)]
    return BLOCK % "; ".join("#%d %s" % (f["id"], _safe(f["text"])) for f in opened) if opened else ""

def claim(path, last=""):
    """The first sentence of the turn's final message saying how a tool behaves or how long something takes, with none of its
    words in a tool call of this turn; "" when there is none. `last` is the message when the host gives it. Anything unreadable passes."""
    import re
    text, calls, rows = last, "", []
    try:
        with open(path, "rb") as f:
            f.seek(max(0, (size := os.fstat(f.fileno()).st_size) - 4_000_000))  # the end of a long transcript is enough
            rows = f.read().decode("utf-8", "replace").splitlines()[size > 4_000_000:]
    except (OSError, TypeError, ValueError):
        pass
    for row in rows:
        try:
            d = json.loads(row)
            kind, c = d["type"], d["message"]["content"]
            if d.get("isSidechain") or d.get("isMeta") or kind not in ("user", "assistant"):
                continue
            kinds = [b["type"] for b in c] if isinstance(c, list) else ["text"]
            if kind == "user" and "text" in kinds and "tool_result" not in kinds:
                text, calls = last, ""  # a request: the turn starts here
            for b in c if kind == "assistant" else ():
                text = (last or str(b["text"])) if b["type"] == "text" else text
                calls += json.dumps(b["input"]).lower() if b["type"] == "tool_use" else ""
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            continue
    for s in re.split(r"(?<=[.!?])\s+|\n+", re.sub(r"(?ms)```.*?(?:```|\Z)|^[ \t]*>[^\n]*", " ", text if isinstance(text, str) else "")):
        if (low := s.lower()) and re.search(CLAIMS, low) and not re.search(HEDGED, low) and (words := set(re.findall(r"[a-z][a-z0-9_-]{3,}", re.sub(CLAIMS, " ", low))) - DULL) and not any(w in calls for w in words):
            return CLAIM % s.strip(" \t-*#|")[:300]
    return ""

def add(cwd, text, kind="", flag="", fid=0, other=None):
    p, text = other or _path(cwd), store.clean(text)[:300]
    with store.lock(p):
        doc, err = _load(p)
        if err := err or ("%s is read-only" % p if os.path.exists(p) and not (os.stat(p).st_mode & 0o200) else ""):
            raise OSError(err)
        if flag:
            hit = next((f for f in doc["items"] if f["id"] == fid), None)
            if not hit:
                return None
            if hit.get("kind", "").startswith("late:") and (flag != "--fixed" or hit["kind"].startswith("late:%s:" % (store.current_session(cwd) or "")[:8])):
                raise OSError('#%d is a late worker fault; run `sisi judge WORKER good|bad|out "<why>"` or `sisi judge WORKER extend MINUTES "<reason>"`.' % fid)
            doc["items"] = [f for f in doc["items"] if f["id"] != fid] if flag == "--fixed" else doc["items"]
            hit.update(state=flag[2:], note=text)
        elif kind and any(f.get("kind") == kind for f in doc["items"]):
            return None
        elif len(doc["items"]) >= 50:
            raise OSError("already 50 open faults; fix or close some first")
        else:
            hit = {"id": doc["next"], "state": "open", "at": time.time(), "text": text, "note": "", **({"kind": kind} if kind else {})}
            doc["next"], doc["items"] = doc["next"] + 1, doc["items"] + [hit]
        if len((out := json.dumps({**doc, "root": doc.get("root") or ("" if other else store.project_root(cwd))})).encode("utf-8")) > 64000:  # another project's list (from _change) keeps the folder it recorded; this folder's records its own
            raise OSError("%s would exceed 64,000 bytes" % p)
        store.write(p, out)
    return hit

def clear(cwd, prefix, keep=()):
    if os.path.lexists(p := _path(cwd)):
        with store.lock(p):
            doc, err = _load(p)
            if not err and len(items := [f for f in doc["items"] if not (f.get("kind", "").startswith(prefix) and f.get("kind") not in keep)]) != len(doc["items"]):
                store.write(p, json.dumps({**doc, "root": doc.get("root") or store.project_root(cwd), "items": items}))

AUTO = ("disk_free", "disk_drop", "checkouts")  # the faults check() opens, and closes itself once under the limit again
HELD_SECONDS, QUICK_SECONDS, QUICK_ENTRIES, WALK_ENTRIES = 1800, 60, 20000, 5000000  # how long a measurement of the worktrees stands (a small walk: a minute); the most entries a walk visits
_sized = lambda b: "%d GB" % round(b / 1e9) if b >= 1e9 else "%d MB" % round(b / 1e6)
_first = lambda p: ((store.regular(p, True)[1] or b"").decode("utf-8", "replace").splitlines() or [""])[0].strip()

def _worktrees(cwd):
    """Folders of this repository's linked worktrees that are still on disk (git lists one whose folder is gone as prunable)."""
    try:
        cur, out = os.path.abspath(cwd or os.getcwd()), []
        while not os.path.lexists(g := os.path.join(cur, ".git")) and cur != os.path.dirname(cur):
            cur = os.path.dirname(cur)
        common = g if os.path.isdir(g) and not os.path.islink(g) else ""
        if not common and (line := _first(g)).startswith("gitdir:"):
            gd = os.path.normpath(os.path.join(cur, line[7:].strip()))
            cd = _first(os.path.join(gd, "commondir"))
            common = os.path.normpath(os.path.join(gd, cd)) if cd else (os.path.dirname(os.path.dirname(gd)) if os.path.basename(os.path.dirname(gd)) == "worktrees" else gd)
        if common and os.path.isdir(wt := os.path.join(common, "worktrees")):
            out = [os.path.dirname(p) for e in sorted(os.listdir(wt)) if (line := _first(os.path.join(wt, e, "gitdir"))) and os.path.isdir(os.path.dirname(p := os.path.normpath(os.path.join(wt, e, line))))]
        return out
    except OSError:
        return []

def _walk(paths):
    """(bytes, entries): st_blocks of everything below each path, links not followed, at most WALK_ENTRIES entries."""
    total, n, stack = 0, 0, list(paths)
    while stack and n < WALK_ENTRIES:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if n >= WALK_ENTRIES:
                        break
                    n += 1
                    try:
                        if not e.is_symlink():
                            st = e.stat(follow_symlinks=False)
                            total += st.st_blocks * 512
                            stat.S_ISDIR(st.st_mode) and stack.append(e.path)
                    except OSError:
                        pass
        except OSError:
            pass
    return total, n

def _measure(cwd):
    """`sisi fault --measure`: record what this repository's worktrees hold now, for the next hook run to judge. Prints nothing."""
    total, n = _walk(_worktrees(cwd))
    store.write(os.path.join(store.STATE, "core-held", store.project_key(cwd)), json.dumps([total, n < WALK_ENTRIES, time.time(), n]))

def _held(cwd):
    """The last measurement [bytes, whole, at, entries] of this repository's worktrees, or None while the first is being made.
    A walk that stopped at its bound proves only "at least". When its interval has passed, the old figure stands while
    `sisi fault --measure` measures again in the background, so the hook never waits for the walk (seconds on a big tree)."""
    p = os.path.join(store.STATE, "core-held", store.project_key(cwd))
    try:
        m = json.loads(store.regular(p, True)[1] or b"null")
        if not (isinstance(m, list) and len(m) == 4 and type(m[2]) in (int, float) and type(m[3]) is int and (m[0] is None or type(m[0]) is int)):
            m = None
        if m is None or time.time() - m[2] > (QUICK_SECONDS if m[3] <= QUICK_ENTRIES else HELD_SECONDS):
            store.write(p, json.dumps(m[:2] + [time.time(), m[3]] if m else [None, 0, time.time(), WALK_ENTRIES]))  # the stamp is written first: one hook run in the interval starts the walk
            with open(os.path.join(store.STATE, "core-held.log"), "ab") as log:
                subprocess.Popen([sys.executable, "-B", os.path.join(store.ROOT, "bin", "sisi"), "fault", "--measure", cwd], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True)
    except Exception:  # like the auto-update it is modelled on: silent on any failure, and the next interval tries again
        pass
    return m

def check(cwd, sid=""):
    cfg, hits, now = store.config(), [], {}
    pos = lambda k: type(cfg[k]) in (int, float) and cfg[k] > 0
    try:
        st = os.statvfs(cwd) if pos("disk_free_percent") or pos("disk_drop_percent") else None
        total, free = (st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize) if st else (0, 0)
        if total > 0 and pos("disk_free_percent"):
            now["disk_free"] = "the disk is now %d%% full (%s free)" % (round(100 * (total - free) / total), _gb(free))
            free * 100 < cfg["disk_free_percent"] * total and hits.append(("disk_free", "The disk holding this project is %d%% full (%s free). Find what this work made (copies, checkouts, build folders) and remove it." % (round(100 * (total - free) / total), _gb(free))))
    except OSError:
        pass
    trees = _worktrees(cwd) if pos("checkouts") or pos("disk_drop_percent") else []
    if pos("checkouts"):
        now["checkouts"] = "now %d worktrees (limit %d)" % (len(trees), cfg["checkouts"])
        len(trees) > cfg["checkouts"] and hits.append(("checkouts", "This repository has %d checkouts. Remove the ones whose work is merged or abandoned." % len(trees)))
    if pos("disk_drop_percent") and total > 0 and (m := [0, 1] if not trees else _held(cwd)) and type(m[0]) is int and (m[1] or m[0] * 100 > cfg["disk_drop_percent"] * total):
        least, limit = "" if m[1] else "at least ", cfg["disk_drop_percent"] * total / 100
        now["disk_drop"] = "now %d worktrees hold %s%s (the limit is %s)" % (len(trees), least, _sized(m[0]), _sized(limit))
        m[0] * 100 > cfg["disk_drop_percent"] * total and hits.append(("disk_drop", "This repository's worktrees (%d) hold %s%s of files (the limit is %s). Remove the ones whose work is merged or abandoned, with their build folders." % (len(trees), least, _sized(m[0]), _sized(limit))))
    doc, err = _load(_path(cwd))
    have, unsaved, shut = {f.get("kind") for f in doc["items"]}, [], []
    for kind, text in [h for h in hits if h[0] not in have]:
        try:
            add(cwd, text, kind)
        except OSError:
            unsaved.append("[open] " + text)
    for f in doc["items"]:
        if f.get("kind") in now and f["kind"] not in [h[0] for h in hits]:  # its measurement is under the limit: closed, with the measurement
            try:
                (hit := add(cwd, now[f["kind"]], flag="--fixed", fid=f["id"])) and shut.append(_fmt(hit))
            except OSError:
                pass
    ls = ([] if err else lines(cwd, sid)) + unsaved
    return "\n".join(["sisi: " + x for x in shut] + ([err] if err else []) + ([HEAD] + ls[:10] + (["and %d more: sisi fault" % (len(ls) - 10)] if len(ls) > 10 else []) if ls else []))

def _change(cwd, text, flag, fid):
    """(the fault, what to say about where it was) for `--started|--blocked|--fixed N`, found by its id wherever this runs: the list of the
    project the hook used for this session when that is knowable, else this folder's own; when neither holds #N, the only other list that
    does. Several or none: nothing changes, and the second item says so with the `cd` that reaches each project."""
    folder, own = os.path.join(store.STATE, "core-faults"), store.project_key(cwd) + ".json"
    try: key = json.loads(store.read(store._session_path(sid)) or "{}").get("project") if (sid := store.current_session(cwd)) else ""
    except (ValueError, AttributeError): key = ""
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    held = [(n, d["root"], f) for n in names if n.endswith(".json") and n != own for d in (_load(os.path.join(folder, n))[0],) for f in d["items"] if f["id"] == fid]
    session = key + ".json" if isinstance(key, str) and key + ".json" in names and key + ".json" != own else ""  # a name from the folder itself, never a path from the session file
    for n in filter(None, (session, own, held[0][0] if len(held) == 1 else "")):
        if hit := add(cwd, text, flag=flag, fid=fid, other=None if n == own else os.path.join(folder, n)):
            return hit, "" if n == own else "sisi: #%d is in the project at %s, not this folder." % (fid, next((r for q, r, _ in held if q == n), "") or n[:-5])
    return None, "\n".join(["sisi fault: #%d is in %d projects and this folder is none of them, so nothing changed. Run it again from the one you mean:" % (fid, len(held))]
                           + ["  %s   %s" % ("cd " + r if r else "%s (its folder is not recorded yet)" % n[:-5], _fmt(f)) for n, r, f in held]) if len(held) > 1 \
        else "sisi fault: #%d not found here or in any other project sisi keeps faults for; %s" % (fid, USAGE)

def run(args, cwd=None):
    if args[:1] == ["--measure"]:
        _measure(args[1] if len(args) > 1 else cwd or os.getcwd())
        return 0
    if not args:
        doc, err = _load(_path(cwd))
        return print(err) or 1 if err else print("\n".join(_fmt(f) for f in doc["items"]) or "no open faults.") or 0
    flag = args[0] if args[0] in ("--started", "--blocked", "--fixed") else ""
    body = store.clean(" ".join(args[2:] if flag else args))[:300]
    if (flag and not (len(args) >= 3 and args[1].isascii() and args[1].isdigit() and len(args[1]) <= 9 and int(args[1]) > 0)) or (not flag and args[0].startswith("-")) or len(body.split()) < 4:
        return print(USAGE) or 1
    try:
        hit, said = _change(cwd, body, flag, int(args[1])) if flag else (add(cwd, body), "")
    except OSError as e:
        return print(str(e) if str(e).startswith("sisi:") else "sisi fault: %s" % e) or 1
    return print(_fmt(hit) + ("\n" + said if said else "")) or 0 if hit else print(said) or 1
