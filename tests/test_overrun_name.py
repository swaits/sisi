"""The time-overrun warnings name the job they mean, not only the worker: one worker may run several jobs at once.
Black-box CLI tests in a temporary home and store."""
import json, os, re, sys, time, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core, test_plan
except ImportError:
    import test_core, test_plan
sys.path.insert(0, test_core.REPO)

LONG_NODE, LONG_WORKER = "n" * 30, "opencode-go/deepseek-v4.1-flash"
TWO = test_plan.COLS + (
    "| a | routine | - | p-a | sisi/a.py | test a passes | exact spec, test decides |\n"
    "| elev-cuts | routine | - | p-b | sisi/b.py | test b passes | exact spec, test decides |\n"
    "| join | lead | a, elev-cuts | - | - | full suite passes | the lead merges |\n")


class OverrunName(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, hook, tool, done, table, state, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool, test_core.Core.done,
        test_core.Core.table, test_core.Core.state, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)
    ready_plan, record, agent = test_plan.Plan.ready_plan, test_plan.Plan.record, test_plan.Plan.agent

    def two_jobs(self):
        """alpha runs node a and node elev-cuts at once."""
        self.ready_plan(text=TWO)
        for node in ("a", "elev-cuts"):
            rc, out, _ = self.sisi("pick", "--node", node, "--limit", "75", sid="s1")
            self.assertEqual(rc, 0, out)
            self.assertEqual(self.agent("alpha", "sisi node: %s\nbuild it" % node)[0], 0)
        self.assertEqual(len(self.state()["starts"]["alpha"]), 2, self.state())

    def backdate(self, index, minutes):
        """The clock: alpha's open job number `index` began this long ago (its start, its meta and its node move together)."""
        st = self.state()
        old, new = st["starts"]["alpha"][index], time.time() - minutes * 60 - 5
        st["starts"]["alpha"][index] = new
        key = "alpha %r" % old
        if key in st.get("meta", {}):
            st["meta"]["alpha %r" % new] = st["meta"].pop(key)
        for v in (st.get("plan") or {}).get("state", {}).values():
            if v.get("since") == old:
                v["since"] = new
        self.write(os.path.join(self.tmp, "state", "core-sessions", "s1.json"), json.dumps(st))
        return new

    def test_the_overrun_warning_names_the_node_and_the_worker(self):
        self.two_jobs()
        self.backdate(1, 78)
        out = self.hook("prompt", prompt="check")[1]
        self.assertIn("sisi: job elev-cuts (worker alpha) has run 78m (limit 75m)", out)
        self.assertNotIn("job a (", out)

    def test_the_2x_fault_names_the_job_and_its_commands_reach_that_job(self):
        self.two_jobs()
        t_a = self.state()["starts"]["alpha"][0]
        t_b = self.backdate(1, 160)
        out = self.hook("prompt", prompt="check")[1]
        fault = next(l for l in out.splitlines() if "past 2x" in l)
        self.assertIn("job elev-cuts (worker alpha) has run 160m (past 2x 75m limit)", fault)
        commands = re.findall(r"`[^`]*sisi judge ([^`]*)`", fault)
        self.assertTrue(commands and all("--node elev-cuts" in c for c in commands), fault)
        self.assertIn("extend MINUTES", fault)
        # the suggested command, run as printed, reaches that job and no other
        rc, out, _ = self.sisi("judge", "alpha", "extend", "200", "still building the cuts", "--node", "elev-cuts", sid="s1")
        self.assertEqual(rc, 0, out)
        meta = self.state()["meta"]
        self.assertIn("extended", meta["alpha %r" % t_b])
        self.assertNotIn("extended", meta["alpha %r" % t_a])

    def test_the_end_of_turn_reminder_names_the_job(self):
        self.two_jobs()
        self.backdate(1, 80)
        reason = json.loads(self.hook("gate")[1])["reason"]
        self.assertIn("job elev-cuts (worker alpha) was started", reason)
        self.assertIn('sisi judge WORKER bad "<why>" --node elev-cuts', reason)
        self.assertIn('sisi judge WORKER good|bad "<why>" --node elev-cuts', reason)

    def test_a_chore_job_is_named_by_its_chore(self):
        self.table(test_plan.TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        rc, brief, err = self.sisi("plan", "brief", sid="s1")
        self.assertEqual(rc, 0, brief + err)
        cid = re.match(r"sisi chore: .+? ([0-9a-f]{8})\b", brief.splitlines()[0]).group(1)
        rc, out, _ = self.sisi("pick", "routine", "--limit", "30", sid="s1")
        self.assertEqual(rc, 0, out)
        self.tool("Agent", tool_input={"model": "alpha", "prompt": "%s\nRun `sisi chore show %s` and do what it says." % (brief.splitlines()[0], cid)})
        self.backdate(0, 70)
        out = self.hook("prompt", prompt="check")[1]
        self.assertIn("sisi: chore %s (worker alpha) has run 70m (limit 30m)" % cid, out)
        self.assertIn("--chore %s`" % cid, next(l for l in out.splitlines() if "past 2x" in l))

    def test_two_jobs_with_no_node_or_chore_are_told_apart_by_start_time(self):
        self.table(test_plan.TABLE)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"enforce": False}}))
        self.hook("prompt", prompt="build it")
        self.done()
        for _ in range(2):
            self.assertEqual(self.sisi("pick", "routine", "--limit", "30", sid="s1")[0], 0)
            self.tool("Agent", tool_input={"model": "alpha", "prompt": "build it"})
        old, new = self.backdate(0, 90), self.backdate(1, 70)
        out = self.hook("prompt", prompt="check")[1]
        for t, minutes in ((old, 90), (new, 70)):
            self.assertIn("sisi: worker alpha (job started %s) has run %dm" % (time.strftime("%H:%M", time.localtime(t)), minutes), out)
        newest = next(l for l in out.splitlines() if "has run 70m (past 2x" in l)
        self.assertIn('good|bad|out "<why>" --newest`', newest)
        self.assertNotIn("--newest", next(l for l in out.splitlines() if "has run 90m (past 2x" in l))
        self.assertEqual(self.sisi("judge", "alpha", "good", "the newer one finished", "--newest", sid="s1")[0], 0)
        self.assertEqual(self.state()["starts"]["alpha"], [old])

    def test_the_longest_names_leave_the_fault_command_whole(self):
        from sisi import faults, models
        t = time.time() - 9999 * 60
        s = {"starts": {LONG_WORKER: [t]}, "meta": {"%s %r" % (LONG_WORKER, t): {"limit": 4000, "node": LONG_NODE}}}

        def fault():
            models.sync_late(s, self.proj, "s1")
            return faults.lines(self.proj, "s1")

        text = self.in_process(fault)[0][0]
        self.assertIn("job %s (worker %s)" % (LONG_NODE, LONG_WORKER), text)
        self.assertTrue(text.endswith("for the verdict."), text)


if __name__ == "__main__":
    unittest.main()
