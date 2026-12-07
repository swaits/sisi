"""The store's first use while another process is still creating it (fault #34).

The timing is forced, not hoped for. The creating process runs with a stand-in `git` that stops at one step of making
the store until the test says go. The second process runs while it is stopped, and the test says go only once the second
has either finished or is seen waiting on a lock. Temp store and temp home; Core.setUp guards the person's own files."""
import json, os, shutil, signal, subprocess, sys, time, unittest
try:  # the module, not its class: its tests must not run twice
    from tests import test_core
except ImportError:
    import test_core

REPO = test_core.REPO
FIRST = "rules before sisi kept history"
OLD = "- A rule from before sisi kept history [owner 2026-01-01]"
NEW = "Check the row counts before and after every export change"
# git has made `.git` but not finished it; git init has finished; the rules are added but not committed
POINTS = ("init-started", "init", "add")

GIT = """#!/bin/sh
step=
for a in "$@"; do case $a in init|add|commit) step=$a; break;; esac; done
hold() {
    : > "$GATE/paused"
    n=0
    while [ ! -e "$GATE/release" ] && [ $n -lt 6000 ]; do /bin/sleep 0.02; n=$((n+1)); done
}
if [ "$step" = init ] && [ "$PAUSE" = init-started ]; then
    for last in "$@"; do :; done
    case $last in /*) /bin/mkdir -p "$last/.git";; *) /bin/mkdir -p .git;; esac
    hold
fi
[ "$step" = commit ] && [ -n "$FAIL_COMMIT" ] && { echo "fatal: no commit today" >&2; exit 1; }
"$REAL_GIT" "$@"
rc=$?
[ -n "$step" ] && [ "$step" = "$PAUSE" ] && hold
exit $rc
"""

# added to the test home's sitecustomize: a process that has to wait for a lock says so first
WAITING = """
import fcntl
_flock = fcntl.flock
def _say(fd, op):
    mark = os.environ.get('SISI_TEST_WAITING')
    if mark and not op & fcntl.LOCK_NB:
        try:
            return _flock(fd, op | fcntl.LOCK_NB)
        except BlockingIOError:
            open(mark, 'w').close()
    return _flock(fd, op)
fcntl.flock = _say
"""


def call(code):
    return [sys.executable, "-c", "import sys; sys.path.insert(0, %r); from sisi import store; %s" % (REPO, code)]


def cli(*args):
    return [sys.executable, os.path.join(REPO, "bin", "sisi"), *args]


