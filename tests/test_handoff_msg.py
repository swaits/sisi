"""The handoff's node line: what may follow the id, and a refusal that quotes the line it got, says why it does not
match and names the fix. Black-box hook calls in a temporary home and store."""
import sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core, test_plan
except ImportError:
    import test_core, test_plan
sys.path.insert(0, test_core.REPO)

PLAN = test_plan.COLS + (
    "| elev-cuts | routine | - | p-a | sisi/a.py | test a passes | exact spec |\n"
    "| elev-fill | routine | - | p-b | sisi/b.py | test b passes | exact spec |\n"
    "| docs | routine | elev-cuts, elev-fill | p-c | sisi/c.py | test c passes | exact spec |\n"
    "| join | lead | docs | - | - | suite passes | the lead merges |\n")
FILED = "sisi node: elev-cuts. Your full brief is in /path/brief.md"


class HandoffLine(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, hook, tool, done, table, state, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool, test_core.Core.done,
        test_core.Core.table, test_core.Core.state, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)
    ready_plan, record, pick, agent, decision, denied, nodes = (
        test_plan.Plan.ready_plan, test_plan.Plan.record, test_plan.Plan.pick, test_plan.Plan.agent, test_plan.Plan.decision,
        test_plan.Plan.denied, test_plan.Plan.nodes)

    def refusal(self, brief):
        why = self.denied(self.agent("alpha", brief), "sisi")
        self.assertNotIn("elev-cuts", self.nodes())
        return why

    def test_a_node_line_followed_by_a_full_stop_and_where_the_brief_is_starts_the_node(self):
        self.ready_plan(text=PLAN)
        self.pick("elev-cuts")
        self.assertEqual(self.decision(self.agent("alpha", FILED)), {})
        self.assertEqual(self.nodes(), {"elev-cuts": "running"})

    def test_each_trailing_mark_and_markup_before_the_line_is_accepted(self):
        from sisi import plan
        for line in ("sisi node: elev-cuts", FILED, "sisi node: elev-cuts, then read /x", "sisi node: elev-cuts;", "sisi node: elev-cuts:",
                     "sisi node: elev-cuts and more", "## sisi node: elev-cuts.", "Sisi Node: ELEV-CUTS."):
            m = plan.NODE_LINE.match(line)
            self.assertEqual(m and m.group(1).lower(), "elev-cuts", line)
        for line in ("sisi node: elev-cuts/x", "sisi node: elev-cuts.md", "sisi node: elev_cuts", "sisi node: " + "a" * 31, "Read sisi node: elev-cuts"):
            self.assertIsNone(plan.NODE_LINE.match(line), line)

    def test_a_wrong_first_line_is_quoted_with_the_reason_and_the_fix(self):
        self.ready_plan(text=PLAN)
        self.pick("elev-cuts")
        why = self.refusal("Your full brief is in /path/brief.md\nsisi node: elev-cuts")
        for want in ('"Your full brief is in /path/brief.md"', "first line must be `sisi node: ID`", "it does not start with `sisi node:`",
                     "Fix:", "`sisi pick --node ID`", "elev-cuts, elev-fill"):
            self.assertIn(want, why)

    def test_a_long_first_line_is_cut_to_a_hundred_characters(self):
        self.ready_plan(text=PLAN)
        line = "Do the work " + "x" * 300
        why = self.refusal("\n  " + line + "  \nmore")
        self.assertIn('"%s..."' % line[:100], why)
        self.assertNotIn(line[:101], why)

    def test_an_id_not_in_the_plan_names_the_nearest_ids(self):
        self.ready_plan(text=PLAN)
        why = self.refusal("sisi node: elev-cut. Do it.")
        for want in ('"sisi node: elev-cut. Do it."', "names node elev-cut, which is not in the plan", "Nearest ids: elev-cuts", "Fix:"):
            self.assertIn(want, why)

    def test_an_id_with_invalid_characters_says_which(self):
        self.ready_plan(text=PLAN)
        for line, reason in (("sisi node: elev_cuts", "the id `elev_cuts` has characters outside [a-z0-9-]: `_`"),
                             ("sisi node: elev-cuts/x.", "the id `elev-cuts/x` has characters outside [a-z0-9-]: `/`"),
                             ("sisi node: " + "a" * 31, "is 31 characters long; an id has at most 30"),
                             ("sisi node:", "no id follows `sisi node:`")):
            why = self.refusal(line)
            for want in ('"%s"' % line, reason, "Fix:"):
                self.assertIn(want, why)

    def test_every_handoff_refusal_quotes_its_line_and_names_a_fix(self):
        from sisi import plan
        nodes = plan.parse(PLAN)[0]
        s = {"plan": {"nodes": nodes, "state": {"elev-fill": {"st": "running"}}}}
        for state, line in ((s, "Do it."), (s, "sisi node: nope"), (s, "sisi node: no_pe"), (s, "sisi node:"), (s, "sisi node: join"),
                            (s, "sisi node: docs"), (s, "sisi node: elev-fill"), (s, "sisi chore: plan 00000000"), ({}, "sisi node: docs")):
            why = plan.deny(dict(state), line + "\nrest")[0]
            self.assertIn('Your line: "%s"' % line, why)
            self.assertIn("Fix:", why)
        self.assertIn("the handoff has no text", plan.deny(s, "")[0])

    def test_a_shell_command_is_quoted_at_the_line_that_tried_to_name_a_node(self):
        from sisi import plan
        s = {"plan": {"nodes": plan.parse(PLAN)[0], "state": {}}}
        why = plan.deny(s, 'worker --print "\nsisi node: elev_cuts\nDo it."', shell=True)[0]
        self.assertIn('Your line: "sisi node: elev_cuts"', why)
        self.assertEqual(plan.deny(s, 'worker --print "\n%s"' % FILED[:-1], shell=True)[:2], ("", "elev-cuts"))


if __name__ == "__main__":
    unittest.main()
