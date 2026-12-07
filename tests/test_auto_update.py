"""Auto-update: a detached background check at session start, the release it makes, and its one-line notice.

Everything runs against a local bare git repository as the remote, in a temporary home with temporary
SISI_DATA/SISI_STATE/SISI_LIB, so the person's own files are never touched (guarded below)."""
import glob, hashlib, json, os, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = os.path.expanduser("~")


def tree():
    """A fingerprint of the product tree, so a test that writes into it is caught (as in test_core)."""
    out = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(REPO, "sisi", "*")) + glob.glob(os.path.join(REPO, "canon", "*"))):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out.update(p.encode() + f.read())
    return out.hexdigest()


class AutoUpdate(unittest.TestCase):
    def setUp(self):
        before = tree()
        self.addCleanup(lambda: self.assertEqual(tree(), before, "a test wrote into the product tree"))
        book = os.path.join(REAL_HOME, ".claude", "CLAUDE.md")
        mine = self.read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(self.read(book) if os.path.exists(book) else None, mine,
                                                 "a test wrote the person's own rules file"))
        self.tmp = support.scratch(self, "sisi-test-")
        self.data = os.path.join(self.tmp, "data")
        self.state = os.path.join(self.tmp, "state")
        self.lib = os.path.join(self.tmp, "lib")
        self.env = dict(os.environ, HOME=self.tmp, SISI_DATA=self.data, SISI_STATE=self.state,
                        SISI_LIB=self.lib, CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "claude"))
        for name in ("SISI_SESSION_ID", "CLAUDE_ENV_FILE", "XDG_DATA_HOME", "XDG_STATE_HOME", "CODEX_HOME"):
            self.env.pop(name, None)
        support.point_env_file(self)  # scratch file in the temp folder; the real one is guarded
        self.proj = self.project("alpha")

    # helpers copied in shape from tests/test_core.py
    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as f:
            return f.read()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def project(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        for args in (["init", "-q", "-b", "main"], ["config", "gc.auto", "0"], ["config", "maintenance.auto", "false"],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "start"]):
            subprocess.run(["git"] + args, cwd=path, check=True, capture_output=True)
        return path

    def git(self, cwd, *args):
        r = subprocess.run(["git"] + list(args), cwd=cwd, check=True, capture_output=True, text=True)
        return r.stdout.strip()

    def run_exe(self, exe, *args, stdin=""):
        return subprocess.run([sys.executable, exe] + list(args), cwd=self.proj, env=self.env,
                              input=stdin, capture_output=True, text=True)

    def in_process(self, fn, *args):
        """Run fn in this process against the temp store and temp home (test_core's helper, plus the
        SISI_* variables so a child process fn starts lands in the same temp places); (result, output)."""
        import contextlib, io
        from sisi import store
        out, here = io.StringIO(), os.getcwd()
        os.chdir(self.tmp)
        try:
            with mock.patch.object(store, "DATA", self.data), mock.patch.object(store, "STATE", self.state), \
                    mock.patch.object(store, "LIB", self.lib), mock.patch.object(store, "HOME", self.tmp), \
                    mock.patch.dict(os.environ, {k: self.env[k] for k in
                                                 ("HOME", "CLAUDE_CONFIG_DIR", "SISI_DATA", "SISI_STATE", "SISI_LIB",
                                                  "CLAUDE_ENV_FILE")}), \
                    contextlib.redirect_stdout(out):
                return fn(*args), out.getvalue()
        finally:
            os.chdir(here)

    def config(self, **kw):
        core = {"update_url": "file://" + self.bare}
        core.update(kw)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": core}))

    def source(self, version="1.0.0", fail=False):
        """A git repository (branch main) holding the product and one small test, plus its bare remote."""
        src = os.path.join(self.tmp, "source")
        if not os.path.isdir(src):
            for name in ("sisi", "bin", "canon"):
                shutil.copytree(os.path.join(REPO, name), os.path.join(src, name),
                                ignore=shutil.ignore_patterns("__pycache__"))
            os.makedirs(os.path.join(src, "tests"))
            shutil.copy(os.path.join(REPO, "tests", "run.py"), os.path.join(src, "tests"))  # what `sisi release` runs
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=src, check=True)
            for args in (["config", "gc.auto", "0"], ["config", "maintenance.auto", "false"]):
                subprocess.run(["git"] + args, cwd=src, check=True)
        self.write(os.path.join(src, "tests", "test_ok.py"),
                   "import unittest\nclass T(unittest.TestCase):\n    def test(self): %s\n" % ("self.fail('bad')" if fail else "pass"))
        self.write(os.path.join(src, "VERSION"), version + "\n")
        self.git(src, "add", "-A")
        self.git(src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", version)
        self.bare = os.path.join(self.tmp, "remote.git")
        if not os.path.isdir(self.bare):
            subprocess.run(["git", "clone", "-q", "--bare", src, self.bare], check=True, capture_output=True)
            self.git(src, "remote", "add", "origin", self.bare)
        self.git(src, "push", "-q", "origin", "main")
        return src

    def remote_sha(self):
        return self.git(self.bare, "rev-parse", "refs/heads/main")

    def install_release(self):
        """Release the version now on the remote, as the person's first install would."""
        mine = os.path.join(self.tmp, "mine")
        subprocess.run(["git", "clone", "-q", self.bare, mine], check=True, capture_output=True)
        r = self.run_exe(os.path.join(mine, "bin", "sisi"), "release")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return os.path.join(self.lib, "current", "bin", "sisi")

    def releases(self):
        folder = os.path.join(self.lib, "releases")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def current(self, *parts):
        return self.read(self.lib, "current", *parts)

    def current_commit(self):
        lines = (self.current("SOURCE").split("\n") + ["", "", ""])
        return lines[2].strip()

    def log(self):
        path = os.path.join(self.state, "auto-update.log")
        return self.read(path) if os.path.exists(path) else ""

    def auto(self, exe):
        return self.run_exe(exe, "update", "--auto")

    def set_up_released(self):
        self.source("1.0.0")
        exe = self.install_release()
        self.config()
        return exe

    # the tests
    def test_tick_starts_the_detached_job_only_when_due_and_only_when_on(self):
        from sisi import hooks, install
        self.bare = os.path.join(self.tmp, "remote.git")  # config() names it; Popen is mocked, nothing fetches
        self.config()
        with mock.patch("sisi.install.subprocess.Popen") as popen:       # no release in use yet: nothing is started
            self.in_process(install.maybe_auto_update)
            popen.assert_not_called()
        self.write(os.path.join(self.lib, "current", "bin", "sisi"), "# placeholder for the installed command\n")
        stamp = os.path.join(self.state, "auto-update-check")
        with mock.patch("sisi.install.subprocess.Popen") as popen:
            self.in_process(install.maybe_auto_update)
            self.assertEqual(popen.call_count, 1)
            args, kw = popen.call_args
            self.assertIn("-B", args[0])
            self.assertTrue(args[0][2].endswith(os.path.join("bin", "sisi")), args[0])
            self.assertEqual(args[0][3:], ["update", "--auto"])
            self.assertTrue(kw["start_new_session"])
            self.assertEqual(kw["stdin"], subprocess.DEVNULL)
            popen.return_value.wait.assert_not_called()          # detached: never waited on
            stamp1 = float(self.read(stamp))
            self.in_process(install.maybe_auto_update)           # not due yet
            self.assertEqual(popen.call_count, 1)
            self.write(stamp, str(time.time() - 25 * 3600))     # due again (default 24h)
            self.in_process(install.maybe_auto_update)
            self.assertEqual(popen.call_count, 2)
            self.assertGreater(float(self.read(stamp)), stamp1)
            self.write(stamp, str(time.time() - 25 * 3600))
            popen.side_effect = OSError("cannot start")          # the stamp is written first: no retry storm
            self.in_process(install.maybe_auto_update)
            self.assertGreater(float(self.read(stamp)), time.time() - 60)
            popen.side_effect = None
            self.config(auto_update=False)                       # off: never started, however old the stamp
            self.write(stamp, str(time.time() - 99 * 3600))
            self.in_process(install.maybe_auto_update)
            self.assertEqual(popen.call_count, 3)
        with mock.patch.object(install, "maybe_auto_update") as called:   # session start makes the call
            p = hooks.normalize({"session_id": "s1", "cwd": self.proj, "agent_id": "w"})
            self.in_process(hooks.tick, p)
            called.assert_called_once_with()

    def test_a_session_start_never_writes_a_planted_environment_file(self):
        """The hook appends SISI_SESSION_ID to CLAUDE_ENV_FILE; a test must never reach a real one."""
        from sisi import hooks
        outside = support.scratch(self, "sisi-sentinel-")
        sentinel = self.write(os.path.join(outside, "env"), "keep\n")
        with mock.patch.dict(os.environ, {"CLAUDE_ENV_FILE": sentinel}):
            self.in_process(hooks.tick, hooks.normalize({"session_id": "s1", "cwd": self.proj}))
        self.assertEqual(self.read(sentinel), "keep\n")

    def test_release_records_its_commit_and_same_commit_releases_nothing(self):
        exe = self.set_up_released()
        self.assertEqual(self.current_commit(), self.remote_sha())
        before = self.releases()
        r = self.auto(exe)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), r.stdout + r.stderr)
        self.assertEqual(self.releases(), before)
        self.assertIn(self.remote_sha()[:7], self.log())
        self.assertFalse(os.path.exists(os.path.join(self.state, "auto-update-notice")))

    def test_remote_ahead_is_released(self):
        exe = self.set_up_released()
        old = self.remote_sha()
        self.source("2.0.0")
        r = self.auto(exe)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), r.stdout + r.stderr)
        self.assertEqual(self.current("VERSION").strip(), "2.0.0")
        self.assertEqual(self.current_commit(), self.remote_sha())
        self.assertIn("%s->%s" % (old[:7], self.remote_sha()[:7]), self.log())
        self.assertTrue(os.path.exists(os.path.join(self.state, "auto-update-notice")))

    def test_unknown_commit_is_treated_as_update(self):
        exe = self.set_up_released()
        lines = self.current("SOURCE").split("\n")
        self.write(os.path.join(os.path.realpath(os.path.join(self.lib, "current")), "SOURCE"),
                   "\n".join(lines[:2]) + "\n")                  # an old release: no commit recorded
        self.source("2.0.0")
        r = self.auto(exe)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stdout + r.stderr)
        self.assertEqual(self.current("VERSION").strip(), "2.0.0")
        self.assertEqual(self.current_commit(), self.remote_sha())

    def test_local_commit_not_an_ancestor_is_skipped_and_logged(self):
        exe = self.set_up_released()
        other = self.git(self.proj, "rev-parse", "HEAD")         # a commit the remote has never seen
        lines = self.current("SOURCE").split("\n") + ["", "", ""]
        lines[2] = other
        self.write(os.path.join(os.path.realpath(os.path.join(self.lib, "current")), "SOURCE"),
                   "\n".join(lines[:3]) + "\n")
        self.source("2.0.0")
        before = self.releases()
        r = self.auto(exe)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), r.stdout + r.stderr)
        self.assertEqual(self.current("VERSION").strip(), "1.0.0")
        self.assertEqual(self.releases(), before)
        self.assertIn("not an ancestor", self.log())
        self.assertFalse(os.path.exists(os.path.join(self.state, "auto-update-notice")))

    def test_failing_tests_in_the_new_version_switch_nothing(self):
        exe = self.set_up_released()
        self.source("2.0.0", fail=True)
        before = self.releases()
        r = self.auto(exe)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), r.stdout + r.stderr)
        self.assertEqual(self.current("VERSION").strip(), "1.0.0")
        self.assertEqual(self.releases(), before)
        self.assertIn("fail", self.log())
        self.assertFalse(os.path.exists(os.path.join(self.state, "auto-update-notice")))

    def test_lock_held_exits_quietly(self):
        from sisi import store
        exe = self.set_up_released()
        self.source("2.0.0")
        with mock.patch.object(store, "DATA", self.data):
            with store.lock("auto-update") as held:
                self.assertTrue(held)
                r = self.auto(exe)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), r.stdout + r.stderr)
        self.assertEqual(self.current("VERSION").strip(), "1.0.0")

    def test_the_notice_shows_once_at_the_next_session_start(self):
        exe = self.set_up_released()
        old = self.remote_sha()
        self.source("2.0.0")
        self.assertEqual(self.auto(exe).returncode, 0)
        new = self.remote_sha()
        exe = os.path.join(self.lib, "current", "bin", "sisi")
        self.write(os.path.join(self.state, "auto-update-check"), str(time.time()))  # not due: no detached job
        want = "sisi: updated itself to %s (was %s); `sisi rollback` goes back." % (new[:7], old[:7])
        payload = json.dumps({"session_id": "s9", "cwd": self.proj})
        first = self.run_exe(exe, "tick", stdin=payload)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(first.stdout.splitlines().count(want), 1, first.stdout)
        second = self.run_exe(exe, "tick", stdin=payload)
        self.assertNotIn(want, second.stdout)


if __name__ == "__main__":
    unittest.main()
