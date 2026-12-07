"""Tests for disk-now: the automatic disk and checkout faults measure what is there now and close themselves."""
import contextlib
import glob
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = os.path.expanduser("~")
sys.path.insert(0, REPO)
from sisi import faults, store

MiB = 1 << 20
LIMIT = "the limit is %d MB" % round(0.05 * 400)  # disk_drop_percent (5) of the 400 MB disk the tests give statvfs


def tree():
    out = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(REPO, "sisi", "*")) + glob.glob(os.path.join(REPO, "canon", "*"))):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out.update(p.encode() + f.read())
    return out.hexdigest()


class DiskNow(unittest.TestCase):
    def setUp(self):
        before = tree()
        self.addCleanup(lambda: self.assertEqual(tree(), before, "a test wrote into the product tree"))
        book = os.path.join(REAL_HOME, ".claude", "CLAUDE.md")
        mine = self.read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(self.read(book) if os.path.exists(book) else None, mine, "a test wrote the person's own rules file"))
        self.tmp = support.scratch(self, "sisi-disk-")
        self.addCleanup(self.no_job_left)
        self.data = os.path.join(self.tmp, "data")
        py = os.path.join(self.tmp, "py")
        os.mkdir(py)
        self.write(os.path.join(py, "sitecustomize.py"), support.PRELOAD +
                   "import os\n_v = os.environ.get('SISI_TEST_STATVFS', '400000000:200000000')\n"
                   "def _sv(p):\n"
                   "    t, f = map(int, _v.split(':'))\n"
                   "    return os.statvfs_result((1, 1, t, f, f, 0, 0, 0, 0, 255))\n"
                   "os.statvfs = _sv\n")
        self.env = dict(os.environ, HOME=self.tmp, SISI_DATA=self.data, SISI_STATE=os.path.join(self.tmp, "state"),
                        SISI_LIB=os.path.join(self.tmp, "lib"), CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "claude"),
                        PYTHONPATH=py + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
        for name in ("SISI_SESSION_ID", "CLAUDE_ENV_FILE", "XDG_DATA_HOME", "XDG_STATE_HOME", "CODEX_HOME", "CLAUDE_CODE_ENTRYPOINT"):
            self.env.pop(name, None)
        support.point_env_file(self)  # scratch file in the temp folder; the real one is guarded
        hide = mock.patch.dict(os.environ)  # in-process calls read os.environ: the harness this suite runs under must not leak in
        hide.start()
        self.addCleanup(hide.stop)
        os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
        self.proj = os.path.join(self.tmp, "alpha")
        os.makedirs(self.proj)
        for args in (["init", "-q"], ["config", "gc.auto", "0"], ["config", "maintenance.auto", "false"],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "start"]):
            subprocess.run(["git"] + args, cwd=self.proj, check=True, stdin=subprocess.DEVNULL, capture_output=True)
        os.makedirs(self.data)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"enforce": False}}))
        self.key = "%s-%s" % (os.path.basename(self.proj), hashlib.sha1(os.path.realpath(self.proj).encode()).hexdigest()[:8])

    # helpers (the suite's in_process one: temp home as well as temp store)

    def no_job_left(self):
        """A measurement a hook started in the background must be over before the test's folder goes (it writes there)."""
        for _ in range(200):
            if subprocess.run(["pgrep", "-f", "fault --measure %s" % self.tmp], stdin=subprocess.DEVNULL, capture_output=True).returncode:
                return
            time.sleep(0.05)

    def in_process(self, fn, *args):
        """Run a sisi function in this process against the temp store, from a temp folder; returns (result, output)."""
        out, here = io.StringIO(), os.getcwd()
        os.chdir(self.tmp)
        try:
            with mock.patch.object(store, "DATA", self.data), mock.patch.object(store, "STATE", os.path.join(self.tmp, "state")), \
                    mock.patch.object(store, "LIB", os.path.join(self.tmp, "lib")), mock.patch.object(store, "HOME", self.tmp), \
                    mock.patch.dict(os.environ, {k: self.env[k] for k in ("HOME", "CLAUDE_CONFIG_DIR", "CLAUDE_ENV_FILE")}), contextlib.redirect_stdout(out):
                return fn(*args), out.getvalue()
        finally:
            os.chdir(here)

    def check(self):
        """faults.check in-process on a 400 MB disk, with no background measurement started (one is never due right after _measure)."""
        disk = os.statvfs_result((1, 1, 400000000, 200000000, 200000000, 0, 0, 0, 0, 255))
        with mock.patch("os.statvfs", return_value=disk), \
                mock.patch.object(faults.subprocess, "Popen", side_effect=AssertionError("a fresh measurement was started again")):
            return self.in_process(faults.check, self.proj)[0]

    def sisi(self, *args, cwd=None):
        r = subprocess.run([sys.executable, os.path.join(REPO, "bin", "sisi")] + list(args), cwd=cwd or self.proj,
                           env=self.env, input="", capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def hook(self, name, sid="s1", **fields):
        r = subprocess.run([sys.executable, os.path.join(REPO, "bin", "sisi"), name], cwd=self.proj,
                           env=dict(self.env, SISI_SESSION_ID=sid) if sid else self.env,
                           input=json.dumps(dict(fields, cwd=self.proj)), capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as f:
            return f.read()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def worktree(self, i):
        path = os.path.join(self.tmp, "wt-%d" % i)
        subprocess.run(["git", "worktree", "add", "-q", path, "-b", "wt-%d" % i], cwd=self.proj, check=True, stdin=subprocess.DEVNULL, capture_output=True)
        return path

    def blob(self, path, size=20 * MiB):
        """A file of `size` incompressible bytes, so st_blocks holds its size on any file system."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(os.urandom(size))
        return path

    def measured(self, small=False):
        """Wait for the background measurement and return it (with `small`: the one after the big file is gone); a stamp
        that only says a measurement is running has no bytes."""
        p, end = os.path.join(self.tmp, "state", "core-held", self.key), time.time() + 30
        while time.time() < end:
            try:
                m = json.loads(self.read(p))
                if type(m[0]) is int and (not small or m[0] < MiB):
                    return m
            except (OSError, ValueError, IndexError, TypeError):
                pass
            time.sleep(0.05)
        self.fail("no measurement was written; the background job's log: %r" % store.read(os.path.join(self.tmp, "state", "core-held.log")))

    # checkouts: counted are the worktrees still on disk

    def test_checkout_warning_closes_when_worktrees_drop_under_the_limit(self):
        paths = [self.worktree(i) for i in range(9)]
        out = self.hook("prompt", prompt="go")[1]
        self.assertIn("This repository has 9 checkouts", out)
        self.assertEqual(self.sisi("fault")[1].count("[open,"), 1)
        for p in paths[:2]:
            shutil.rmtree(p)
        out2 = self.hook("prompt", prompt="cleaned")[1]
        self.assertIn("#1 [fixed,", out2)
        self.assertIn("This repository has 9 checkouts. Remove the ones whose work is merged or abandoned. — now 7 worktrees (limit 8)", out2)
        self.assertNotIn("[open,", out2)
        self.assertEqual(self.sisi("fault")[1].strip(), "no open faults.")
        self.assertEqual(self.hook("prompt", prompt="later")[1], "")  # not reopened while the count is under the limit

    def test_checkout_count_ignores_a_worktree_whose_folder_was_deleted(self):
        paths = [self.worktree(i) for i in range(9)]
        shutil.rmtree(paths[0])
        listing = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.proj, stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
        self.assertIn("prunable", listing)  # git itself no longer counts it as in use
        self.assertEqual(self.hook("prompt", prompt="eight left")[1], "")
        self.assertEqual(self.sisi("fault")[1].strip(), "no open faults.")

    # disk: what the worktrees hold now, not how much free space fell since the session began

    def test_disk_warning_closes_when_the_worktrees_shrink_under_the_limit(self):
        big = [self.blob(os.path.join(p, "build", "out.bin")) for p in (self.worktree(0), self.worktree(1))]  # 40 MB held; the limit is 20 MB
        self.assertEqual(self.hook("prompt", prompt="go")[1], "")  # nothing is measured yet: nothing is claimed, and a measurement starts in the background
        m = self.measured()
        self.assertEqual(m[1], 1)
        self.assertTrue(2 * 20 * MiB <= m[0] < 2 * 20 * MiB + MiB, m)
        out = self.hook("prompt", prompt="measured")[1]
        self.assertIn("This repository's worktrees (2) hold 42 MB of files (%s)" % LIMIT, out)
        self.assertEqual(self.sisi("fault")[1].count("[open,"), 1)
        self.hook("prompt", prompt="again")[1]
        self.assertEqual(self.sisi("fault")[1].count("checkouts. Remove") + self.sisi("fault")[1].count("of files"), 1)  # one fault, not one per request
        for f in big:
            os.remove(f)
        rc, out_m, err_m = self.sisi("fault", "--measure")
        self.assertEqual((rc, out_m, err_m), (0, "", ""), "measure prints nothing: its reader is the next hook run")
        out2 = self.hook("prompt", prompt="cleaned")[1]
        self.assertIn("#1 [fixed,", out2)
        self.assertIn("hold 42 MB of files (the limit is 20 MB). Remove the ones whose work is merged or abandoned, with their build folders. — now 2 worktrees hold 0 MB (the limit is 20 MB)", out2)
        self.assertNotIn("[open,", out2)
        self.assertEqual(self.sisi("fault")[1].strip(), "no open faults.")
        self.assertEqual(self.hook("prompt", prompt="still clean")[1], "")  # not reopened while under the limit
        self.blob(os.path.join(os.path.dirname(os.path.dirname(big[0])), "build", "again.bin"), 30 * MiB)
        self.assertEqual(self.sisi("fault", "--measure")[0], 0)
        self.assertIn("#2 [open,", self.hook("prompt", prompt="over again")[1])  # over the limit again: opened again

    def test_disk_warning_ignores_a_fall_in_free_space_and_closes_on_a_fresh_measurement_only(self):
        for i in range(2):
            self.worktree(i)
        self.env["SISI_TEST_STATVFS"] = "400000000:100000000"  # half the disk is gone (25% free: not disk_free's to report), but the worktrees hold almost nothing
        self.assertEqual(self.hook("prompt", prompt="go")[1], "")
        self.measured()
        self.assertEqual(self.hook("prompt", prompt="still there")[1], "")
        self.assertEqual(self.sisi("fault")[1].count("disk_drop"), 0)
        self.assertEqual(self.sisi("fault")[1].count("of files"), 0)

    def test_a_fresh_measurement_is_made_in_the_background_when_the_last_one_grows_old(self):
        self.blob(os.path.join(self.worktree(0), "build", "out.bin"))
        self.assertEqual(self.hook("prompt", prompt="go")[1], "")
        first = self.measured()
        p, big = os.path.join(self.tmp, "state", "core-held", self.key), os.path.join(self.tmp, "wt-0", "build", "out.bin")
        self.hook("prompt", prompt="fresh")[1]
        self.assertEqual(json.loads(self.read(p)), first)  # a fresh measurement is not made again
        self.write(p, json.dumps(first[:2] + [time.time() - 4000] + first[3:]))  # its interval has passed
        os.remove(big)
        self.assertIn("hold 21 MB of files", self.hook("prompt", prompt="old")[1])  # the old figure stands while a new one is made in the background
        self.assertLess(self.measured(small=True)[0], MiB)
        self.assertIn("#1 [fixed,", self.hook("prompt", prompt="new")[1])  # and the next run judges by it

    def test_measurement_counts_files_not_links_and_only_a_whole_walk_can_close(self):
        a = self.worktree(0)
        for name in ("out1.bin", "out2.bin"):
            self.blob(os.path.join(a, "build", name))
        elsewhere = os.path.join(self.tmp, "elsewhere")
        self.blob(os.path.join(elsewhere, "big.bin"), 60 * MiB)
        os.symlink(elsewhere, os.path.join(a, "shortcut"))
        self.in_process(faults._measure, self.proj)
        m = json.loads(self.read(os.path.join(self.tmp, "state", "core-held", self.key)))
        self.assertEqual(m[1], 1)
        self.assertTrue(2 * 20 * MiB <= m[0] < 2 * 20 * MiB + MiB, m)  # the 60 MB behind the link is not this worktree's
        self.assertEqual(self.sisi("fault", "--measure")[0], 0)
        with mock.patch.object(faults, "WALK_ENTRIES", 4):  # the walk stops inside build/: one file of two
            self.in_process(faults._measure, self.proj)
        short = json.loads(self.read(os.path.join(self.tmp, "state", "core-held", self.key)))
        self.assertTrue(20 * MiB <= short[0] < 2 * 20 * MiB, short)
        out = self.check()
        self.assertIn("This repository's worktrees (1) hold at least 21 MB of files (%s)" % LIMIT, out)  # a short walk proves "at least", and that is over
        with mock.patch.object(faults, "WALK_ENTRIES", 1):  # stops before any file: "at least 0 MB" proves nothing about being under the limit
            self.in_process(faults._measure, self.proj)
            out = self.check()
        self.assertIn("#1 [open,", out)  # so the open fault stays
        self.assertNotIn("[fixed,", out)

    def test_faults_the_old_code_left_close_the_same_way(self):
        old = time.time() - 90000
        seed = [{"id": 44, "state": "started", "at": old, "note": "removing worktrees", "kind": "checkouts", "text": "This repository has 10 checkouts. Remove the ones whose work is merged or abandoned."},
                {"id": 53, "state": "started", "at": old, "note": "cleaning", "kind": "disk_drop", "text": "This session's work has used 554 GB of disk. Remove what is finished before making more."},
                {"id": 7, "state": "open", "at": old, "note": "", "text": "a fault a person wrote by hand here"}]
        self.write(os.path.join(self.tmp, "state", "core-faults", self.key + ".json"), json.dumps({"next": 54, "items": seed}))
        out = self.hook("prompt", prompt="next request")[1]
        self.assertIn("#44 [fixed, 1d] This repository has 10 checkouts. Remove the ones whose work is merged or abandoned. — now 0 worktrees (limit 8)", out)
        self.assertIn("#53 [fixed, 1d] This session's work has used 554 GB of disk. Remove what is finished before making more. — now 0 worktrees hold 0 MB (the limit is 20 MB)", out)
        self.assertNotIn("#7 [fixed", out)  # a person's own fault is theirs to close
        self.assertEqual(self.sisi("fault")[1].count("[open,"), 1)
        self.assertEqual(self.hook("prompt", prompt="after")[1].count("[fixed,"), 0)  # said once

    def test_disk_full_warning_closes_when_space_comes_back(self):
        self.env["SISI_TEST_STATVFS"] = "1000000000000:190000000000"
        self.assertIn("81% full (190 GB free)", self.hook("prompt", prompt="go")[1])
        self.env["SISI_TEST_STATVFS"] = "1000000000000:300000000000"
        out = self.hook("prompt", prompt="freed")[1]
        self.assertIn("#1 [fixed,", out)
        self.assertIn("81% full (190 GB free). Find what this work made (copies, checkouts, build folders) and remove it. — the disk is now 70% full (300 GB free)", out)
        self.assertEqual(self.sisi("fault")[1].strip(), "no open faults.")
        self.assertEqual(self.hook("prompt", prompt="later")[1], "")


if __name__ == "__main__":
    unittest.main()
