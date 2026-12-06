"""Tests for `sisi judge WORKER drop` (withdraw a job, no outcome) and for correcting a judgement already recorded.
Black-box CLI tests in a temporary home and store."""
import glob, hashlib, json, os, re, subprocess, sys, time, unittest

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = os.path.expanduser("~")
TABLE = ("| worker | how to call it | use for | cost | good at, bad at | notes |\n|---|---|---|---|---|---|\n"
         "| alpha | host subagent model `alpha` | routine | free | quick | |\n")
PLAN = ("| node | class | needs | branch | files | check | why |\n|---|---|---|---|---|---|---|\n"
        "| a | routine | - | feat-a | sisi/a.py | test a passes | exact spec |\n"
        "| join | lead | a | - | - | suite passes | lead joins |\n")


def tree():
    """A fingerprint of the product tree, so a test that writes into it is caught."""
    out = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(REPO, "sisi", "*")) + glob.glob(os.path.join(REPO, "canon", "*"))):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out.update(p.encode() + f.read())
    return out.hexdigest()


class JudgeFix(unittest.TestCase):
    def setUp(self):
        before = tree()
        self.addCleanup(lambda: self.assertEqual(tree(), before, "a test wrote into the product tree"))
        book = os.path.join(REAL_HOME, ".claude", "CLAUDE.md")
        mine = self.read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(self.read(book) if os.path.exists(book) else None, mine,
                                                 "a test wrote the person's own rules file"))
        self.tmp = support.scratch(self, "sisi-test-")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(os.path.join(self.data, "offered"))
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"enforce": True}}))
        self.env = dict(os.environ, HOME=self.tmp, SISI_DATA=self.data, SISI_STATE=os.path.join(self.tmp, "state"),
                        SISI_LIB=os.path.join(self.tmp, "lib"), CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "claude"),
                        PATH="/usr/bin:/bin")  # sisi off PATH, as CI runs
        for name in ("SISI_SESSION_ID", "CLAUDE_ENV_FILE", "XDG_DATA_HOME", "XDG_STATE_HOME", "CODEX_HOME", "CLAUDE_CODE_ENTRYPOINT"):
            self.env.pop(name, None)
        support.point_env_file(self)
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        subprocess.run(["git", "init", "-q"], cwd=self.proj, check=True, capture_output=True)
        self.write(os.path.join(self.data, "models.md"), TABLE)
        self.write(os.path.join(self.data, "offered", "unknown.txt"),
                   "listed %s by harness unknown\nalpha\n" % time.strftime("%Y-%m-%dT%H:%M:%S"))
        self.hook("tick")
        self.hook("prompt", prompt="work on the project")
        rc, out, err = self.sisi("done", "--goal", "ship the judge fix cleanly", "--check", "judge fix tests pass cleanly",
                                 "--next", "run the full suite next")
        self.assertEqual(rc, 0, out + err)

    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as f:
            return f.read()

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def sisi(self, *args, sid="s1", stdin=""):
        r = subprocess.run([sys.executable, os.path.join(REPO, "bin", "sisi")] + list(args), cwd=self.proj,
                           env=dict(self.env, SISI_SESSION_ID=sid), input=stdin, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def hook(self, cmd, sid="s1", **payload):
        return self.sisi(cmd, sid=sid, stdin=json.dumps({"session_id": sid, "cwd": self.proj, **payload}))

    def agent(self, prompt):
        rc, out, err = self.hook("watch", hook_event_name="PreToolUse", tool_name="Agent", tool_input={"model": "alpha", "prompt": prompt})
        self.assertEqual((rc, out), (0, ""), out + err)

    def state(self):
        return json.loads(self.read(self.tmp, "state", "core-sessions", "s1.json"))

    def outcomes(self):
        path = os.path.join(self.data, "outcomes.jsonl")
        return [json.loads(l) for l in self.read(path).splitlines() if l.strip()] if os.path.exists(path) else []

    def judge(self, *args):
        return self.sisi("judge", "alpha", *args)

    def plan(self):
        self.assertEqual(self.sisi("plan", "--record", self.write(os.path.join(self.tmp, "plan.md"), PLAN))[0], 0)

    def run_node(self):
        self.plan()
        self.assertEqual(self.sisi("pick", "--node", "a")[0], 0)
        self.agent("sisi node: a\nDo node a.")

    def run_chore(self):
        rc, brief, err = self.sisi("plan", "brief")
        self.assertEqual(rc, 0, brief + err)
        first = brief.splitlines()[0]
        cid = re.match(r"sisi chore: .+? ([0-9a-f]{8})\b", first).group(1)
        self.assertEqual(self.sisi("pick", "routine")[0], 0)
        self.agent("%s\nRun `sisi chore show %s` and do what it says." % (first, cid))
        return cid

    def test_1_drop_withdraws_an_undispatched_node_pick_with_no_outcome(self):
        self.plan()
        self.assertEqual(self.sisi("pick", "--node", "a")[0], 0)
        self.assertEqual(self.state()["picked"], ["alpha"])
        rc, out, err = self.judge("drop", "never started this pick", "--node", "a")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.outcomes(), [])
        st = self.state()
        self.assertEqual((st.get("picked"), st["pending"].get("alpha")), ([], []))
        self.assertIn("ready: a", self.sisi("plan")[1])
        self.assertEqual(self.sisi("pick", "--node", "a")[0], 0)  # the node can be picked anew

    def test_2_drop_of_a_plain_pick_and_of_a_started_node_job(self):
        self.assertEqual(self.sisi("pick", "routine")[0], 0)
        self.assertEqual(self.judge("drop", "check only pick never used")[0], 0)
        self.assertEqual(self.state().get("picked"), [])
        self.run_node()
        rc, out, err = self.judge("drop", "worker was never really started", "--node", "a")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual((self.outcomes(), self.state()["starts"]["alpha"]), ([], []))
        self.assertIn("ready: a", self.sisi("plan")[1])

    def test_3_drop_of_a_job_that_is_not_open_is_refused(self):
        for args in (("drop", "nothing was ever picked"), ("drop", "no such node pick", "--node", "a"),
                     ("drop", "no such chore job", "--chore", "deadbeef")):
            rc, out, _ = self.judge(*args)
            self.assertEqual(rc, 1, out)
            self.assertIn("Nothing was changed", out)
        self.plan()
        self.assertEqual(self.sisi("pick", "--node", "a")[0], 0)
        self.assertEqual(self.judge("drop", "first drop of the pick", "--node", "a")[0], 0)
        rc, out, _ = self.judge("drop", "second drop of the pick", "--node", "a")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.outcomes(), [])

    def test_4_a_second_judgement_of_a_chore_replaces_the_first(self):
        cid = self.run_chore()
        self.assertEqual(self.judge("good", "finished the chore cleanly", "--chore", cid)[0], 0)
        first = self.outcomes()
        self.assertEqual([o["verdict"] for o in first], ["good"])
        rc, out, err = self.judge("bad", "the result broke its own record check", "--chore", cid)
        self.assertEqual(rc, 0, out + err)
        now = self.outcomes()
        self.assertEqual([o["verdict"] for o in now], ["bad"])
        self.assertEqual((now[0].get("started"), now[0].get("minutes")), (first[0].get("started"), first[0].get("minutes")))
        self.assertEqual(self.judge("good", "after all it was fine", "--chore", cid)[0], 0)
        self.assertEqual([o["verdict"] for o in self.outcomes()], ["good"])

    def test_5_a_second_judgement_of_a_node_replaces_the_first_and_reopens_it(self):
        self.run_node()
        self.assertEqual(self.judge("good", "node a passed its check", "--node", "a")[0], 0)
        self.assertEqual(self.state()["plan"]["state"]["a"]["st"], "done")
        rc, out, err = self.judge("bad", "node a failed a later check", "--node", "a")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([o["verdict"] for o in self.outcomes()], ["bad"])
        self.assertEqual(self.state()["plan"]["state"]["a"]["st"], "failed")
        self.assertIn("ready: a", self.sisi("plan")[1])

    def test_6_a_correction_after_the_window_is_refused(self):
        cid = self.run_chore()
        self.assertEqual(self.judge("good", "finished the chore cleanly", "--chore", cid)[0], 0)
        path = os.path.join(self.data, "outcomes.jsonl")
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3 * 86400))
        self.write(path, "".join(json.dumps(dict(o, ts=old), sort_keys=True) + "\n" for o in self.outcomes()))
        before = self.read(path)
        rc, out, _ = self.judge("bad", "too late to correct this", "--chore", cid)
        self.assertEqual(rc, 1, out)
        self.assertIn("Nothing was changed", out)
        self.assertEqual(self.read(path), before)


if __name__ == "__main__":
    unittest.main()
