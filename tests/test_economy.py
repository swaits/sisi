"""The cost-aware delegation wording: rule 4 keeps its 128 and Persistent guarantees, rule 5 weighs each worker's cost
against the lead's and the quota, the meter and the planning brief say the same, and the rulebook stays in budget."""
import os, shutil, sys, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from sisi import hooks, plan, store


def norm(text):
    return " ".join(text.split())


class Economy(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(REPO, "canon", "core.md"), encoding="utf-8") as f:
            self.raw = f.read()
        self.book = norm(self.raw)

    def test_rule_5_weighs_cost_against_the_lead_and_the_quota(self):
        for phrase in ("lead check", "Batch related tasks", "duplicate discovery", "weekly quota",
                       "least expensive capable", "Stop once the checks pass", "`sisi pick --node ID`",
                       "`--review-of WORKER`", "host's delegation tool"):
            self.assertIn(phrase, self.book)
        self.assertNotIn("Delegate everything", self.book)

    def test_the_meter_says_delegate_the_rest_only_when_a_worker_costs_less(self):
        self.assertIn("Delegate the rest when a worker costs less", norm(hooks.METER))
        exe = "sisi" if shutil.which("sisi") else os.path.join(store.LIB, "current", "bin", "sisi")
        self.assertIn('`%s direct "<reason>"`' % exe, hooks.say(hooks.METER))

    def test_the_planning_brief_counts_setup_shared_context_and_stops_at_the_checks(self):
        brief = norm(plan.BRIEF)
        for phrase in ("pays for its setup", "share context", "duplicate discovery", "Stop once the checks pass",
                       "up to 128 workers at once"):
            self.assertIn(phrase, brief)


if __name__ == "__main__":
    unittest.main()
