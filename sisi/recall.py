"""`sisi recall WORDS`: search what the person and the agent said in past sessions. The hooks note where each session's
transcript is (recall/sessions.jsonl in the store). The index (recall.db) holds only the words of user and assistant
messages, as a contentless full-text table plus where each message is; a hit is read back from its transcript, never
stored. Without FTS5 nothing is indexed: the noted transcripts are scanned. Both work inside a few seconds a call."""
import collections, contextlib, fcntl, glob, heapq, itertools, json, os, re, sqlite3, stat, sys, time, unicodedata
from . import store

FTS = "CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(text, content='', columnsize=0)"
CAP, TURN, BUDGET, LIST, ROWS = 4 << 20, 64000, 3.0, 20000, 3000  # the longest line read, in bytes; the most text indexed of one message; seconds spent indexing or scanning a call; the most transcripts listed beside a noted one's folder; the most matches read back, newest first, for one search
TOKEN, CONTROL = re.compile(r"[^\W_]+"), re.compile("[\x00-\x1f\x7f-\x9f]")
USAGE = "usage: sisi recall [--all] [-n N] WORDS...   (messages of past sessions holding every word; a quoted argument is a phrase)\n       sisi recall [-n N] --rule START   (where a rule starting so was learned)"


def _fts():
    """Whether this SQLite has FTS5: only a missing module says no."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute(FTS)
    except sqlite3.OperationalError as e:
        if "no such module" not in str(e):
            raise
        return False
    finally:
        db.close()
    return True


def _open():
    """The index, the person's alone and disposable: a damaged file is deleted and built again, a link or unwritable place raises."""
    path = store.data("recall.db")
    again = True
    for tries in range(50):
        db = None
        try:
            os.close(os.open(path, os.O_CREAT | os.O_NOFOLLOW, 0o600))
            os.chmod(path, 0o600)
            db = sqlite3.connect(path, timeout=5, isolation_level=None)  # the busy timeout lets two first opens take turns
            db.execute("PRAGMA journal_mode=WAL")  # a search never waits for another process's indexing
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                if db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                    raise sqlite3.DatabaseError("an index of an older kind")
                db.execute(FTS)  # rowid = turns.id; no message text is stored
                db.execute("CREATE TABLE turns(id INTEGER PRIMARY KEY AUTOINCREMENT, file, line, off, role, time)")  # off: where the line starts
                db.execute("CREATE INDEX turns_file ON turns(file)")
                db.execute("CREATE TABLE files(id INTEGER PRIMARY KEY, path UNIQUE, project, ino, off, line, scan)")  # scan: how far a still unfinished overlong line was read
                db.execute("PRAGMA user_version=1")
            db.execute("COMMIT")
            db.isolation_level = ""
            return db
        except sqlite3.OperationalError as e:
            db and db.close()
            if "locked" not in str(e) or tries == 49:
                raise
            time.sleep(0.1)  # another first open is switching the file to WAL: its busy wait does not cover that
        except sqlite3.DatabaseError:
            db and db.close()
            if not again:
                raise
            again = False
            for ext in ("", "-wal", "-shm"):
                with contextlib.suppress(OSError):
                    os.remove(path + ext)


def _file(path):
    """A transcript opened for reading, or None when it is gone, a link or not a regular file."""
    try:
        f = open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK))
    except (OSError, ValueError):
        return None
    if stat.S_ISREG(os.fstat(f.fileno()).st_mode):
        return f
    f.close()


def _lines(f, st):
    """Yield (number, start, raw) for each complete line of f from st = [offset, lines so far, scanned-through]; raw is None for a line
    over CAP. st follows the reading: an unfinished overlong line is remembered as scanned, so it is not read from its start again."""
    f.seek(pos := max(st[0], st[2]))
    while True:
        last = head = f.readline(CAP)
        pos += len(head)
        while len(last) == CAP and last[-1:] != b"\n":
            last = f.readline(CAP)
            pos += len(last)
        start = st[0]
        if last[-1:] != b"\n":  # the end, or a line still being written
            st[2] = pos if pos - start > CAP else 0
            return
        st[:] = [pos, st[1] + 1, 0]
        yield st[1], start, head if pos - start <= CAP else None


