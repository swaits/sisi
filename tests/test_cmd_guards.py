"""Commands refuse what the rulebook only asked: a worker session records no done, pick or retro; a job's limit is extended once.
Temp store and temp home; the person's own rules file is guarded by Core.setUp."""
import json, os, sys, time, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)

REFUSED = "this is a worker session; the lead records this. Report it in your answer instead."


class CmdGuards(unittest.TestCase):
    ENFORCE = False
    setUp, project, sisi, hook, tool, done, table, state, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool, test_core.Core.done,
        test_core.Core.table, test_core.Core.state, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)

    def run_sisi(self, *args, **kw):
        self.env["PATH"] = "/usr/bin:/bin"  # sisi off PATH, as CI runs
        return self.sisi(*args, **kw)

    def worker(self, sid="w1"):
        self.hook("tick", sid=sid)
        self.hook("prompt", sid=sid, prompt="You are a worker. Do this task yourself.")
        self.assertTrue(self.state(sid).get("worker"))

    def test_a_worker_session_cannot_record_done_pick_or_retro(self):
        self.worker()
        before = self.state("w1")
        for args in (("done", *test_core.GOAL), ("pick", "routine"), ("retro", "--no-gap", "nothing fell short here at all", "--term", "value", "--better", "check the totals more often")):
            rc, out, _ = self.run_sisi(*args, sid="w1")
            self.assertEqual(rc, 1, (args, out))
            self.assertIn(REFUSED, out)
        self.assertEqual(self.state("w1"), before)

    def test_a_worker_session_may_still_show_done_and_retro(self):
        self.worker()
        for args in (("done",), ("retro",)):
            self.assertNotIn(REFUSED, self.run_sisi(*args, sid="w1")[1])

    def test_a_lead_session_and_an_unknown_one_still_record(self):
        self.hook("prompt", sid="s1", prompt="build the export")
        rc, out, _ = self.run_sisi("done", *test_core.GOAL, sid="s1")
        self.assertEqual(rc, 0, out)
        self.assertNotIn(REFUSED, self.run_sisi("pick", "routine", sid="never-seen")[1])

    def test_a_second_extend_of_the_same_job_is_refused(self):
        self.table(test_core.WORKERS)
        self.hook("tick")
        self.hook("prompt", prompt="go")
        self.done()
        self.assertEqual((self.sisi("pick", "hard", sid="s1")[0], self.tool("Agent", tool_input={"model": "sonnet"})[0]), (0, 0))
        first = self.run_sisi("judge", "sonnet", "extend", "30", "needs more time here", sid="s1")
        self.assertEqual(first[0], 0, first)
        rc, out, _ = self.run_sisi("judge", "sonnet", "extend", "30", "needs yet more time", sid="s1")
        self.assertEqual(rc, 1, out)
        self.assertIn("extended once already", out)
        [m] = [v for k, v in self.state()["meta"].items() if k.startswith("sonnet ")]
        self.assertEqual(m["reason"], "needs more time here")


if __name__ == "__main__":
    unittest.main()
