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

    def rules_file(self):
        path = os.path.join(self.proj, ".sisi", "rules.md")
        return self.read(path) if os.path.exists(path) else ""

    def log(self):
        return [json.loads(l) for l in self.read(self.data, "retro.jsonl").splitlines()]

    def test_check_with_by_adds_no_rule_and_records_the_by(self):
        rc, out, _ = self.retro("--as", "check", "--by", "tests/test_export.py::test_counts")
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

    def test_check_without_by_is_refused_and_nothing_is_recorded(self):
        rc, out, _ = self.retro("--as", "check")
        self.assertEqual(rc, 1)
        self.assertIn("--by", out)
        self.assertEqual(self.rules_file(), "")
        self.assertFalse(os.path.exists(os.path.join(self.data, "retro.jsonl")))

    def test_drop_adds_nothing_and_is_recorded(self):
        rc, out, _ = self.retro("--as", "drop")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.rules_file(), "")
        self.assertEqual(self.log()[0]["as"], "drop")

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