def _when(o, default):
    """A line's own `timestamp` (ISO text, seconds or milliseconds) as seconds, else `default`."""
    v = o.get("timestamp")
    try:
        if isinstance(v, str):
            from datetime import datetime
            t = datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        else:
            t = v / 1000 if v > 1e11 else float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return t if 0 < t < 4e9 else default


def _turn(raw, default=0):
    """(role, text, time) of a transcript line that is a user or assistant message, else None. Only text blocks count: no tool
    calls or results, no thinking, no request or attachment records. Claude Code, Codex and the like nest the message differently."""
    try:
        o = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(o, dict):
        return None
    inner = [v for k in ("message", "payload") if isinstance(v := o.get(k), dict)]
    role = next((r for r in (o.get("role"), *(v.get("role") for v in inner), o.get("type")) if r in ("user", "assistant")), None)
    body = inner[0] if inner else o
    c = body.get("content", body.get("text"))
    parts = [c] if isinstance(c, str) else [i.get("text") for i in c if isinstance(i, dict) and i.get("type") in ("text", "input_text", "output_text")] if isinstance(c, list) else []
    text = "\n".join(p for p in parts if isinstance(p, str) and p.strip())
    return (role, text, _when(o, default)) if role and text else None


def _fallback(st):
    return st.st_mtime if 0 < st.st_mtime < 4e9 else time.time()


def _read(db, fid, path, deadline):
    """Index the messages one transcript gained since last time. False when the time ran out before its end."""
    if not (f := _file(path)):
        return True
    with f:
        s = os.fstat(f.fileno())
        off, n, scan, ino = db.execute("SELECT off, line, scan, ino FROM files WHERE id = ?", (fid,)).fetchone()
        if (ino and ino != s.st_ino) or s.st_size < max(off, scan):  # replaced by another file: begin it again
            db.execute("DELETE FROM turns WHERE file = ?", (fid,))
            off = n = scan = 0
        elif s.st_size == max(off, scan):
            return True
        st, more, default = [off, n, scan], True, _fallback(s)
        for n, start, raw in _lines(f, st):
            if t := raw and _turn(raw, default):
                db.execute("INSERT INTO words(rowid, text) VALUES(?, ?)", (db.execute("INSERT INTO turns(file, line, off, role, time) VALUES(?,?,?,?,?)", (fid, n, start, t[0], t[2])).lastrowid, t[1][:TURN]))
            if n % 256 == 0 and time.monotonic() > deadline:
                more = False
                break
        db.execute("UPDATE files SET off = ?, line = ?, scan = ?, ino = ? WHERE id = ?", (*st, s.st_ino, fid))
        db.commit()
        return more


