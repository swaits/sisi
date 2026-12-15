"""Plan dispatch: as many ready worker nodes as free slots up to 128 running in all, the rest queued, nothing starved."""
import json, os, shutil, sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core, test_plan
except ImportError:
    import test_core, test_plan
sys.path.insert(0, test_core.REPO)
from sisi import plan

REACH = test_plan.REACH


def graph(n, lead_every=0, fan=0):
    """n nodes in plan order: node k needs the node `fan` before it (0: none); every lead_every-th node is the lead's own."""
    return {"nodes": [{"id": "n%d" % k, "cls": "lead" if lead_every and k % lead_every == lead_every - 1 else "routine",
                       "needs": ["n%d" % (k - fan)] if fan and k >= fan else []} for k in range(n)], "state": {}}


class Parallel(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, hook, tool, done, table, state, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool, test_core.Core.done,
        test_core.Core.table, test_core.Core.state, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)
    records, record, ready_plan = test_core.Core.records, test_plan.Plan.record, test_plan.Plan.ready_plan

    def test_slots_are_filled_up_to_128_in_plan_order_and_the_overflow_is_queued(self):
        for ready, go, queued in ((127, 127, 0), (128, 128, 0), (129, 128, 1), (300, 128, 172)):
            p = graph(ready)
            g, q = plan.dispatch(p)
            self.assertEqual((len(g), len(q)), (go, queued))
            self.assertEqual(g + q, ["n%d" % k for k in range(ready)])             # plan order, nothing dropped
        p = graph(129)
        p["state"] = {"n%d" % k: {"st": "running"} for k in range(3)}              # explicit fewer: three already running
        g, q = plan.dispatch(p)
        self.assertEqual((len(g), q), (125, ["n128"]))
        self.assertEqual(g[0], "n3")                                                # running nodes are never started twice
        p["state"] = {"n%d" % k: {"st": "running"} for k in range(128)}
        self.assertEqual(plan.dispatch(p), ([], ["n128"]))                          # full: nothing to start

    def test_300_jobs_with_dependencies_and_lead_work_all_finish_without_starvation(self):
        for fan, lead_every in ((0, 0), (0, 7), (1, 0), (3, 5), (40, 9)):
            p, order, seen = graph(300, lead_every, fan), [], 0
            for _ in range(2000):
                if all(plan.st(p, n["id"]) == "done" for n in p["nodes"]):
                    break
                mine = [i for i in plan.ready(p) if plan.node(p, i)["cls"] == "lead"]   # the lead does its own nodes at once
                p["state"].update({i: {"st": "done"} for i in mine})
                go, q = plan.dispatch(p)
                for i in go:
                    p["state"][i] = {"st": "running"}
                running = [i for i, v in p["state"].items() if v["st"] == "running"]
                self.assertLessEqual(len(running), plan.SLOTS)
                seen = max(seen, len(running))
                if not (go or running or mine):
                    self.fail("starved: nothing runs or starts with work left (fan %d, lead %d)" % (fan, lead_every))
                order += go
                for i in running[:50]:                                               # 50 workers finish each round, oldest first
                    p["state"][i] = {"st": "done"}
            else:
                self.fail("not finished (fan %d, lead %d)" % (fan, lead_every))
            self.assertEqual(sorted(order), sorted(n["id"] for n in p["nodes"] if n["cls"] != "lead"))   # each worker node started exactly once
            fan or lead_every or self.assertEqual(seen, plan.SLOTS)

    def test_record_and_gate_start_128_queue_the_rest_and_ask_again_only_when_a_slot_is_free(self):
        rows = "".join("| w%03d | routine | - | b-%03d | f%03d.py | check | - | exact |\n" % (k, k, k) for k in range(129))
        rows += "| join | lead | %s | - | - | full suite passes | - | the lead merges |\n" % ", ".join("w%03d" % k for k in range(129))
        self.table(test_plan.TABLE)
        self.hook("prompt", sid="s1", prompt="build it")
        self.done("s1")
        rc, out, _ = self.record(REACH + rows)
        self.assertEqual(rc, 0, out)
        line = next(l for l in out.splitlines() if l.startswith("dispatch wave 1 now"))
        self.assertEqual(line.count("w0") + line.count("w1"), 128)
        self.assertNotIn("w128", line)
        self.assertIn("up to 128 run at once", line)
        self.assertIn("1 queued. Start w128", out)
        gate = self.hook("gate")[1]
        self.assertIn("w127", gate)
        self.assertIn("1 queued. Start w128", gate)
        path = os.path.join(self.tmp, "state", "core-sessions", "s1.json")
        s = json.loads(self.read(path))
        s["plan"]["state"] = {"w%03d" % k: {"st": "running", "since": 1, "worker": "x"} for k in range(128)}
        self.write(path, json.dumps(s))
        self.assertNotIn("ready and not started", self.hook("gate")[1])             # full: no action, no false urgency
        s["plan"]["state"].pop("w000")
        self.write(path, json.dumps(s))
        gate = self.hook("gate")[1]                                                  # a slot freed: refill it
        self.assertIn("nodes w000 are ready and not started", gate)                 # the freed node is ready again, w128 still queued
        self.assertIn("1 queued. Start w128", gate)
        exe = "sisi" if shutil.which("sisi") else os.path.join(self.env["SISI_LIB"], "current", "bin", "sisi")
        self.assertIn("`%s pick --node w000`" % exe, gate)

    def test_the_planning_brief_states_the_128_and_why(self):
        self.table(test_plan.TABLE)
        self.hook("prompt", sid="s1", prompt="build it")
        self.done("s1")
        self.assertIn("up to 128 workers at once", self.sisi("plan", "brief", sid="s1")[1])


if __name__ == "__main__":
    unittest.main()
