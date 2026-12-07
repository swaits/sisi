"""`sisi retro --as drop|check|rule`: only `rule` (the default) writes a prose rule; check and drop are recorded without one.
Temp store and temp home; the person's own rules file is guarded by Core.setUp."""
import json, os, sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)


class RetroSort(unittest.TestCase):
    ENFORCE = False
    setUp, project, sisi, hook, tool, done, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool,
        test_core.Core.done, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)
    WORDS = "Compare the row counts before and after every export change"

    def retro(self, *extra):
        """A fresh piece of work with every check passed, then a gap retro with `extra` flags."""
        self.env["PATH"] = "/usr/bin:/bin"  # sisi off PATH, as CI runs
        self.hook("tick")
        self.hook("prompt", prompt="add the export")
        self.done()
        self.tool("Edit")
        self.done("s1", "--pass", "1", "counts matched at 120")
        self.done("s1", "--pass", "2", "empty name exported ok")
        return self.sisi("retro", *test_core.GAP, "--improve", self.WORDS, *extra, sid="s1")

    BY = "tests/test_export.py::test_counts"

    def made(self, path="tests/test_export.py", text="def test_counts(): pass\n"):
        """The enforcing file, created in the temp project root (the retro runs there)."""
        os.makedirs(os.path.dirname(os.path.join(self.proj, path)), exist_ok=True)
        with open(os.path.join(self.proj, path), "w") as f:
            f.write(text)

    def refused(self, *extra):
        rc, out, _ = self.retro(*extra)
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.rules_file(), "")
        self.assertFalse(os.path.exists(os.path.join(self.data, "retro.jsonl")))
        return out

    def rules_file(self):
        path = os.path.join(self.proj, ".sisi", "rules.md")
        return self.read(path) if os.path.exists(path) else ""

    def log(self):
        return [json.loads(l) for l in self.read(self.data, "retro.jsonl").splitlines()]

    def test_check_with_by_adds_no_rule_and_records_the_by(self):
        self.made()
        rc, out, _ = self.retro("--as", "check", "--by", self.BY)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.rules_file(), "")
        [rec] = self.log()
        self.assertEqual((rec["as"], rec["by"], rec["improve"], rec["problem"]),
                         ("check", "tests/test_export.py::test_counts", self.WORDS, "export drops empty names"))

    def test_rule_adds_exactly_one_line(self):
        rc, out, _ = self.retro("--as", "rule")
        self.assertEqual(rc, 0, out)
        [line] = self.rules_file().splitlines()
        self.assertIn(self.WORDS, line)
        self.assertEqual(self.log()[0]["as"], "rule")

    def test_check_without_by_is_refused_and_nothing_is_recorded(self):
        rc, out, _ = self.retro("--as", "check")
        self.assertEqual(rc, 1)
        self.assertIn("--by", out)
        self.assertEqual(self.rules_file(), "")
        self.assertFalse(os.path.exists(os.path.join(self.data, "retro.jsonl")))

    def test_drop_needs_by_and_adds_nothing_and_is_recorded(self):
        self.refused("--as", "drop")
        self.made("sisi/hooks.py", "def watch(): pass\n")
        rc, out, _ = self.retro("--as", "drop", "--by", "sisi/hooks.py::watch")
        self.assertEqual(rc, 0, out)
        self.assertIn("no rule added at project level", out)
        self.assertEqual(self.rules_file(), "")
        self.assertEqual((self.log()[0]["as"], self.log()[0]["by"]), ("drop", "sisi/hooks.py::watch"))

    def test_by_must_name_a_real_file(self):
        self.assertIn("tests/nope.py", self.refused("--as", "check", "--by", "tests/nope.py::test_counts"))

    def test_by_name_must_be_in_the_file(self):
        self.made()
        self.assertIn("does not contain test_missing", self.refused("--as", "check", "--by", "tests/test_export.py::test_missing"))
        self.refused("--as", "check", "--by", "tests/test_export.py::test_count")  # a word, not a part of one

    def test_by_cannot_escape_the_project_or_be_a_link(self):
        self.made()
        outside = os.path.join(self.tmp, "outside.py")
        with open(outside, "w") as f:
            f.write("def test_counts(): pass\n")
        os.symlink(outside, os.path.join(self.proj, "tests", "link.py"))
        for by in ("../outside.py::test_counts", "tests/../../outside.py::test_counts", outside + "::test_counts", "tests/link.py::test_counts", "true", ""):
            self.refused("--as", "check", "--by", by)

    def test_as_values_are_exact(self):
        self.assertIn("--as is drop, check or rule", self.refused("--as", "CHECK", "--by", self.BY))

    def test_by_without_check_or_drop_is_refused(self):
        self.made()
        self.refused("--by", self.BY)
        self.refused("--by", "")
        self.refused("--as", "rule", "--by", self.BY)

    def test_as_with_no_gap_is_refused(self):
        self.env["PATH"] = "/usr/bin:/bin"
        rc, out, _ = self.sisi("retro", "--no-gap", "the work met the objective in full", *test_core.NG, "--as", "drop", sid="s1")
        self.assertEqual(rc, 1)
        self.assertIn("--as", out)

    def test_the_help_explains_the_three_classes(self):
        from sisi import retro
        for word in ("--as", "drop", "check", "rule"):
            self.assertIn(word, retro.USAGE)


if __name__ == "__main__":
    unittest.main()
