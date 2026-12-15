"""Where sisi keeps things, and the few file operations the rest uses."""
import contextlib, fcntl, hashlib, json, os, re, shutil, stat, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
HOME = os.path.expanduser("~")
NOTE = "This project's learned rules are in `.sisi/rules.md`. Read that file before any work here and follow it."
NOTE_RE = re.compile(r"^<!-- sisi:begin -->\r?\n" + re.escape(NOTE) + r"\r?\n<!-- sisi:end -->(?:\r?\n|$)", re.M)
SECRET = re.compile(r"\b(sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{20,}|xox[abp]-[a-z0-9-]{10,}|akia[0-9a-z]{16}|[a-f0-9]{40,})|\b(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*\S+", re.I)

def clean(text):
    return SECRET.sub("<redacted>", " ".join(str(text or "").encode("utf-8", "replace").decode("utf-8").split()))
def _where(own, xdg, fallback):
    """The folder in the environment variable `own`, else `xdg`/sisi, else the default under the home."""
    base = os.environ.get(xdg)
    return os.environ.get(own) or (os.path.join(base, "sisi") if base else os.path.join(HOME, *fallback, "sisi"))

DATA = _where("SISI_DATA", "XDG_DATA_HOME", (".local", "share"))
STATE = _where("SISI_STATE", "XDG_STATE_HOME", (".local", "state"))
LIB = os.environ.get("SISI_LIB") or os.path.join(HOME, ".local", "lib", "sisi")
GIT_ERROR = ""  # why the last git call that failed did: the first line of its stderr, or the error

# Every setting there is. The person overrides one under "core" in config.json in their store.
DEFAULTS = {"gate": True, "meter": True, "direct_calls": 8, "direct_extension": 8,
            "rules_lines": 30, "rules_chars": 4000, "organize_after": 8, "audit_after": 12, "research_days": 3, "shell_workers": False, "enforce": True,
            "worker_minutes": 90, "retro_minutes": 5, "disk_free_percent": 20, "disk_drop_percent": 5, "checkouts": 8,
            "auto_update": True, "update_hours": 24, "update_url": "https://github.com/swaits/sisi", "offered_hours": 24,
            "deny_shell": [[r"\b(pkill\s+-f|killall)\b", "kill a worker by its exact PID after checking its output is not wanted; never a broad pkill -f or killall"],
                           [r"\bgit\s+push\b(?:[^|;&\n]|&(?!&))*\|(?!\|)", "gate a push on its own exit code; never pipe it into a filter that hides a failure"]]}

def config():
    cfg = dict(DEFAULTS)
    try:
        mine = json.loads(read(os.path.join(DATA, "config.json")) or "{}").get("core") or {}
        cfg.update({k: v for k, v in mine.items() if k in DEFAULTS})
    except (ValueError, AttributeError):
        pass
    return cfg


def harness():
    """Name of the tool running this: the first canon entry whose "here" env var is set, else unknown."""
    try:
        table = json.loads(read(os.path.join(ROOT, "canon", "harnesses.json")) or "[]")
    except ValueError:
        table = []
    return next((re.sub(r"[^a-z0-9._-]+", "-", (h["name"] + "-" + v).lower())[:60] for h in table if isinstance(h, dict) and (v := os.environ.get(h.get("here") or ""))), "unknown")


