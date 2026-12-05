"""The plan: a dependency graph recorded before any work is handed out, and the hooks that hold the lead to it."""
import io, json, os, shutil, sys, unittest
from unittest import mock
try:  # the module, not its class: its tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)

TABLE = test_core.HEADER + (
    "| alpha | host subagent model `alpha` | routine | free | quick | |\n"
    "| beta | host subagent model `beta` | ordinary | free | edits | |\n"
    "| gamma | host subagent model `gamma` | hard | per use | everything | |\n")
COLS = "| node | class | needs | branch | files | check | why |\n|---|---|---|---|---|---|---|\n"
REACH = "| node | class | needs | branch | files | check | reach | why |\n|---|---|---|---|---|---|---|---|\n"
PLAN = COLS + (
    "| a | routine | - | p-a | sisi/a.py | test a passes | exact spec, test decides |\n"
    "| b | ordinary | - | p-b | sisi/b.py | test b passes | some judgement |\n"
    "| c | hard | a, b | p-c | sisi/c.py | test c passes | design judgement, redo costly |\n"
    "| join | lead | c | - | - | full suite passes | the lead merges |\n")
APART = PLAN.replace("| c | hard | a, b |", "| c | hard | a |").replace("| join | lead | c |", "| join | lead | b, c |")  # no worker node joins a and b


