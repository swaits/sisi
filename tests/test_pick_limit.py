"""The header `sisi pick --node` prints to paste into a brief names the time limit sisi holds the worker to, never blank."""
import json, os, sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core, test_plan
except ImportError:
    import test_core, test_plan
sys.path.insert(0, test_core.REPO)


class PickLimit(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, hook, tool, done, table, state, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool, test_core.Core.done,
        test_core.Core.table, test_core.Core.state, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)
    ready_plan, record = test_plan.Plan.ready_plan, test_plan.Plan.record

    def header(self, *args):
        rc, out, err = self.sisi("pick", "--node", *args, sid="s1")
        self.assertEqual(rc, 0, out + err)
        head = out.partition("paste at the top of the brief (its first line):\n")[2]
        self.assertTrue(head.startswith("sisi node: %s\n" % args[0]), out)
        for line in head.splitlines():  # every field has a value
            name, colon, value = line.partition(":")
            self.assertTrue(not colon or value.strip(), "blank field %r in:\n%s" % (name, head))
        return head.splitlines()

    def limits(self, head):
        return [l for l in head if l.startswith("time limit:")]

    def config(self, minutes):
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"worker_minutes": minutes}}))

    def test_the_header_names_the_limit_picked(self):
        self.ready_plan()
        self.assertEqual(self.limits(self.header("a", "--limit", "40")), ["time limit: 40 minutes"])

    def test_without_a_limit_the_header_names_the_one_the_overrun_warning_uses(self):
        self.ready_plan()
        self.assertEqual(self.limits(self.header("a")), ["time limit: 90 minutes"])
        self.config(15)
        self.assertEqual(self.limits(self.header("b")), ["time limit: 15 minutes"])

    def test_the_header_of_an_attached_job_names_the_default_limit(self):
        self.ready_plan()
        self.assertEqual(self.limits(self.header("a", "--started", "gate-solver")), ["time limit: 90 minutes"])


if __name__ == "__main__":
    unittest.main()
