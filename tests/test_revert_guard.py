"""`sisi rules revert` must never let git act on a repository around the store (fault #35): when the store has
no `.git` of its own it changes nothing, inside or outside itself. Temp store inside an outer repo, temp home;
Core.setUp guards the person's own files."""
import os, subprocess, unittest
try:  # the module, not its class: its tests must not run twice
    from tests import test_core
except ImportError:
    import test_core

FIRST = "- Rules from before stay where they are [retro 2026-01-01]"


class RevertGuard(unittest.TestCase):
    ENFORCE = False
    project, sisi, read, write = test_core.Core.project, test_core.Core.sisi, test_core.Core.read, test_core.Core.write

    def setUp(self):
        test_core.Core.setUp(self)
        self.env["PATH"] = "/usr/bin:/bin"  # sisi off PATH, as CI runs
        self.outer = os.path.join(self.tmp, "outer")
        os.makedirs(self.outer)
        self.data = os.path.join(self.outer, "data")  # the store, inside the outer repo, with no .git of its own
        self.env["SISI_DATA"] = self.data
        self.user = os.path.join(self.data, "rules", "user.md")
        os.makedirs(os.path.dirname(self.user))
        self.write(self.user, FIRST + "\n")
        self.git("init", "-q")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "start")
        self.git("add", "-A", "--", "data")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "outer rule change")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.outer, check=True, capture_output=True, text=True).stdout

    def test_no_store_git_of_its_own_leaves_the_outer_repo_alone(self):
        self.assertFalse(os.path.isdir(os.path.join(self.data, ".git")), "the store must have no .git of its own")
        head, status = self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")
        rc, out, err = self.sisi("rules", "revert")
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")), (head, status),
                         "sisi rules revert touched the repository around the store")
        self.assertEqual(self.read(self.user), FIRST + "\n")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("no git history of its own", out)
        self.assertFalse(os.path.isdir(os.path.join(self.data, ".git")), "revert made the store a git repo")


if __name__ == "__main__":
    unittest.main()
