"""`sisi recall WORDS`: search the raw record of past sessions. The hooks note where each session's transcript is
(recall/sessions.jsonl in the store); the index (recall.db) is brought up to date here, each time it is searched."""
import hashlib, json, os, sqlite3, stat, time
from . import store

COLS = "text, pkey, session, path, line, project, role"  # pkey: the project as one word, so a search can be kept to it
FTS = "CREATE VIRTUAL TABLE IF NOT EXISTS turns USING fts5(text, pkey, session UNINDEXED, path UNINDEXED, line UNINDEXED, project UNINDEXED, role UNINDEXED)"
CAP, TURN = 4 << 20, 64000  # the longest line read, in bytes (a longer one is counted and skipped); the most text kept of one turn


def _key(project):
    return "p" + hashlib.sha1(project.encode("utf-8", "replace")).hexdigest()[:16]


def _open():
    """The index, the person's alone. Its table is full-text where this SQLite has FTS5, else a plain one."""
    path = store.data("recall.db")
    os.close(os.open(path, os.O_CREAT | os.O_NOFOLLOW, 0o600))
    os.chmod(path, 0o600)
    db = sqlite3.connect(path, timeout=2)
    db.execute("PRAGMA journal_mode=WAL")  # a search never waits for another process's indexing
    db.execute("PRAGMA synchronous=NORMAL")  # safe with the line above, and each transcript's commit costs no disk flush
    try:
        db.execute(FTS)
    except sqlite3.OperationalError:
        db.execute("CREATE TABLE IF NOT EXISTS turns(%s)" % COLS)
    db.execute("CREATE TABLE IF NOT EXISTS files(path PRIMARY KEY, off, line)")
    return db


def _text(o, out, key=""):
    """Every string under a `text` or `content` key, however deeply the host nests it."""
    if isinstance(o, str):
        key in ("text", "content") and o.strip() and out.append(o)
    elif isinstance(o, dict):
        [_text(v, out, k) for k, v in o.items()]
    elif isinstance(o, list):
        [_text(v, out, key) for v in o]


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


def _read(db, path, session, project, off, n):
    """Index the complete lines of one transcript past byte `off` (its first `n` lines): the turns added."""
    try:
        f = open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK))
    except OSError:
        return 0  # gone, a link or a folder
    with f:
        st, added, key = os.fstat(f.fileno()), 0, _key(project)
        if not stat.S_ISREG(st.st_mode) or st.st_size == off:
            return 0
        if st.st_size < off:  # replaced by a shorter file: start it again
            db.execute("DELETE FROM turns WHERE path = ?", (path,))
            off = n = 0
        f.seek(off)
        while True:
            raw = f.readline(CAP)
            size = len(raw)
            while len(raw) == CAP and not raw.endswith(b"\n"):
                raw = f.readline(CAP)
                size += len(raw)
            if not raw.endswith(b"\n"):
                break  # the end, or a line still being written: next time
            off, n, out = off + size, n + 1, []
            try:
                o = json.loads(raw) if size == len(raw) else None
                _text(o if isinstance(o, dict) else None, out)
            except (ValueError, RecursionError):
                continue
            if not out:
                continue
            inner = [v.get("role") for k in ("message", "payload") if isinstance(v := o.get(k), dict)]
            role = next((r for r in (o.get("role"), *inner, o.get("type")) if r in ("user", "assistant")), "other")
            rowid = (int(_when(o, st.st_mtime) * 1000) << 20) + n % (1 << 20)  # newest first is highest first, with no sort
            while True:
                try:
                    db.execute("INSERT INTO turns(rowid, %s) VALUES(?,?,?,?,?,?,?,?)" % COLS, (rowid, "\n".join(out)[:TURN], key, session, path, n, project, role))
                    break
                except sqlite3.IntegrityError:
                    rowid += 1 << 20  # another file's line at the same millisecond and number
            added += 1
        db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?)", (path, off, n))
        db.commit()
    return added


def index():
    """Read what each noted transcript gained since the last search: the turns added. Does nothing while another process indexes."""
    with store.lock("recall", wait=False) as ok:
        if not ok:
            return 0
        db = _open()
        seen = {p: (off, n) for p, off, n in db.execute("SELECT path, off, line FROM files")}
        noted = {r["path"]: r for r in reversed(store.records(os.path.join("recall", "sessions.jsonl"))) if isinstance(r.get("path"), str)}
        return sum(_read(db, p, str(r.get("session") or ""), str(r.get("cwd") or ""), *seen.get(p, (0, 0))) for p, r in noted.items())


def run(args, cwd=None):
    words, n, everywhere, it = [], "8", False, iter(args)
    for a in it:
        if a == "--all":
            everywhere = True
        elif a == "-n":
            n = next(it, "")
        elif a.strip():
            words.append(a.strip())
    if not words or not n.isdigit():
        print("usage: sisi recall [--all] [-n N] WORDS...   (turns of past sessions holding every word; a quoted argument is a phrase)")
        return 1
    try:
        index()
    except sqlite3.Error:
        pass  # search what is there
    db, key = _open(), _key(store.project_root(cwd))
    if "VIRTUAL" in db.execute("SELECT sql FROM sqlite_master WHERE name = 'turns'").fetchone()[0]:
        where = "turns MATCH ?"
        params = ["text:(%s)" % " AND ".join('"%s"' % w.replace('"', '""') for w in words) + ("" if everywhere else ' AND pkey:"%s"' % key)]
    else:
        where = " AND ".join(["text LIKE ? ESCAPE '\\'"] * len(words) + ([] if everywhere else ["pkey = ?"]))
        params = ["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for w in words] + ([] if everywhere else [key])
    try:
        rows = db.execute("SELECT rowid, text, path, line, project, role FROM turns WHERE %s ORDER BY rowid DESC LIMIT ?" % where, params + [int(n)]).fetchall()
    except sqlite3.OperationalError:
        rows = []  # words with nothing in them to look for
    for rowid, text, path, line, project, role in rows:
        low = text.lower()
        at = min([i for w in words if (i := low.find(w.lower())) >= 0] or [0])
        piece = ("… " if at > 80 else "") + text[max(0, at - 80):at + 220] + (" …" if len(text) > at + 220 else "")
        print("%s %s %s:%s %s\n    %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime((rowid >> 20) / 1000)), os.path.basename(project) or project, path, line, role, store.clean(piece)))
    rows or print("No past turn %s holds all of that." % ("in any project" if everywhere else "in this project's sessions") + ("" if everywhere else " `sisi recall --all WORDS...` searches every project."))
    return 0