class Plan(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, hook, tool, done, table, state, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool, test_core.Core.done,
        test_core.Core.table, test_core.Core.state, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)
    records = test_core.Core.records

    def record(self, text, sid="s1"):
        return self.sisi("plan", "--record", self.write(os.path.join(self.tmp, "plan.md"), text), sid=sid)

    def refused(self, text, why):
        rc, out, _ = self.record(text)
        self.assertEqual(rc, 1, out)
        self.assertIn(why, out)
        self.assertIn("Nothing was recorded", out)
        self.assertNotIn("plan", self.state() if os.path.exists(os.path.join(self.tmp, "state", "core-sessions", "s1.json")) else {})

    def ready_plan(self, sid="s1", text=PLAN):
        self.table(TABLE)
        self.hook("prompt", sid=sid, prompt="build it")
        self.done(sid)
        rc, out, _ = self.record(text, sid)
        self.assertEqual(rc, 0, out)
        return out

    def pick(self, node, sid="s1"):
        rc, out, _ = self.sisi("pick", "--node", node, sid=sid)
        self.assertEqual(rc, 0, out)
        return out

    def agent(self, model, brief, sid="s1", **extra):
        return self.tool("Agent", sid=sid, tool_input=dict({"model": model, "prompt": brief, "isolation": "worktree"}, **extra))

    def decision(self, res):
        rc, out, err = res
        self.assertEqual((rc, err), (0, ""), res)
        return json.loads(out)["hookSpecificOutput"] if out.strip() else {}

    def denied(self, res, why):
        d = self.decision(res)
        self.assertEqual(d.get("permissionDecision"), "deny", d)
        self.assertIn(why, d["permissionDecisionReason"])
        return d["permissionDecisionReason"]

    def nodes(self, sid="s1"):
        return {i: v.get("st") for i, v in self.state(sid)["plan"]["state"].items()}

    # recording: each refusal

    def test_refuses_a_bad_node_id(self):
        self.refused(PLAN.replace("| a |", "| A_1 |"), "node id 'A_1' is not")

    def test_refuses_a_duplicate_node(self):
        self.refused(PLAN.replace("| b | ordinary | - | p-b | sisi/b.py", "| a | ordinary | - | p-b | sisi/b.py"), "node a appears twice")

    def test_refuses_a_missing_need(self):
        self.refused(PLAN.replace("| a, b |", "| a, zz |"), "node c needs zz, which is not a node")

    def test_refuses_a_cycle(self):
        self.refused(PLAN.replace("| a | routine | - |", "| a | routine | c |"), "cycle")

    def test_refuses_an_unknown_class(self):
        self.refused(PLAN.replace("| routine |", "| cheap |"), "class 'cheap'")

    def test_refuses_two_worker_nodes_on_one_branch(self):
        self.refused(PLAN.replace("| p-b |", "| p-a |"), "branch p-a is given to more than one node")

    def test_refuses_a_worker_node_without_a_branch(self):
        self.refused(PLAN.replace("| p-b |", "| - |"), "node b needs a branch of its own")

    def test_refuses_parallel_nodes_that_share_files(self):
        for a, b in (("sisi/a.py", "sisi/a.py"), ("sisi/a", "sisi/a/b.py"), ("sisi/a*.py", "sisi/ab.py")):
            self.refused(APART.replace("| sisi/a.py |", "| %s |" % a).replace("| sisi/b.py |", "| %s |" % b),
                         "nodes a and b can run at the same time")

    def test_parallel_nodes_may_share_files_under_a_worker_join_that_needs_both(self):  # each in its own worktree; the join merges
        out = self.ready_plan(text=PLAN.replace("| sisi/b.py |", "| sisi/a.py |"))
        self.assertIn("dispatch wave 1 now, all in one message: a, b", out)
        self.pick("a")
        self.denied(self.tool("Agent", tool_input={"model": "alpha", "prompt": self.pick_header("a")}), "worktree")

    def test_a_brace_list_of_files_is_each_of_its_files(self):  # `{a,x}.py` was cut at its comma: "x}.py" then collided with any other
        self.ready_plan(text=APART.replace("| sisi/a.py |", "| sisi/{a,x}.py |").replace("| sisi/b.py |", "| tests/{b, x}.py, docs |"))
        nodes = self.state()["plan"]["nodes"]
        self.assertEqual((nodes[0]["files"], nodes[1]["files"]), (["sisi/a.py", "sisi/x.py"], ["tests/b.py", "tests/x.py", "docs"]))
        st = self.state()
        st["plan"]["nodes"][0]["files"], st["plan"]["state"] = ["sisi/{a", "x}.py"], {"a": {"st": "running", "worker": "alpha", "since": 1.0}}  # as recorded before
        self.write(os.path.join(self.tmp, "state", "core-sessions", "s1.json"), json.dumps(st))
        rc, out, _ = self.record(APART.replace("| sisi/a.py |", "| sisi/{a,x}.py |"))
        self.assertEqual(rc, 0, out)                                       # the running node's files are the same files
        self.assertEqual(self.nodes(), {"a": "running"})
        rc, out, _ = self.record(APART.replace("| sisi/a.py |", "| sisi/{a,x}.py |").replace("| sisi/b.py |", "| sisi/{b,x}.py |"))
        self.assertEqual((rc, "sisi/x.py" in out), (1, True), out)

    def test_overlap_refusal_names_the_file_and_never_offers_a_need(self):
        rc, out, _ = self.record(APART.replace("| sisi/b.py |", "| sisi/a.py |"))
        self.assertEqual(rc, 1, out)
        self.assertIn("sisi/a.py", out)
        self.assertIn("one join node", out)
        self.assertIn("split the nodes so their files differ", out)
        self.assertIn("one small owner node", out)
        self.assertNotIn("need the other", out)

    def test_a_need_between_nodes_that_share_a_file_must_say_what_it_uses(self):
        shared = PLAN.replace("| sisi/c.py |", "| sisi/a.py, sisi/b.py |").replace("| b | ordinary | - |", "| b | ordinary | a |")
        rc, out, _ = self.record(shared)
        self.assertEqual(rc, 1, out)
        self.assertIn("node c needs a and both may change sisi/a.py", out)
        self.assertIn("a (what c uses from it)", out)
        self.assertIn("one small owner node", out)
        self.refused(shared.replace("| a, b |", "| a (its parser), b (its table) |"), "node c needs a and both may change")  # two words say nothing
        out = self.ready_plan(text=shared.replace("| a, b |", "| a (the parser a adds, with its errors), b (the table b writes) |"))
        st = self.state()["plan"]["nodes"][2]
        self.assertEqual((st["needs"], st["uses"]["a"]), (["a", "b"], "the parser a adds, with its errors"))
        self.assertIn("ready: a\n", self.sisi("plan", sid="s1")[1])

    def test_a_second_need_does_not_hide_a_collision_need(self):  # c merges nothing of b: its need on a is still asked what it uses
        self.refused(PLAN.replace("| sisi/c.py |", "| sisi/a.py, sisi/c.py |"), "node c needs a and both may change sisi/a.py")
        self.ready_plan(text=PLAN.replace("| sisi/c.py |", "| sisi/a.py, sisi/c.py |").replace("| a, b |", "| a (the parser a adds), b |"))

    def test_a_recorded_need_between_sharing_nodes_is_not_asked_again(self):  # a plan recorded before the rule keeps recording
        shared = PLAN.replace("| sisi/c.py |", "| sisi/a.py, sisi/b.py |").replace("| b | ordinary | - |", "| b | ordinary | a |")
        self.ready_plan(text=PLAN.replace("| b | ordinary | - |", "| b | ordinary | a |"))
        st = self.state()
        st["plan"]["nodes"][2]["files"] = ["sisi/a.py", "sisi/b.py"]
        self.write(os.path.join(self.tmp, "state", "core-sessions", "s1.json"), json.dumps(st))
        self.assertEqual(self.record(shared)[0], 0)

    def test_files_shared_with_a_done_node_are_no_overlap(self):
        self.ready_plan()
        self.assertEqual(self.sisi("plan", "--done", "a", "done by hand and tested", sid="s1")[0], 0)
        more = PLAN.replace("| join | lead | c |", "| d | routine | - | p-d | sisi/a.py | test d passes | follow-up on a's file |\n"
                                                   "| e | routine | a | p-e | sisi/a.py, sisi/e.py | test e passes | uses done a |\n| join | lead | c, d, e |")
        rc, out, _ = self.record(more)
        self.assertEqual((rc, "nodes d and e" in out), (1, True), out)     # two live nodes still may not share a file
        rc, out, _ = self.record(more.replace("| sisi/a.py, sisi/e.py |", "| sisi/e.py |"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.nodes(), {"a": "done"})

    def test_record_and_plan_print_the_width(self):
        out = self.ready_plan()
        line = "width: 2 running or ready now, widest wave 2, longest path 3 of 4 nodes left"
        self.assertIn(line, out)
        self.assertIn(line, self.sisi("plan", sid="s1")[1])
        self.assertNotIn("chain", out)
        for n in ("a", "b"):
            self.assertEqual(self.sisi("plan", "--done", n, "done by hand and tested", sid="s1")[0], 0)
        self.assertIn("width: 1 running or ready now, widest wave 1, longest path 2 of 2 nodes left", self.sisi("plan", sid="s1")[1])

    CHAIN = COLS + "| n1 | routine | - | p-1 | sisi/1.py | test 1 passes | exact |\n" + "".join(
        "| n%d | routine | n%d | p-%d | sisi/%d.py | test %d passes | exact |\n" % (k, k - 1, k, k, k) for k in range(2, 6)) + "| join | lead | n5 | - | - | full suite passes | the lead merges |\n"

    def test_a_chain_is_told_to_replan_at_record_plan_and_once_at_the_gate(self):
        out = self.ready_plan(text=self.CHAIN)
        self.assertIn("width: 1 running or ready now, widest wave 1, longest path 6 of 6 nodes left", out)
        for text in (out, self.sisi("plan", sid="s1")[1]):
            self.assertIn("the plan is a chain: 5 nodes wait behind 1", text)
            self.assertIn("built on most: n1 [routine] by 5, n2 [routine] by 4, n3 [routine] by 3", text)
            self.assertIn("sisi plan brief", text)
        self.assertNotIn("built on", self.ready_plan(sid="s2"))             # nothing in a small plan carries three others
        self.assertIn("built on by: 5 later nodes", self.pick("n1"))
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("n1"))), {})
        out = self.hook("gate")[1]
        self.assertIn('"block"', out)
        self.assertIn("the plan is a chain", out)
        self.assertIn("plan brief", out)
        self.assertNotIn("the plan is a chain", self.hook("gate")[1])      # said once per recorded plan: a gate helps, it does not nag
        self.assertEqual(self.record(self.CHAIN)[0], 0)
        self.assertIn("the plan is a chain", self.hook("gate")[1])         # a new record of a chain is told again

    def test_a_wide_plan_is_never_told_to_replan(self):
        wide = COLS + "".join("| n%d | routine | - | p-%d | sisi/%d.py | test %d passes | exact |\n" % (k, k, k, k) for k in range(1, 7)) + \
            "| join | lead | n1, n2, n3, n4, n5, n6 | - | - | full suite passes | the lead merges |\n"
        out = self.ready_plan(text=wide)
        self.assertIn("width: 6 running or ready now, widest wave 6, longest path 2 of 7 nodes left", out)
        self.assertNotIn("chain", out)

    def test_rerecording_changed_needs_keeps_done_nodes(self):  # fault 41
        self.ready_plan()
        for n in ("a", "b"):
            self.assertEqual(self.sisi("plan", "--done", n, "done by hand and tested", sid="s1")[0], 0)
        rc, out, _ = self.record(PLAN.replace("| b | ordinary | - |", "| b | ordinary | a |").replace("some judgement", "another reason"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.nodes(), {"a": "done", "b": "done"})
        self.assertEqual(self.state()["plan"]["state"]["b"]["evidence"], "done by hand and tested")
        self.assertEqual(self.record(PLAN.replace("test b passes", "test b and b2 pass"))[0], 0)
        self.assertEqual(self.nodes(), {"a": "done"})                      # a done node whose work changed is open again

    def test_judge_refuses_to_guess_between_two_running_nodes(self):  # fault 58
        self.ready_plan(text=PLAN.replace("| b | ordinary |", "| b | routine |"))
        for n in ("a", "b"):
            self.pick(n)
            self.assertEqual(self.decision(self.agent("alpha", self.pick_header(n))), {})
        before = self.state()
        rc, out, _ = self.sisi("judge", "alpha", "good", "did the work well", sid="s1")
        self.assertEqual(rc, 1, out)
        self.assertIn("--node a", out)
        self.assertIn("--node b", out)
        self.assertIn("Nothing was changed", out)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.sisi("judge", "alpha", "good", "did the work well", "--node", "b", sid="s1")[0], 0)
        self.assertEqual(self.nodes(), {"a": "running", "b": "done"})
        self.assertEqual(self.sisi("judge", "alpha", "good", "did the work well", sid="s1")[0], 0)  # one open job: nothing to guess
        self.assertEqual(self.nodes(), {"a": "done", "b": "done"})

    def test_refuses_more_than_one_sink(self):
        self.refused(PLAN.replace("| c | hard | a, b |", "| c | hard | a |"), "exactly one final join")

    def test_refuses_a_final_join_that_is_not_the_leads(self):
        self.refused(PLAN.replace("| join | lead | c | - | - |", "| join | hard | c | p-j | docs |"), "the final join join must be class lead")

    def test_refuses_a_worker_node_without_files_or_check(self):
        self.refused(PLAN.replace("| sisi/b.py |", "| - |"), "worker node b needs files it may change and a check")
        self.refused(PLAN.replace("| test b passes |", "| - |"), "worker node b needs files it may change and a check")

    def test_refuses_no_table(self):
        self.refused("just words", "no table found")

    def test_record_prints_waves_critical_path_dispatch_line_why_and_record(self):
        out = self.ready_plan()
        self.assertIn("critical path 3 wave(s)", out)
        self.assertIn("wave 1: a (routine: exact spec, test decides), b (ordinary: some judgement)", out)
        self.assertIn("dispatch wave 1 now, all in one message: a, b", out)
        self.assertIn("record (last 20 judged per class): routine none judged yet", out)
        self.assertEqual(self.nodes(), {})

    def test_a_table_without_the_why_column_records(self):
        six = "\n".join("|".join(l.split("|")[:-2]) + "|" if l.startswith("|") else l for l in PLAN.splitlines()) + "\n"
        self.assertNotIn("why", six)
        out = self.ready_plan(text=six)
        self.assertIn("wave 1: a (routine), b (ordinary)", out)

    def test_a_reach_column_records_its_cell(self):
        self.ready_plan(text=REACH + (
            "| a | routine | - | p-a | sisi/a.py | test a passes | make this 100x faster | exact spec, test decides |\n"
            "| b | ordinary | - | p-b | sisi/b.py | test b passes |  | some judgement |\n"
            "| join | lead | a, b | - | - | full suite passes |  | the lead merges |\n"))
        self.assertEqual([n["reach"] for n in self.state()["plan"]["nodes"]], ["make this 100x faster", "", ""])

    def test_tables_without_the_reach_column_record_with_reach_empty(self):
        six = "\n".join("|".join(l.split("|")[:-2]) + "|" if l.startswith("|") else l for l in PLAN.splitlines()) + "\n"
        for sid, text in (("s1", PLAN), ("s2", six)):
            self.ready_plan(sid=sid, text=text)
            self.assertEqual({n["reach"] for n in self.state(sid)["plan"]["nodes"]}, {""})

    def test_plan_brief_asks_for_the_reach_column_with_its_four_examples(self):
        self.ready_plan()
        out = self.sisi("plan", "brief", sid="s1")[1]
        self.assertIn("| node | class | needs | branch | files | check | reach | why |", out)
        for ex in ('"make this 100x faster"', '"delete half the codebase without breaking anything"',
                   '"turn every bug we\'ve ever fixed into a property test"',
                   '"find all implicit invariants, formally prove them or find counterexamples"'):
            self.assertIn(ex, out)

    def test_pick_node_prints_the_reach_and_the_reach_line(self):
        from sisi import plan
        self.ready_plan(text=REACH + (
            "| a | routine | - | p-a | sisi/a.py | test a passes | make this 100x faster | exact spec |\n"
            "| b | ordinary | - | p-b | sisi/b.py | test b passes |  | some judgement |\n"
            "| join | lead | a, b | - | - | full suite passes |  | the lead merges |\n"))
        out = self.pick("a")
        self.assertIn("reach: make this 100x faster", out)
        self.assertIn(plan.REACH_LINE, out)

    def test_pick_without_a_node_prints_the_reach_line_but_no_reach(self):
        from sisi import plan
        self.table(TABLE)
        rc, out, _ = self.sisi("pick", "routine")
        self.assertEqual(rc, 0, out)
        self.assertIn(plan.REACH_LINE, out)
        self.assertEqual([l for l in out.splitlines() if l.startswith("reach:")], [], out)
        self.ready_plan(text=REACH + (
            "| a | routine | - | p-a | sisi/a.py | test a passes | make this 100x faster | exact spec |\n"
            "| b | ordinary | - | p-b | sisi/b.py | test b passes |  | some judgement |\n"
            "| join | lead | a, b | - | - | full suite passes |  | the lead merges |\n"))
        out = self.pick("a")
        self.assertEqual(out.count(plan.REACH_LINE), 1, out)

    def test_record_line_counts_the_last_twenty_judged_per_class(self):
        self.table(TABLE + "| delta | host subagent model `delta` | deep | per use | deepest | |\n")
        line = lambda w, v: json.dumps({"ts": "2026-11-20T10:00:00", "worker": w, "verdict": v, "why": "did it fine"})
        self.write(os.path.join(self.data, "outcomes.jsonl"), "\n".join(
            [line("alpha", "bad")] * 5 + [line("alpha", "good")] * 18 + [line("beta", "bad")] + [line("gamma", "out")] + [line("delta", "good")] + [line("nobody", "good")]) + "\n")
        from sisi import plan
        self.assertEqual(self.in_process(plan.record_line)[0],
                         "record (last 20 judged per class): routine 18/20 good, ordinary 0/1 good, hard none judged yet, deep 1/1 good")

    def test_rerecording_keeps_the_state_of_unchanged_nodes(self):
        self.ready_plan()
        self.pick("a")
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("a"))), {})
        self.assertEqual(self.nodes(), {"a": "running"})
        self.assertEqual(self.record(PLAN.replace("test b passes", "test b and b2 pass"))[0], 0)
        self.assertEqual(self.nodes(), {"a": "running"})
        self.assertEqual(self.record(PLAN.replace("test a passes", "test a2 passes"))[0], 0)
        self.assertEqual(self.nodes(), {"a": "running"})                  # a running node keeps its state by id
        self.assertEqual(self.record(PLAN.replace("| sisi/a.py |", "| sisi/a.py, sisi/a2.py |"))[0], 0)
        self.assertEqual(self.nodes(), {"a": "running"})                  # same id and branch: still running
        for changed in (PLAN.replace("| p-a |", "| p-a2 |"), PLAN.replace("| a | routine | - |", "| a2 | routine | - |").replace("| a, b |", "| a2, b |")):
            rc, out, _ = self.record(changed)
            self.assertEqual(rc, 1, out)
            self.assertIn("node a is running", out)
            self.assertEqual(self.nodes(), {"a": "running"})

    def test_a_job_already_running_is_attached_to_a_node_without_a_delegation(self):
        """Fault 36: a node continued on an existing worker by a message stayed "ready and not started"."""
        self.ready_plan()
        self.assertEqual(self.sisi("plan", "--done", "b", "done by hand and tested", sid="s1")[0], 0)
        attach = lambda node, worker: self.sisi("pick", "--node", node, "--started", worker, sid="s1")
        rc, out, _ = attach("c", "gamma")
        self.assertEqual((rc, "not ready" in out), (1, True), out)
        self.assertIn("ready and not started", self.hook("gate")[1])
        self.pick("a")                                                     # the wheel said alpha, but the lead sent it to a running agent
        rc, out, _ = attach("a", "gate-solver")
        self.assertEqual(rc, 0, out)
        self.assertIn("sisi node: a\n", out)                              # the header, reach and all, as any pick of a node prints it
        self.assertIn("\nreach: -\n", out)
        self.assertEqual(self.nodes()["a"], "running")
        self.assertEqual(self.state()["picked"], [])                       # the pick made for this node is withdrawn
        self.assertNotIn("ready and not started", self.hook("gate")[1])
        rc, out, _ = attach("a", "gate-solver")
        self.assertEqual((rc, "already running" in out), (1, True), out)
        self.assertEqual(self.record(PLAN.replace("test a passes", "test a2 passes"))[0], 0)
        self.assertEqual(self.nodes()["a"], "running")
        rc, out, _ = self.sisi("judge", "gate-solver", "good", "did the node in one pass", "--node", "a", sid="s1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.nodes()["a"], "done")
        self.pick("c")                                                     # a table worker named shortly is stored as the table names it
        self.assertEqual(attach("c", "GAMMA")[0], 0)
        self.assertEqual((list(self.state()["starts"]).count("gamma"), self.state()["picked"]), (1, []))
        self.assertEqual(self.sisi("judge", "gamma", "good", "did the node in one pass", "--node", "c", sid="s1")[0], 0)

    def pick_header(self, node, sid="s1"):
        st = self.state(sid)
        n = next(x for x in st["plan"]["nodes"] if x["id"] == node)
        return "sisi node: %s\nbranch: %s\nYou are a worker.\nDo it." % (node, n["branch"])

    def test_plan_brief_is_a_chore_built_from_done_with_the_total_cost_rule(self):
        self.ready_plan()
        rc, out, _ = self.sisi("plan", "brief", sid="s1")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out.splitlines()[0], r"^sisi chore: plan [0-9a-f]{8}$")
        for want in ("export every row without losing any", "1. row counts match", "| node | class | needs | branch | files | check | reach | why |",
                     "routine, ordinary, hard, deep, or lead", "Class by total cost", "routine nodes whenever their",
                     "deep (the dearest tier)", "never inherited as hard or deep", "record (last 20 judged per class)",
                     "prefer many small nodes", "quick test of its own change", "merges its needs, runs them once and fixes what broke"):
            self.assertIn(want, out)

    def test_a_mid_graph_join_takes_the_slow_check_and_its_header_names_the_branches_to_merge(self):
        self.ready_plan(text=COLS + (
            "| a | routine | - | p-a | sisi/a.py | test a passes | exact spec |\n"
            "| b | routine | - | p-b | sisi/b.py | test b passes | exact spec |\n"
            "| merge | ordinary | a, b | p-m | sisi/a.py, sisi/b.py | full suite passes | merge, run once, fix |\n"
            "| join | lead | merge | - | - | released | the lead releases |\n"))
        for n in "ab":
            self.assertEqual(self.sisi("plan", "--done", n, "test %s ok" % n, sid="s1")[0], 0)
        self.assertIn("needs done: a on p-a (test a ok), b on p-b (test b ok)", self.pick("merge"))

    def test_a_retro_clears_the_plan_of_finished_work(self):
        self.ready_plan()
        for n in (1, 2):
            self.done("s1", "--pass", str(n), "seen in the test output")
        self.assertEqual(self.sisi("retro", "--no-gap", "every check passed with the tests shown", *test_core.NG, sid="s1")[0], 0)
        self.assertNotIn("plan", self.state())
        self.assertNotIn("done", self.state())
        self.assertIn("unit", self.records()[-1])

    # a retro recorded while the work is still open

    def running_a(self):
        self.ready_plan()
        self.pick("a")
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("a"))), {})
        self.assertEqual(self.sisi("plan", "--done", "b", "done by hand and tested", sid="s1")[0], 0)

    def gap(self):
        rc, out, _ = self.sisi("retro", "--gap", "the worker ran out of time", "--cause", "the brief was far too wide", "--improve", "Split a wide brief into two nodes",
                               "--term", "time", "--problem", "briefs too wide", "--level", "core", sid="s1")
        self.assertEqual(rc, 0, out)
        return out

    def test_a_retro_while_work_is_open_keeps_done_and_the_plan(self):  # fault 34
        self.running_a()
        self.assertEqual(self.sisi("learn", "--level", "user", "Always split a wide brief", sid="s1")[0], 0)
        out = self.gap()
        self.assertIn("the work stays open (checks 1, 2 have no verdict; nodes a are running)", out)
        self.assertNotIn("no done recorded", self.sisi("done", sid="s1")[1])
        self.assertIn("a [routine] running (alpha", self.sisi("plan", sid="s1")[1])
        self.assertEqual(self.nodes(), {"a": "running", "b": "done"})
        self.assertEqual((self.records()[-1]["open"], "unit" in self.records()[-1]), (True, False))
        self.assertEqual(self.sisi("judge", "alpha", "good", "did the work well", sid="s1")[0], 0)  # the running job is still tracked
        self.assertEqual(self.nodes(), {"a": "done", "b": "done"})

    def test_node_states_survive_a_retro_and_rerecording_done_and_the_plan(self):  # fault 29
        self.running_a()
        self.gap()
        self.done()
        self.assertEqual(self.record(PLAN)[0], 0)
        self.assertEqual(self.nodes(), {"a": "running", "b": "done"})
        self.assertNotIn("nodes a", self.hook("gate")[1])

    def test_rerecording_done_alone_keeps_every_node_state(self):
        self.running_a()
        self.done()
        self.assertEqual(self.nodes(), {"a": "running", "b": "done"})

    def test_passed_checks_do_not_close_work_while_a_node_runs(self):
        self.running_a()
        for n in (1, 2):
            self.done("s1", "--pass", str(n), "seen in the test output")
        self.hook("gate")
        self.assertEqual(self.nodes(), {"a": "running", "b": "done"})
        self.assertIn("nodes a are running", self.gap())
        self.hook("gate")
        self.assertEqual(self.nodes(), {"a": "running", "b": "done"})
        self.assertEqual(len(self.records()), 1)

    def test_midwork_retro_keeps_changed_state_until_work_closes(self):
        self.running_a()
        self.tool("Edit")
        self.gap()
        self.assertTrue(self.state().get("changed"))
        self.assertEqual(self.sisi("judge", "alpha", "good", "finished node a cleanly", sid="s1")[0], 0)
        self.assertEqual(self.sisi("plan", "--done", "c", "done by hand and tested", sid="s1")[0], 0)
        for n in (1, 2):
            self.done("s1", "--pass", str(n), "seen in the test output")
        self.assertIn("no retro yet", self.hook("gate")[1])

    def test_deep_plan_node_picks_deep_or_falls_back_to_hard(self):
        deep_plan = COLS + (
            "| d | deep | - | p-d | sisi/d.py | test d passes | novel central mechanism |\n"
            "| join | lead | d | - | - | full suite passes | the lead merges |\n")
        self.ready_plan(text=deep_plan)
        # no deep row in TABLE -> falls back to hard (gamma)
        out = self.pick("d")
        self.assertIn("worker: gamma", out)
        self.assertIn("no deep worker", out)
        self.assertIn("sisi node: d", out)
        self.assertEqual(self.decision(self.agent("gamma", self.pick_header("d"))), {})
        self.assertEqual(self.nodes(), {"d": "running"})
        self.assertEqual(self.sisi("judge", "gamma", "bad", "try again with deep model", sid="s1")[0], 0)
        # add a deep row -> pick --node d picks delta directly
        self.table(TABLE + "| delta | host subagent model `delta` | deep | per use | deepest | |\n")
        out = self.pick("d")
        self.assertIn("worker: delta", out)
        self.assertNotIn("no deep worker", out)
        self.assertIn("sisi node: d", out)
        self.assertEqual(self.decision(self.agent("delta", self.pick_header("d"))), {})
        self.assertEqual(self.sisi("judge", "delta", "good", "designed the central mechanism cleanly", sid="s1")[0], 0)
        self.assertEqual(self.nodes(), {"d": "done"})

    # pick --node

    def test_pick_node_takes_class_and_branch_and_prints_the_header(self):
        self.ready_plan()
        out = self.pick("a")
        self.assertIn("worker: alpha", out)
        for want in ("sisi node: a", "branch: p-a (its own worktree and build folder)", "may change: sisi/a.py", "check: test a passes", "needs done: -"):
            self.assertIn(want, out)
        self.assertIn("record (last 20 judged per class)", out)
        self.assertEqual(self.state()["pending"]["alpha"], [{"limit": None, "branch": "p-a", "node": "a"}])

    def test_pick_node_refuses_a_waiting_or_lead_node(self):
        self.ready_plan()
        rc, out, _ = self.sisi("pick", "--node", "c", sid="s1")
        self.assertEqual(rc, 1)
        self.assertIn("node c is not ready (needs not done: a, b)", out)
        rc, out, _ = self.sisi("pick", "--node", "join", sid="s1")
        self.assertEqual(rc, 1)
        self.assertIn('sisi plan --done join', out)

    # the hook: each reason to deny

    def test_deny_without_done(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.denied(self.agent("alpha", "Do it."), "no done is recorded yet")

    def test_deny_without_a_plan(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        self.assertEqual(self.sisi("pick", "routine", sid="s1")[0], 0)
        why = self.denied(self.agent("alpha", "Do it."), "no plan is recorded")
        self.assertIn("sisi plan brief", why)
        self.assertEqual(self.state().get("delegations_since", 0), 0)   # a denied call is no delegation
        self.assertEqual(self.state()["picked"], ["alpha"])             # and spends no pick

    def test_a_chore_brief_passes_without_a_plan(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        self.assertEqual(self.decision(self.agent("gamma", brief)), {})
        self.assertEqual(self.state().get("chores"), [])                 # spent
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        self.denied(self.agent("gamma", brief), "is not one sisi printed in this session")

    def test_a_chore_line_must_carry_the_printed_brief(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        self.denied(self.tool("Agent", tool_input={"model": "gamma", "description": "sisi chore: plan", "prompt": "Arbitrary unplanned work"}),
                    "no plan is recorded")                                   # the longest field is the brief: no chore line in it
        self.denied(self.tool("Agent", tool_input={"model": "gamma", "description": "x", "prompt": "sisi chore: plan\nArbitrary unplanned work"}),
                    "is not one sisi printed in this session")
        self.denied(self.agent("gamma", brief.replace("Goal:", "Goal: and also rewrite the installer")), "is not one sisi printed")
        self.assertNotIn("permissionDecision", self.decision(self.agent("gamma", brief + "\nAlso: the lead's own note after it.")))

    def test_the_longest_field_is_the_brief(self):
        self.ready_plan()
        self.pick("a")
        self.denied(self.tool("Agent", tool_input={"model": "alpha", "isolation": "worktree", "description": self.pick_header("a"),
                                                   "prompt": "Unrelated work that is not in the plan at all, described at length here."}), "first line must be")
        self.assertNotIn("a", self.nodes())

    def test_a_shell_worker_brief_carries_its_node_or_chore_on_any_line(self):
        self.ready_plan()
        self.table(test_core.WORKERS)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"shell_workers": True}}))
        self.pick("a")
        d = self.decision(self.tool("Bash", tool_input={"command": 'agy --print "\n%s"' % self.pick_header("a")}))
        self.assertNotIn("permissionDecision", d)
        self.assertEqual(self.nodes(), {"a": "running"})
        brief = self.sisi("models", "research", sid="s1")[1]
        self.assertEqual(self.sisi("pick", "routine", sid="s1")[0], 0)
        self.assertNotIn("permissionDecision", self.decision(self.tool("Bash", tool_input={"command": 'agy --print "\n%s"' % brief})))
        self.assertEqual(self.state()["chores"], [])

    def test_fail_refuses_a_running_node(self):
        self.ready_plan()
        self.pick("a")
        self.agent("alpha", self.pick_header("a"))
        rc, out, _ = self.sisi("plan", "--fail", "a", "I think it went wrong", sid="s1")
        self.assertEqual(rc, 1)
        self.assertIn("only its worker's verdict", out)
        self.assertEqual(self.nodes(), {"a": "running"})

    def test_bad_needs_and_orphan_state_do_not_crash(self):
        self.ready_plan()
        path = os.path.join(self.tmp, "state", "core-sessions", "s1.json")
        s = self.state()
        s["plan"]["nodes"][2]["needs"] = ["a", 7, None, "b"]
        s["plan"]["state"] = {"ghost": {"st": "running", "worker": "alpha", "since": 1.0}}
        self.write(path, json.dumps(s))
        rc, out, err = self.sisi("plan", sid="s1")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertIn("ready: a, b", out)
        self.assertEqual(self.sisi("pick", "--node", "a", sid="s1")[0], 0)
        self.assertEqual(self.record(PLAN)[0], 0)

    def test_an_invented_chore_line_is_denied(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        why = self.denied(self.agent("gamma", "sisi chore: anything\nDo it."), "`sisi chore: anything` brief is not one sisi printed")
        self.assertIn("no done is recorded", why)

    def test_sisis_own_chore_briefs_carry_their_line_and_pass(self):
        self.table(TABLE)
        self.hook("prompt", prompt="tidy up")
        for args, line in ((("rules", "organize"), "sisi chore: rules organize"), (("models", "research"), "sisi chore: models research")):
            rc, brief, _ = self.sisi(*args, sid="s1")
            self.assertEqual(rc, 0, brief)
            self.assertRegex(brief.splitlines()[0], r"^%s [0-9a-f]{8}$" % line)
            self.assertEqual(self.sisi("pick", "routine", sid="s1")[0], 0)
            self.assertNotIn("permissionDecision", self.decision(self.agent("alpha", brief)), line)
        self.assertEqual(self.state()["chores"], [])

    def chore_id(self, brief):
        return brief.splitlines()[0].rsplit(" ", 1)[-1]

    def short_brief(self, brief):
        return brief.splitlines()[0] + "\nRun `sisi chore show %s` and do what it says." % self.chore_id(brief)

    def test_a_chore_id_is_issued_and_printed_on_the_first_line(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        cid = self.chore_id(brief)
        self.assertRegex(cid, r"^[0-9a-f]{8}$")
        self.assertIn(cid, [x[3] for x in self.state()["chores"]])

    def test_a_short_delegation_with_the_id_passes_once(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        self.assertEqual(self.decision(self.agent("gamma", self.short_brief(brief))), {})
        self.assertEqual(self.state().get("chores"), [])

    def test_a_reused_chore_id_is_denied(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        self.assertEqual(self.decision(self.agent("gamma", self.short_brief(brief))), {})
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        self.denied(self.agent("gamma", self.short_brief(brief)), "is not one sisi printed in this session")

    def test_a_wrong_chore_id_is_denied(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        cid = self.chore_id(brief)
        wrong = ("0" if cid[0] != "0" else "1") + cid[1:]
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        why = self.denied(self.agent("gamma", "sisi chore: plan %s\nRun `sisi chore show %s` and do what it says." % (wrong, wrong)),
                          "is not one sisi printed in this session")
        self.assertIn("sisi plan brief", why)

    def test_another_sessions_chore_id_is_denied(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        self.hook("prompt", sid="s2", prompt="build it")
        self.done(sid="s2")
        self.assertEqual(self.sisi("pick", "hard", sid="s2")[0], 0)
        self.denied(self.agent("gamma", self.short_brief(brief), sid="s2"), "is not one sisi printed in this session")

    def test_chore_show_prints_the_brief_and_unknown_id_fails(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        cid = self.chore_id(brief)
        rc, out, _ = self.sisi("chore", "show", cid, sid="s2")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, brief)
        rc, out, _ = self.sisi("chore", "show", "deadbeef")
        self.assertEqual(rc, 1, out)
        self.assertIn("deadbeef", out)

    def test_a_full_text_delegation_with_the_id_still_passes(self):
        self.table(TABLE)
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("plan", "brief", sid="s1")[1]
        self.assertEqual(self.sisi("pick", "hard", sid="s1")[0], 0)
        self.assertEqual(self.decision(self.agent("gamma", brief)), {})
        self.assertEqual(self.state().get("chores"), [])

    def test_a_shell_worker_may_carry_the_id_line_on_any_line(self):
        self.table(test_core.WORKERS)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"shell_workers": True, "enforce": True}}))
        self.hook("prompt", prompt="build it")
        self.done()
        brief = self.sisi("models", "research", sid="s1")[1]
        self.assertEqual(self.sisi("pick", "routine", sid="s1")[0], 0)
        d = self.decision(self.tool("Bash", tool_input={"command": 'agy --print "\n%s"' % self.short_brief(brief)}))
        self.assertNotIn("permissionDecision", d)
        self.assertEqual(self.state()["chores"], [])

    def test_deny_an_unpicked_model(self):
        self.ready_plan()
        self.denied(self.agent("alpha", self.pick_header("a")), "the wheel did not give you this worker")

    def test_deny_a_call_with_no_model(self):
        self.ready_plan()
        self.pick("a")
        res = self.tool("Agent", tool_input={"prompt": self.pick_header("a"), "isolation": "worktree"})
        self.denied(res, "no model is named")

    def test_deny_a_model_not_in_the_table(self):
        self.ready_plan()
        self.pick("a")
        self.denied(self.agent("zeta", self.pick_header("a")), "not in the models table")

    def test_deny_a_brief_without_a_node_line(self):
        self.ready_plan()
        self.pick("a")
        self.denied(self.agent("alpha", "You are a worker. Do it."), "first line must be `sisi node: ID`")

    def test_deny_a_node_line_that_is_not_the_first_line(self):
        self.ready_plan()
        self.pick("a")
        self.denied(self.agent("alpha", "Do this.\nsisi node: a"), "first line must be `sisi node: ID`")

    def test_deny_a_node_that_is_not_ready(self):
        self.ready_plan()
        self.pick("a")
        self.denied(self.agent("alpha", "sisi node: c\nDo it."), "node c is not ready (needs not done: a, b)")

    def test_deny_a_node_already_running(self):
        self.ready_plan()
        self.pick("a")
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("a"))), {})
        self.assertEqual(self.sisi("pick", "routine", sid="s1")[0], 0)
        self.denied(self.agent("alpha", self.pick_header("a")), "node a is not ready (already running)")

    def test_deny_a_worker_picked_for_another_node(self):
        self.ready_plan(text=PLAN.replace("| b | ordinary |", "| b | routine |"))
        self.pick("a")
        self.denied(self.agent("alpha", "sisi node: b\nDo it."), "picked for node a, not b")

    def test_two_picks_of_one_worker_are_spent_by_node_not_by_order(self):
        self.ready_plan(text=PLAN.replace("| b | ordinary |", "| b | routine |"))
        self.pick("a")
        self.pick("b")
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("b"))), {})
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("a"))), {})
        self.assertEqual(self.nodes(), {"a": "running", "b": "running"})

    def test_deny_a_shell_out_to_a_worker(self):
        self.table(test_core.WORKERS)
        self.hook("prompt", prompt="build it")
        self.done()
        self.denied(self.tool("Bash", tool_input={"command": 'agy --print "sisi chore: x"'}), "do not shell out to a worker")

    def test_deny_a_parallel_node_without_its_own_worktree(self):
        self.ready_plan()
        self.pick("a")
        self.denied(self.agent("alpha", self.pick_header("a"), isolation=None), 'isolation "worktree"')
        self.pick("b")
        res = self.tool("mcp__t3-code__delegate_task", tool_input={"task": self.pick_header("b"), "target": {"model": "beta"}, "isolation": "shared"})
        self.denied(res, 'isolation "worktree"')

    def test_the_deny_is_the_decision_not_a_reminder(self):
        """Fails if watch stops printing a deny: the call would go through with only a note."""
        self.ready_plan()
        d = self.decision(self.agent("alpha", "Do it."))
        self.assertEqual(d.get("permissionDecision"), "deny")
        self.assertNotIn("additionalContext", d)

    def test_the_planned_delegation_passes_and_runs_its_node(self):
        self.ready_plan()
        self.pick("a")
        self.pick("b")
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("a"))), {})
        res = self.tool("mcp__t3-code__delegate_task", tool_input={"task": self.pick_header("b"), "target": {"model": "beta"}, "isolation": "worktree"})
        self.assertEqual(self.decision(res), {})
        self.assertEqual(self.nodes(), {"a": "running", "b": "running"})
        self.assertEqual(self.state()["delegations_since"], 2)

    def test_sisi_commands_and_direct_edits_are_never_denied(self):
        self.ready_plan()
        self.assertEqual(self.decision(self.tool("Bash", tool_input={"command": "sisi plan"})), {})
        d = self.decision(self.tool("Edit", tool_input={"file_path": "x"}))
        self.assertNotIn("permissionDecision", d)

    def test_workers_are_never_denied(self):
        self.table(TABLE)
        self.assertEqual(self.decision(self.tool("Agent", sid="w1", agent_id="sub1", tool_input={"prompt": "Do it."})), {})
        self.hook("prompt", sid="w2", prompt="You are a worker. Do this task yourself.")
        self.assertEqual(self.decision(self.tool("Agent", sid="w2", tool_input={"prompt": "Do it."})), {})

    def test_enforce_false_gives_reminders(self):
        self.ready_plan()
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"enforce": False}}))
        d = self.decision(self.agent("alpha", "Do it."))
        self.assertNotIn("permissionDecision", d)
        self.assertIn("first line must be `sisi node: ID`", d["additionalContext"])
        self.assertIn("the wheel did not give you", d["additionalContext"])
        self.assertEqual(self.state()["delegations_since"], 1)

    def test_an_error_inside_watch_lets_the_call_through(self):
        self.ready_plan()
        from sisi import cli, plan
        stdin = io.StringIO(json.dumps({"session_id": "s1", "cwd": self.proj, "hook_event_name": "PreToolUse", "tool_name": "Agent",
                                        "tool_input": {"model": "alpha", "prompt": "Do it."}}))
        with mock.patch.object(plan, "deny", side_effect=RuntimeError("boom")), mock.patch.object(sys, "stdin", stdin):
            rc, out = self.in_process(cli.main, ["watch"])
        self.assertEqual((rc, out), (0, ""))
        self.assertIn("boom", self.read(self.tmp, "state", "core-errors.log"))

    def test_a_brief_in_another_field_is_read(self):
        self.ready_plan()
        self.pick("a")
        res = self.tool("subagent_spawn", tool_input={"objective": self.pick_header("a"), "model": "alpha"})
        d = self.decision(res)
        self.assertNotIn("permissionDecision", d)                       # a tool with no isolation field: reminded only
        self.assertIn('isolation "worktree"', d["additionalContext"])
        self.assertEqual(self.nodes(), {"a": "running"})

    def test_a_call_with_no_text_is_reminded_not_denied(self):
        self.ready_plan()
        d = self.decision(self.tool("Workflow", tool_input={"steps": [1, 2]}))
        self.assertNotIn("permissionDecision", d)
        self.assertIn("first line must be", d["additionalContext"])

    def test_a_session_with_no_request_yet_is_reminded_not_denied(self):
        self.table(TABLE)
        d = self.decision(self.agent("alpha", "Do it.", sid="fresh"))
        self.assertNotIn("permissionDecision", d)
        self.assertIn("no done is recorded", d["additionalContext"])

    def test_a_node_in_sequence_needs_no_worktree(self):
        seq = COLS + ("| a | routine | - | p-a | sisi/a.py | test a passes | x |\n| b | routine | a | p-b | sisi/b.py | test b passes | x |\n"
                      "| join | lead | b | - | - | suite passes | x |\n")
        self.ready_plan(text=seq)
        self.pick("a")
        self.assertEqual(self.decision(self.agent("alpha", self.pick_header("a"), isolation=None)), {})

    def test_done_refuses_a_running_worker_node(self):
        self.ready_plan()
        self.pick("a")
        self.agent("alpha", self.pick_header("a"))
        rc, out, _ = self.sisi("plan", "--done", "a", "it looks finished to me", sid="s1")
        self.assertEqual(rc, 1)
        self.assertIn("sisi judge WORKER", out)
        self.assertEqual(self.nodes(), {"a": "running"})

    def test_a_damaged_plan_state_does_not_crash(self):
        self.ready_plan()
        path = os.path.join(self.tmp, "state", "core-sessions", "s1.json")
        s = self.state()
        s["plan"]["state"] = {"a": "junk", "b": {"st": 5}, "c": None}
        self.write(path, json.dumps(s))
        rc, out, err = self.sisi("plan", sid="s1")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertIn("ready: a, b", out)
        self.assertEqual(self.sisi("pick", "--node", "a", sid="s1")[0], 0)
        s["plan"]["state"] = ["junk"]
        self.write(path, json.dumps(s))
        self.assertEqual(self.sisi("plan", sid="s1")[0], 0)

    def test_judge_moves_only_the_node_its_job_started(self):
        from sisi import plan
        s = {"plan": {"nodes": [{"id": "a", "cls": "routine", "needs": [], "branch": "b", "files": ["x"], "check": "c"}],
                      "state": {"a": {"st": "running", "worker": "alpha", "since": 100.0}}}}
        plan.judged(s, "alpha", 200.0, "good")
        self.assertEqual(s["plan"]["state"]["a"]["st"], "running")
        plan.judged(s, "alpha", 100.0, "good")
        self.assertEqual(s["plan"]["state"]["a"]["st"], "done")

    # judge and the end of the turn

    def test_judge_good_marks_done_and_bad_reopens(self):
        self.ready_plan()
        self.pick("a")
        self.pick("b")
        self.agent("alpha", self.pick_header("a"))
        self.tool("Agent", tool_input={"model": "beta", "prompt": self.pick_header("b"), "isolation": "worktree"})
        self.assertEqual(self.sisi("judge", "alpha", "good", "did the work well", sid="s1")[0], 0)
        self.assertEqual(self.sisi("judge", "beta", "bad", "broke the tests badly", sid="s1")[0], 0)
        self.assertEqual(self.nodes(), {"a": "done", "b": "failed"})
        out = self.sisi("plan", sid="s1")[1]
        self.assertIn("ready: b", out)
        self.assertIn("a [routine] done", out)

    def test_a_node_coming_back_has_the_plan_reassessed(self):  # the graph is kept current as nodes return
        self.ready_plan()
        self.pick("a")
        self.agent("alpha", self.pick_header("a"))
        out = self.sisi("judge", "alpha", "good", "did the work well", "--node", "a", sid="s1")[1]
        self.assertIn("node a is back (done). Re-assess the plan now", out)
        self.assertIn("sisi plan --record FILE", out)
        self.assertIn("width: 1 running or ready now, widest wave 1, longest path 3 of 3 nodes left", out)
        self.pick("b")
        self.tool("Agent", tool_input={"model": "beta", "prompt": self.pick_header("b"), "isolation": "worktree"})
        out = self.sisi("judge", "beta", "bad", "broke the tests badly", sid="s1")[1]
        self.assertIn("node b is back (failed). Re-assess the plan now", out)
        out = self.sisi("plan", "--done", "b", "done by hand and tested", sid="s1")[1]
        self.assertIn("node b is back (done). Re-assess the plan now", out)
        brief = self.sisi("plan", "brief", sid="s1")[1]
        self.assertIn("cannot be planned until", brief)
        self.assertIn("own worktree", brief)
        self.assertIn("what builds on a node", brief)

    def test_gate_sends_the_lead_back_while_nodes_are_ready_and_not_started(self):
        self.ready_plan()
        rc, out, _ = self.hook("gate")
        self.assertIn('"block"', out)
        self.assertIn("nodes a, b are ready and not started", out)
        exe = "sisi" if shutil.which("sisi") else os.path.join(self.tmp, "lib", "current", "bin", "sisi")
        self.assertIn("`%s pick --node a` `%s pick --node b`" % (exe, exe), out)

    def test_gate_lets_the_turn_end_while_nodes_only_run(self):
        self.ready_plan()
        for n, m in (("a", "alpha"), ("b", "beta")):
            self.pick(n)
            self.assertEqual(self.decision(self.agent(m, self.pick_header(n))), {})
        self.assertEqual(self.hook("gate")[1], "")

    def test_gate_lets_the_turn_end_when_only_the_lead_join_is_ready(self):
        self.ready_plan()
        for n in ("a", "b", "c"):
            self.assertEqual(self.sisi("plan", "--done", n, "done by hand and tested", sid="s1")[0], 0)
        out = self.hook("gate")[1]
        self.assertNotIn("is yours and ready", out)  # the lead may be waiting on its own job; unsaid checks still speak for themselves

    def test_gate_still_blocks_on_a_ready_worker_node_beside_a_ready_lead_node(self):
        self.ready_plan()
        self.assertEqual(self.sisi("plan", "--done", "c", "done by hand and tested", sid="s1")[0], 0)
        self.assertEqual(self.sisi("plan", "--done", "a", "done by hand and tested", sid="s1")[0], 0)
        out = self.hook("gate")[1]
        self.assertIn('"block"', out)
        self.assertIn("nodes b are ready and not started", out)


if __name__ == "__main__":
    unittest.main()