def _compact(path):
    """One record per transcript, the newest, under the flock the hooks' appends take; mode 0600."""
    with contextlib.suppress(OSError), open(path, "r+b", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        keep = {}
        for line in f.read().splitlines():
            with contextlib.suppress(ValueError, RecursionError, AttributeError):
                if isinstance(p := json.loads(line).get("path"), str):
                    keep.pop(p, None)
                    keep[p] = line
        f.seek(0)
        f.write(b"".join(l + b"\n" for l in keep.values()))
        f.truncate()
        os.fchmod(f.fileno(), 0o600)


def _around(noted):
    """The transcripts beside the noted ones, newest first: ordinary .jsonl files in the folder of each and in the folders next to it, no deeper, no links."""
    skip, got = {"/", store.HOME}, {}
    for up in {os.path.dirname(d) for p in noted if (d := os.path.dirname(p)) not in skip} - skip:
        for p in itertools.islice(glob.iglob(glob.escape(up) + "/*/*.jsonl"), LIST):
            with contextlib.suppress(OSError):
                if stat.S_ISREG((s := os.lstat(p)).st_mode) and not os.path.islink(os.path.dirname(p)) and p not in noted:
                    got[p] = s.st_mtime
    return {p: {} for p in sorted(got, key=got.get, reverse=True)}


def _cwd(path):
    """The project of a transcript nobody noted: that of the first `cwd` text in its first 50 lines, else none."""
    if f := _file(path):
        with f:
            for _, _, raw in itertools.islice(_lines(f, [0, 0, 0]), 50):
                with contextlib.suppress(ValueError, RecursionError, AttributeError, TypeError):
                    if isinstance(c := json.loads(raw).get("cwd"), str) and c:
                        return store.project_root(c)
    return ""


def _noted():
    """The transcripts the hooks noted, newest note first, then those found beside them: {path: record}, {} for a found one. A path noted twice has its newest record."""
    recs, noted = store.records(os.path.join("recall", "sessions.jsonl")), {}
    for r in recs:
        if isinstance(r.get("path"), str):
            noted.pop(r["path"], None)
            noted[r["path"]] = r
    noted = dict(reversed(noted.items()))
    return {**noted, **(found := _around(noted))}, len(recs) + len(found)  # the count has the found ones too: only fewer notes than records means compacting


def _index(db, noted, deadline):
    """Bring the index up to date, newest transcripts first, until the time is up: (transcripts up to date, noted). None while another indexes."""
    with store.lock("recall", wait=False) as ok:
        if not ok:
            return None
        for fid, path in db.execute("SELECT id, path FROM files").fetchall():
            if not os.path.lexists(path):  # a transcript that is gone takes its rows with it
                db.execute("DELETE FROM turns WHERE file = ?", (fid,))
                db.execute("DELETE FROM files WHERE id = ?", (fid,))
        db.commit()
        done = 0
        for path, r in noted.items():
            if time.monotonic() > deadline:
                break
            new = db.execute("INSERT OR IGNORE INTO files(path, ino, off, line, scan) VALUES(?, 0, 0, 0, 0)", (path,)).rowcount
            if r or new:  # a found transcript has its project read once
                db.execute("UPDATE files SET project = ? WHERE path = ?", (str(r.get("cwd") or "") if r else _cwd(path), path))
            if not _read(db, db.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()[0], path, deadline):
                break
            done += 1
        return done, len(noted)


def _find(text, word):
    """Where the word (a phrase's words in a row, anything but letters and digits between) is in the text, in any case, as a match or None."""
    return re.search(r"(?<![^\W_])%s(?![^\W_])" % r"[\W_]+".join(map(re.escape, TOKEN.findall(word))), text, re.I)


def _hit(text, words):
    """Every word (a quoted argument is a phrase) is in the text, whole words in a row, in any case, accents ignored as FTS5 ignores them."""
    fold = lambda x: " ".join(TOKEN.findall("".join(c for c in unicodedata.normalize("NFKD", x.lower()) if not unicodedata.combining(c))))
    return all(_find(text, w) for w in words) or all(" %s " % fold(w) in " %s " % fold(text) for w in words)  # the quick look finds the words as written


def _line(text, words):
    """What makes two turns copies of each other: the line of the text holding the first word found (all of the text if none), spaces squeezed."""
    at = min([m.start() for w in words if (m := _find(text, w))], default=None)
    return " ".join((text if at is None else text[:at].rsplit("\n", 1)[-1] + text[at:].split("\n", 1)[0]).split())


def _piece(text, words, wide=300):
    """About `wide` characters of the text around the first word found, redacted and without control characters."""
    low = text.lower()
    at = min([i for w in words if (i := low.find(w.lower())) >= 0] or [0])
    return store.clean(CONTROL.sub(" ", ("… " if at > 80 else "") + text[max(0, at - 80):at + wide - 80] + (" …" if len(text) > at + wide - 80 else "")))


def _back(path, off, words):
    """The message that starts at byte `off` of the transcript, if the line is still the same kind of message holding the words."""
    if not (f := _file(path)):
        return None
    with f:
        f.seek(off)
        raw = f.readline(CAP)
        t = raw.endswith(b"\n") and _turn(raw)
        return t if t and _hit(t[1], words) else None


def _indexed(words, project, noted, deadline, n):
    db = _open()
    try:
        got = _index(db, noted, deadline)
        q = "SELECT f.path, t.line, t.off, f.project, t.role, t.time FROM words JOIN turns t ON t.id = words.rowid JOIN files f ON f.id = t.file WHERE words MATCH ?%s ORDER BY t.time DESC, t.id DESC LIMIT ?" % (" AND f.project = ?" if project else "")
        try:
            rows, out = db.execute(q, [" AND ".join('"%s"' % w.replace('"', '""') for w in words)] + ([project] if project else []) + [ROWS]), {}
            for path, line, off, proj, role, when in rows:  # newest first: turns with the same matched line are one result, the newest, with their count and the oldest date
                if t := _back(path, off, words):
                    g = out.setdefault(_line(t[1], words), [when, proj, path, line, role, _piece(t[1], words), 0, 0])
                    g[6:] = g[6] + 1, when
        except sqlite3.OperationalError:
            out = {}  # words with nothing in them to look for
        return list(out.values())[:n], "indexed %d of %d transcripts; run again to finish" % got if got and got[0] < got[1] else ""
    finally:
        db.close()


def _scanned(words, project, noted, deadline, n):
    """No FTS5: read the noted transcripts' messages, newest note first, for as long as the time allows."""
    best, seen = [], 0
    for path, r in noted.items():
        if time.monotonic() > deadline:
            break
        seen += 1
        r = r or {"cwd": _cwd(path)}
        if (project and r.get("cwd") != project) or not (f := _file(path)):
            continue
        with f:
            default = _fallback(os.fstat(f.fileno()))
            for line, off, raw in _lines(f, [0, 0, 0]):
                if (t := raw and _turn(raw, default)) and _hit(t[1], words):
                    heapq.heappush(best, (t[2], str(r.get("cwd") or ""), path, line, t[0], _piece(t[1], words)))
                    len(best) > n and heapq.heappop(best)
    return sorted(best, reverse=True), "searched %d of %d transcripts (the time is up; this Python has no FTS5, so nothing is indexed)" % (seen, len(noted)) if seen < len(noted) else ""


def _rule(start, n):
    """Where rules starting so were learned: the last few messages before the line each was recorded at."""
    start = re.sub(r"^\s*[-*]\s+", "", start)
    recs = [r for r in store.records("rules/sources.jsonl") if isinstance(r.get("rule"), str) and r["rule"].lower().startswith(start.lower())][-n:]
    for r in recs[::-1]:
        print("%s [%s %s]" % (store.clean(CONTROL.sub(" ", r["rule"])), r.get("scope"), r.get("time")))
        t, line, tail = r.get("transcript"), r.get("line"), collections.deque(maxlen=6)
        if not isinstance(t, str) or not isinstance(line, int) or not (f := _file(t)):
            print("    (its transcript was not recorded, or is gone)")
            continue
        with f:
            for k, _, raw in _lines(f, [0, 0, 0]):
                if k > line:
                    break
                (m := raw and _turn(raw)) and tail.append((k, m[0], m[1]))
        for k, role, text in tail:
            print("    %s:%s %s: %s" % (t, k, role, _piece(text, [], 400)))
        tail or print("    (no messages before line %s)" % line)
    recs or print("No recorded source for a rule starting \"%s\"." % store.clean(CONTROL.sub(" ", start)))


def run(args, cwd=None):
    words, n, everywhere, rule, it = [], "8", False, None, iter(args)
    for a in it:
        if a == "--all":
            everywhere = True
        elif a == "-n":
            n = next(it, "")
        elif a == "--rule":
            rule = " ".join(it)
        elif a.strip():
            words.append(a.strip())
    if not n.isascii() or not n.isdigit() or int(n) < 1 or not (words or (rule and rule.strip())):
        print(USAGE)
        return 1
    getattr(sys.stdout, "reconfigure", lambda **k: None)(errors="replace")  # a terminal that is not UTF-8 gets ? for a letter, not a traceback
    if rule is not None:
        return _rule(rule.strip(), int(n)) or 0
    project, deadline = None if everywhere else store.project_root(cwd), time.monotonic() + BUDGET
    noted, count = _noted()
    try:
        out, note = (_indexed if _fts() else _scanned)(words, project, noted, deadline, int(n))
    except (OSError, sqlite3.Error) as e:
        print("The recall index cannot be used (%s). It holds nothing that is not in your transcripts: remove it and try again." % store.clean(str(e)))
        return 1
    if count > len(noted):
        _compact(store.data("recall", "sessions.jsonl"))
    for t, proj, path, line, role, piece, *more in out:
        print(CONTROL.sub(" ", "%s %s %s:%s %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime(t)), os.path.basename(proj) or proj, path, line, role)) + "\n    " + piece + (" (%d copies, first %s)" % (more[0], time.strftime("%Y-%m-%d", time.localtime(more[1]))) if more and more[0] > 1 else ""))
    out or print("No past message %s holds all of that." % ("in any project" if everywhere else "in this project's sessions") + ("" if everywhere else " `sisi recall --all WORDS...` searches every project."))
    note and print(note)
    return 0