class StoreRace(unittest.TestCase):
    ENFORCE = False
    project, sisi, read, write = test_core.Core.project, test_core.Core.sisi, test_core.Core.read, test_core.Core.write
    project_key_for = test_core.Core.project_key_for

    def setUp(self):
        test_core.Core.setUp(self)
        with open(os.path.join(self.tmp, "py", "sitecustomize.py"), "a", encoding="utf-8") as f:
            f.write(WAITING)
        self.env.update(PATH="/usr/bin:/bin", PYTHONDONTWRITEBYTECODE="1")  # sisi off PATH, as CI runs
        self.real_git = shutil.which("git", path=self.env["PATH"])
        bin_ = os.path.join(self.tmp, "shim")
        os.mkdir(bin_)
        os.chmod(self.write(os.path.join(bin_, "git"), GIT), 0o755)
        self.shim = bin_ + os.pathsep + self.env["PATH"]

    def fresh(self, name):
        """A store that holds a rule and has no history yet."""
        self.data = os.path.join(self.tmp, "data-" + name)
        self.gate = os.path.join(self.tmp, "gate-" + name)
        os.makedirs(os.path.join(self.data, "rules", "projects"))
        os.mkdir(self.gate)
        self.env["SISI_DATA"] = self.data
        self.user = self.write(os.path.join(self.data, "rules", "user.md"), OLD + "\n")

    def start(self, argv, stdin="", **env):
        given = self.write(os.path.join(self.gate, "stdin-%d" % len(os.listdir(self.gate))), stdin)
        with open(given) as f:
            p = subprocess.Popen(argv, cwd=self.proj, env=dict(self.env, **env), stdin=f, text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.addCleanup(self.stop, p)
        return p

    def stop(self, p):
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        p.communicate()

    def until(self, true, what):
        end = time.monotonic() + 90
        while not true():
            self.assertLess(time.monotonic(), end, "never happened: " + what)
            time.sleep(0.01)

    def creator(self, point, **env):
        p = self.start(call("store.history()"), PATH=self.shim, REAL_GIT=self.real_git, GATE=self.gate, PAUSE=point, **env)
        paused = os.path.join(self.gate, "paused")
        self.until(lambda: os.path.exists(paused) or p.poll() is not None, "the creator stops at " + point)
        self.assertTrue(os.path.exists(paused), "the creator ended without stopping at " + point)
        return p

    def race(self, point, argv, stdin=""):
        """Run `argv` while another process is stopped at `point` of creating the store; returns what it printed."""
        first, waiting = self.creator(point), os.path.join(self.gate, "waiting")
        second = self.start(argv, stdin, SISI_TEST_WAITING=waiting)
        self.until(lambda: second.poll() is not None or os.path.exists(waiting), "the second process ends or waits")
        self.assertTrue(os.path.exists(waiting), "it went ahead while the store was half made")
        self.write(os.path.join(self.gate, "release"), "")
        out, err = second.communicate(timeout=90)
        self.assertEqual(first.communicate(timeout=90)[1], "")
        self.assertEqual((second.returncode, err), (0, ""), out)
        return out

    def git(self, *args, cwd=None):
        return subprocess.run([self.real_git, *args], cwd=cwd or self.data, check=True, capture_output=True, text=True).stdout

    def subjects(self):
        return self.git("log", "--reverse", "--format=%s").splitlines()

    def check_store(self):
        """The first commit is there once, holds the rules from before, and nothing of the build is left."""
        self.assertEqual(self.subjects()[0], FIRST)
        self.assertEqual(self.subjects().count(FIRST), 1)
        root = self.git("rev-list", "--max-parents=0", "HEAD").strip()
        self.assertEqual(self.git("show", root + ":rules/user.md"), OLD + "\n")
        self.assertEqual([n for n in os.listdir(self.data) if n.startswith(".git")], [".git"])
        self.assertEqual(self.git("config", "--default", "", "core.worktree").strip(), "")

    def test_history_returns_only_once_the_store_has_its_first_commit(self):
        for point in POINTS:
            with self.subTest(point):
                self.fresh(point)
                out = self.race(point, call("store.history(); print(store.git(['rev-parse', '-q', '--verify', 'HEAD'], store.DATA)[0])"))
                self.assertEqual(out, "0\n")
                self.check_store()

    def test_commit_lands_on_top_of_the_first_commit(self):
        for point in POINTS:
            with self.subTest(point):
                self.fresh(point)
                out = self.race(point, call("print(store.commit('mine', put={store.data('rules', 'user.md'): 'x\\n'}))"))
                self.assertEqual(out, "True\n")
                self.assertEqual(self.subjects(), [FIRST, "mine"])
                self.check_store()

    def test_settle_returns_only_once_the_outside_change_is_committed(self):
        for point in POINTS:
            with self.subTest(point):
                self.fresh(point)
                out = self.race(point, call("p = store.data('rules', 'user.md'); print(store.settle(p)); "
                                            "print(store.git(['show', 'HEAD:rules/user.md'], store.DATA)[1], end='')"))
                self.assertEqual(out, "True\n" + OLD + "\n")
                self.check_store()

    def test_a_user_rule_added_during_creation_can_be_undone_alone(self):
        for point in POINTS:
            with self.subTest(point):
                self.fresh(point)
                out = self.race(point, cli("learn", "--level", "user", NEW))
                self.assertNotIn("could not", out)
                self.assertEqual([s.split(" (")[0] for s in self.subjects()], [FIRST, "rule added"])
                self.assertEqual(self.sisi("rules", "revert")[0], 0)
                self.assertEqual(self.read(self.user), OLD + "\n")
                self.check_store()

    def test_a_project_rule_added_during_creation_is_recorded(self):
        for point in POINTS:
            with self.subTest(point):
                self.fresh(point)
                self.proj = self.project("p-" + point)
                out = self.race(point, cli("learn", "--project", NEW))
                self.assertNotIn("could not", out)
                self.assertIn(NEW, self.read(self.proj, ".sisi", "rules.md"))
                self.assertEqual([s.split(" (")[0] for s in self.subjects()], [FIRST, "rule added"])
                self.check_store()

    def test_session_start_during_creation_moves_the_project_rules(self):
        for point in POINTS:
            with self.subTest(point):
                self.fresh(point)
                self.proj = self.project("s-" + point)
                legacy = self.write(os.path.join(self.data, "rules", "projects", self.project_key_for(self.proj) + ".md"),
                                    "- Legacy rule waiting in store [owner 2026-11-24]\n")
                out = self.race(point, cli("tick"), json.dumps({"session_id": point, "cwd": self.proj}))
                self.assertNotIn("could not move", out)
                self.assertIn("Legacy rule waiting in store", out)
                self.assertFalse(os.path.exists(legacy))
                self.assertIn("Legacy rule waiting in store", self.read(self.proj, ".sisi", "rules.md"))
                self.assertEqual(self.git("status", "--porcelain", "--", "rules/projects"), "")
                self.assertEqual(self.subjects()[-1], "project rules moved to .sisi/rules.md")
                self.check_store()

    def test_a_killed_creator_leaves_no_half_made_store_and_the_next_use_makes_it(self):
        for point in POINTS:
            with self.subTest(point):
                self.fresh(point)
                first = self.creator(point)
                self.stop(first)
                self.assertFalse(os.path.lexists(os.path.join(self.data, ".git")))
                self.assertEqual(self.sisi("learn", "--level", "user", NEW)[0], 0)
                self.assertEqual([s.split(" (")[0] for s in self.subjects()], [FIRST, "rule added"])
                self.check_store()

    def test_a_failed_first_commit_publishes_nothing_and_never_writes_to_an_outer_repository(self):
        self.fresh("fail")
        self.git("init", "-q", cwd=self.tmp)  # the store sits inside a repository of the person's
        code = "print(store.commit('mine', put={store.data('rules', 'user.md'): 'x\\n'}), store.GIT_ERROR)"
        p = self.start(call(code), PATH=self.shim, REAL_GIT=self.real_git, GATE=self.gate, PAUSE="", FAIL_COMMIT="1")
        self.assertEqual(p.communicate(timeout=90), ("False fatal: no commit today\n", ""))
        self.assertEqual([n for n in os.listdir(self.data) if n.startswith(".git")], [])
        self.assertEqual(self.git("diff", "--cached", "--name-only", cwd=self.tmp), "")
        self.assertEqual(self.git("rev-list", "--all", cwd=self.tmp), "")


if __name__ == "__main__":
    unittest.main()
