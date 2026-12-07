"""What something else left uncommitted in the store (a sync tool, a cp) is committed on its own before sisi writes
those files, so undoing sisi's change leaves it. Temp store and temp home; Core.setUp guards the person's own files."""
import json, os, subprocess, unittest
try:  # the module, not its class: its tests must not run twice
    from tests import test_core
except ImportError:
    import test_core

OUTSIDE = "rules changed outside sisi"
FIRST = "- Rules from before stay where they are [retro 2026-01-01]"
PASTED = "- A line another machine wrote and a sync pasted in [retro 2026-01-02]"
LOGGED = "2026-01-02 user a line another machine logged"
WORDS = "Check the row counts before and after every export change"


class OutsideCommit(unittest.TestCase):
    ENFORCE = False
    project, sisi, read, write = test_core.Core.project, test_core.Core.sisi, test_core.Core.read, test_core.Core.write

    def setUp(self):
        test_core.Core.setUp(self)
        self.env["PATH"] = "/usr/bin:/bin"  # sisi off PATH, as CI runs
        self.user = os.path.join(self.data, "rules", "user.md")
        self.log = os.path.join(self.data, "rules", "owner.log")
        self.ok("learn", "--level", "user", "Start the history with one earlier rule")
        self.write(self.user, FIRST + "\n")
        self.git("add", "-A", "--", "rules")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "history")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.data, check=True, capture_output=True, text=True).stdout

    def ok(self, *args):
        rc, out, err = self.sisi(*args)
        self.assertEqual(rc, 0, out + err)
        return out

    def paste(self, path, line):
        self.write(path, self.read(path) + line + "\n")

    def commits(self):
        return [l.split(" ", 1) for l in self.git("log", "--reverse", "--format=%H %s", self.base + "..HEAD").splitlines()]

    def changed(self, sha, path):
        out = self.git("show", "--format=", "--unified=0", sha, "--", path)
        return [l for l in out.split("\n@@", 1)[-1].splitlines()[1:] if l[:1] in ("+", "-")] if "\n@@" in out else []

    def test_learn_commits_the_outside_paste_apart_and_revert_undoes_only_the_learn(self):
        self.paste(self.user, PASTED)
        self.paste(self.log, LOGGED)
        self.ok("learn", "--level", "user", WORDS)
        (a, first), (b, second) = self.commits()
        self.assertEqual((first, second.split(" (")[0]), (OUTSIDE, "rule added"))
        self.assertEqual(self.changed(a, "rules/user.md"), ["+" + PASTED])
        self.assertEqual(self.changed(a, "rules/owner.log"), ["+" + LOGGED])
        for path in ("rules/user.md", "rules/owner.log"):
            [line] = self.changed(b, path)
            self.assertTrue(line.startswith("+") and WORDS in line, line)
        self.ok("rules", "revert")
        self.assertEqual(self.read(self.user), FIRST + "\n" + PASTED + "\n")
        self.assertIn(LOGGED, self.read(self.log))
        self.assertNotIn(WORDS, self.read(self.log))

    def test_a_clean_store_gets_exactly_one_commit(self):
        self.ok("learn", "--level", "user", WORDS)
        [(_, only)] = self.commits()
        self.assertTrue(only.startswith("rule added"), only)

    def test_a_project_rule_keeps_an_outside_log_line_apart(self):
        self.paste(self.log, LOGGED)
        self.ok("learn", "--level", "project", WORDS)
        (a, first), (b, _) = self.commits()
        self.assertEqual((first, self.changed(a, "rules/owner.log")), (OUTSIDE, ["+" + LOGGED]))
        self.assertNotIn(LOGGED, "".join(self.changed(b, "rules/owner.log")))

    def test_a_move_commits_the_outside_paste_apart(self):
        self.paste(self.user, PASTED)
        self.ok("rules", "move", FIRST[2:30], "core")
        (a, first), (b, second) = self.commits()
        self.assertEqual((first, self.changed(a, "rules/user.md")), (OUTSIDE, ["+" + PASTED]))
        self.assertTrue(second.startswith("rule moved"), second)
        self.assertEqual(self.changed(b, "rules/user.md"), ["-" + FIRST])

    def test_organize_commits_the_outside_paste_apart(self):
        self.paste(self.user, PASTED)
        answer = self.write(os.path.join(self.tmp, "answer.md"), "## user\n%s\n## project\n" % FIRST)
        self.ok("rules", "organize", "--record", answer)
        (a, first), (b, second) = self.commits()
        self.assertEqual((first, self.changed(a, "rules/user.md")), (OUTSIDE, ["+" + PASTED]))
        self.assertTrue(second.startswith("rules organized"), second)
        self.assertEqual(self.changed(b, "rules/user.md"), ["-" + PASTED])


if __name__ == "__main__":
    unittest.main()
