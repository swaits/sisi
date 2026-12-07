"""Shared test support: keep CLAUDE_ENV_FILE inside the test's temp folder and guard the real one.

A session-start hook appends `export SISI_SESSION_ID=...` to the file CLAUDE_ENV_FILE names, so a test that
inherits the developer's real file writes into it (fault #33). Every test class calls point_env_file() in setUp;
it records the real file's content and mtime and fails the test if either changed.

Every temp folder a test makes comes from scratch(): unittest runs no cleanup when the run itself is interrupted
(Ctrl-C, `timeout`, a closed terminal), which left /tmp/sisi-test-* folders behind (fault #22).
"""
import atexit, os, shutil, signal, tempfile

# every process a test starts runs preload/sitecustomize.py (why: its docstring); a test with a sitecustomize.py of its
# own puts PRELOAD at the top of it, since Python imports only the first one it finds
_preload = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preload")
os.environ["PYTHONPATH"] = os.pathsep.join(dict.fromkeys([_preload] + os.environ.get("PYTHONPATH", "").split(os.pathsep))).rstrip(os.pathsep)
with open(os.path.join(_preload, "sitecustomize.py"), encoding="utf-8") as _f:
    PRELOAD = _f.read()

_scratch, _owner = set(), os.getpid()


def _remove(path):
    for folder, names, _ in os.walk(path):  # a test stopped midway may have left a folder read-only
        for name in names:
            sub = os.path.join(folder, name)
            if not os.path.islink(sub):
                try:
                    os.chmod(sub, 0o700)
                except OSError:
                    pass
    shutil.rmtree(path, ignore_errors=True)
    _scratch.discard(path)


def _sweep():
    if os.getpid() == _owner:  # a forked child never removes its parent's folders
        for path in list(_scratch):
            _remove(path)


def _stopped(signum, frame):
    _sweep()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)  # still die of the signal, so the caller sees what stopped the run


atexit.register(_sweep)  # Ctrl-C ends the run through here
for _signum in (signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)):
    if signal.getsignal(_signum) == signal.SIG_DFL:  # one that is ignored (nohup) or handled stays so
        signal.signal(_signum, _stopped)


def scratch(case, prefix="sisi-test-"):
    """A new temp folder for one test, removed when the test ends and also when the run is interrupted.
    Nothing can run after SIGKILL."""
    path = tempfile.mkdtemp(prefix=prefix)
    _scratch.add(path)
    case.addCleanup(_remove, path)
    return path


def _fingerprint(path):
    if not path or not os.path.exists(path):
        return None
    st = os.stat(path)
    with open(path, "rb") as f:
        return f.read(), st.st_mtime_ns, st.st_size


def point_env_file(case):
    """Guard the person's real CLAUDE_ENV_FILE, then point case.env at a scratch file in case.tmp."""
    real = os.environ.get("CLAUDE_ENV_FILE")
    real = os.path.abspath(real) if real else None
    before = _fingerprint(real)
    case.addCleanup(lambda: case.assertEqual(_fingerprint(real), before,
                                            "a test wrote the person's real CLAUDE_ENV_FILE"))
    path = os.path.join(case.tmp, "claude-env")
    case.env["CLAUDE_ENV_FILE"] = path
    return path