def data(*parts):
    path = os.path.join(DATA, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def read(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def records(name, limit=2000000):
    """The JSON objects in a data file, one per line; a damaged or non-object line is skipped."""
    p, out = name if os.path.isabs(name) else data(name), []
    try:
        with open(p, "rb", opener=lambda q, f: os.open(q, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode):
                return out
            if info.st_size > limit:
                f.seek(info.st_size - limit - 1)
                raw = f.read(limit + 1).partition(b"\n")[2]
            else:
                raw = f.read(limit)
    except OSError:
        return out
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            o = json.loads(line)
        except (ValueError, RecursionError):
            continue
        out += [o] if isinstance(o, dict) else []
    return out


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        with contextlib.suppress(OSError):
            os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))  # a rewritten file keeps its permissions
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def append(path, line, once=False):
    line = line.rstrip("\n").encode() + b"\n"
    with contextlib.suppress(OSError) if once else contextlib.nullcontext():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a+b", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as f:
            fcntl.flock(f, fcntl.LOCK_EX); f.seek(0); raw = f.read(64001)
            (not once or len(raw) <= 64000 and b"\0" not in raw and line[:-1] not in raw.splitlines()) and f.write(line)


def git(args, cwd, timeout=15):
    # A repository named by the caller's environment (a git hook sets GIT_DIR) must not decide which project this folder is.
    global GIT_ERROR
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")}
    env["GIT_OPTIONAL_LOCKS"] = "0"  # a plain `git status` holds index.lock while it runs, and a commit started then fails on it
    try:
        r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        r = subprocess.CompletedProcess(args, 1, "", str(e))
    GIT_ERROR = (r.stderr.strip().partition("\n")[0] or "git exited with %d" % r.returncode) if r.returncode else ""
    return r.returncode, r.stdout


def commit(message, *paths, put=None):
    """One commit in the person's store holding only these paths, so the change can be undone on its own. `put` ({path: text})
    is written under the lock and committed too: another process's `git add` never reads a file as it is replaced."""
    if not history():
        return False  # no store of its own: git here would act on a repository around it
    with lock("store"):
        [write(p, text) for p, text in (put or {}).items()]
        rel = [os.path.relpath(p, DATA) for p in (*paths, *(put or {}))]
        return (git(["add", "-A", "--"] + rel, DATA)[0] == 0 and
                (git(["status", "--porcelain", "--"] + rel, DATA) == (0, "") or
                 git(["-c", "user.name=sisi", "-c", "user.email=sisi@localhost", "commit", "-q", "-m", message, "--"] + rel, DATA)[0] == 0))


def settle(*paths):
    """Before sisi writes these store files, commit by itself what is already uncommitted in them, so undoing sisi's change leaves it."""
    history()
    dirty = [p for p in paths if git(["status", "--porcelain", "--", os.path.relpath(p, DATA)], DATA)[1]]
    return not dirty or commit("rules changed outside sisi", *dirty)


def history():
    """Start the store's git history once, holding the rules as they are, so no undo goes back past them. It is built to
    one side and renamed in whole, so a `.git` there is always a finished one. True when the store has it."""
    done = os.path.join(DATA, ".git")
    if not os.path.lexists(done):
        with lock("store"):
            if not os.path.lexists(done):
                new = os.path.join(DATA, ".git.new")
                shutil.rmtree(new, ignore_errors=True)  # left by a creator that was killed
                at = ["--git-dir=" + os.path.join(new, ".git"), "--work-tree=" + DATA]
                git(["init", "-q", new], DATA)
                git(at + ["add", "-A", "--", "rules"], DATA)
                if git(at + ["-c", "user.name=sisi", "-c", "user.email=sisi@localhost", "commit", "-q", "--allow-empty", "-m", "rules before sisi kept history"], DATA)[0] == 0:
                    os.rename(os.path.join(new, ".git"), done)
                shutil.rmtree(new, ignore_errors=True)
    return os.path.lexists(done)


_roots = {}


def root(cwd=None):
    """(project root, inside a git directory or bare repository). In git the root is the main checkout's, shared by
    its worktrees; when git cannot answer, the nearest folder holding `.git`; outside git, the folder itself."""
    cwd = os.path.abspath(cwd or os.getcwd())
    if cwd not in _roots:
        rc, out = git(["rev-parse", "--path-format=absolute", "--is-inside-git-dir", "--git-common-dir", "--show-toplevel"], cwd)
        inside, common, top = (out.splitlines() + ["", "", ""])[:3]
        cur = cwd
        while rc and inside != "true" and not os.path.lexists(os.path.join(cur, ".git")) and cur != os.path.dirname(cur):
            bare = os.path.basename(cur) == ".git" or all(os.path.exists(os.path.join(cur, n)) for n in ("HEAD", "objects", "refs"))
            inside, cur = ("true", cur) if bare else ("", os.path.dirname(cur))
        top = os.path.dirname(common) if os.path.basename(common) == ".git" else top if rc == 0 else cur if os.path.lexists(os.path.join(cur, ".git")) else cwd
        _roots[cwd] = (cwd, True) if inside == "true" else (top, False)
    return _roots[cwd]


def project_root(cwd=None):
    """The project a folder belongs to. Every checkout of one repository is the same project."""
    return root(cwd)[0]


def project_key(cwd=None):
    root = project_root(cwd)
    return "%s-%s" % (os.path.basename(root) or "root", hashlib.sha1(root.encode()).hexdigest()[:8])


def regular(path, load=False):
    """("", bytes|None) if `path` is absent or a regular non-link file within 64,000 bytes, else (reason, None)."""
    try:
        st = os.lstat(path)
        why = "a symlink" if stat.S_ISLNK(st.st_mode) else "not a regular file" if not stat.S_ISREG(st.st_mode) else "over 64,000 bytes" if st.st_size > 64000 else ""
        if why or not load:
            return why, None
        with open(path, "rb") as f:
            return ("", raw) if len(raw := f.read(64001)) <= 64000 else ("over 64,000 bytes", None)
    except (FileNotFoundError, NotADirectoryError):
        return "", None


def agents_target(root):
    """(real_path, rel_path, "") for `root/AGENTS.md` when safe, else (None, "", reason)."""
    agents, real_root = os.path.join(root, "AGENTS.md"), os.path.realpath(root)
    real, link = os.path.realpath(agents) if os.path.islink(agents) else os.path.join(real_root, "AGENTS.md"), os.path.islink(agents)
    rel = os.path.relpath(real, real_root) if link else "AGENTS.md"
    why = ("it is a dangling symlink" if link and not os.path.exists(agents) else "it is a directory" if os.path.isdir(agents)
           else "it is a symlink outside the project" if link and os.path.commonpath([real_root, real]) != real_root
           else "it is a symlink into " + rel.split(os.sep)[0] if link and rel.split(os.sep)[0] in (".git", ".sisi")
           else "it is " + issue if (issue := regular(real if link else agents)[0]) else "")
    return (None, "", why) if why else (real, rel, "")


def snapshot(cwd):
    """A fingerprint of the working tree: tracked blobs, what is uncommitted, what is untracked. "" outside git."""
    top = git(["rev-parse", "--path-format=absolute", "--show-toplevel"], cwd)[1].rstrip("\r\n")
    if not top:
        return ""
    real, rel, _ = agents_target(top)
    spec = ["--", ":(top)", ":(top,exclude).sisi"] + ([":(top,exclude)" + rel] if rel else [])
    tree = git(["ls-files", "-t", "-s", "-o", "-d", "-m", "--exclude-standard"] + spec, top)[1]
    diff = git(["diff", "HEAD"] + spec, top)[1]
    body = NOTE_RE.sub("", (regular(real, True)[1] or b"").decode("utf-8", "replace") if real else "").rstrip("\r\n")
    return hashlib.sha1((tree + "\0" + diff + "\0" + body).encode()).hexdigest()[:16]


def _session_path(sid):
    return os.path.join(STATE, "core-sessions", "".join(c for c in str(sid) if c.isalnum() or c in "-_")[:80] + ".json")


@contextlib.contextmanager
def session(sid):
    """Read, change and write one session's state under a lock: parallel tool calls run their hooks at once."""
    path = _session_path(sid)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(read(path) or "{}")
        except ValueError:
            state = {}
        yield state
        write(path, json.dumps(state))


@contextlib.contextmanager
def lock(key, wait=True):
    """Exclusive lock in the store for one project (or user); with wait=False, yields False if busy."""
    p, ok = data("locks", "%s-%s.lock" % (os.path.basename(key) or "root", hashlib.sha1(key.encode()).hexdigest()[:8])), True
    with open(p, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            ok = False
        yield ok


def current_session(cwd=None):
    """The session a command typed by an agent belongs to: the id session start exported, else the most
    recently active lead (not worker) session of this project. None when there is none (a person at a terminal)."""
    if os.environ.get("SISI_SESSION_ID"):
        return os.environ["SISI_SESSION_ID"]
    folder, key, best = os.path.join(STATE, "core-sessions"), project_key(cwd), (0, None)
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        path = os.path.join(folder, name)
        if name.endswith(".json") and os.path.getmtime(path) > best[0]:
            try:
                state = json.loads(read(path) or "{}")
                if state.get("project") == key and not state.get("worker"):
                    best = (os.path.getmtime(path), name[:-5])
            except ValueError:
                pass
    return best[1]
