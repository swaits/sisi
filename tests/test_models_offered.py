"""`sisi pick` only returns models the running harness offers: the harness's raw model list is the source of truth,
the researched table is a hint. Black-box CLI tests in a temporary home and store."""
import glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, unittest
from datetime import datetime, timedelta

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = os.path.expanduser("~")
HEADER = "| worker | how to call it | use for | cost | good at, bad at | notes |\n|---|---|---|---|---|---|\n"
ALPHA = "| alpha | host subagent model `alpha` | routine | free | quick | |\n"
BETA = "| beta | host subagent model `beta` | routine | free | quick | |\n"
GAMMA = "| gamma | host subagent model `gamma` | routine | free | quick | |\n"
RAW = "alpha\nbeta\n"


def tree():
    """A fingerprint of the product tree, so a test that writes into it is caught."""
    out = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(REPO, "sisi", "*")) + glob.glob(os.path.join(REPO, "canon", "*"))):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out.update(p.encode() + f.read())
    return out.hexdigest()


class Offered(unittest.TestCase):
    def setUp(self):
        before = tree()
        self.addCleanup(lambda: self.assertEqual(tree(), before, "a test wrote into the product tree"))
        book = os.path.join(REAL_HOME, ".claude", "CLAUDE.md")
        mine = self.read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(self.read(book) if os.path.exists(book) else None, mine,
                                                 "a test wrote the person's own rules file"))
        self.tmp = support.scratch(self, "sisi-test-")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"enforce": False}}))
        self.env = dict(os.environ, HOME=self.tmp, SISI_DATA=self.data, SISI_STATE=os.path.join(self.tmp, "state"),
                        SISI_LIB=os.path.join(self.tmp, "lib"), CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "claude"))
        for name in ("SISI_SESSION_ID", "CLAUDE_ENV_FILE", "XDG_DATA_HOME", "XDG_STATE_HOME", "CODEX_HOME",
                     "CLAUDE_CODE_ENTRYPOINT"):
            self.env.pop(name, None)  # the harness is "unknown" unless a test sets it
        support.point_env_file(self)  # scratch file in the temp folder; the real one is guarded
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        subprocess.run(["git", "init", "-q"], cwd=self.proj, check=True, capture_output=True)

    def sisi(self, *args, stdin="", env=None):
        r = subprocess.run([sys.executable, os.path.join(REPO, "bin", "sisi")] + list(args), cwd=self.proj,
                           env=env or self.env, input=stdin, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def table(self, text):
        self.write(os.path.join(self.data, "models.md"), text)

    def offered_file(self, raw, harness="unknown", when=None):
        """A stored list as `sisi models offered` writes it: a dated header line, then the raw text."""
        when = when or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        os.makedirs(os.path.join(self.data, "offered"), exist_ok=True)
        self.write(os.path.join(self.data, "offered", harness + ".txt"), "listed %s by harness %s\n%s" % (when, harness, raw))

    def picked(self, out):
        m = re.search(r"^worker: (\S+)", out, re.M)
        return m.group(1) if m else None

    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as f:
            return f.read()

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_1_no_list_refuses_the_pick_with_one_line_naming_the_command(self):
        self.table(HEADER + ALPHA + BETA)
        rc, out, _ = self.sisi("pick", "routine")
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1, out)
        self.assertIn("sisi models offered", lines[0])

    def test_2_only_listed_workers_are_ever_picked(self):
        self.table(HEADER + GAMMA + ALPHA + BETA)  # gamma is first in the table's order and is not on the list
        self.offered_file(RAW)
        seen = set()
        for _ in range(30):
            rc, out, _ = self.sisi("pick", "routine")
            self.assertEqual(rc, 0, out)
            seen.add(self.picked(out))
        self.assertNotIn("gamma", seen)
        self.assertTrue(seen <= {"alpha", "beta"}, seen)

    def test_3_a_list_older_than_24_hours_refuses_the_pick(self):
        self.table(HEADER + ALPHA + BETA)
        old = (datetime.now() - timedelta(hours=25)).strftime("%Y-%m-%dT%H:%M:%S")
        self.offered_file(RAW, when=old)
        rc, out, _ = self.sisi("pick", "routine")
        self.assertEqual(rc, 1, out)
        self.assertIn("h old", out)

    def test_4_a_list_stored_for_unknown_does_not_serve_another_harness(self):
        self.table(HEADER + ALPHA + BETA)
        self.offered_file(RAW)  # stored for "unknown"
        env = dict(self.env, CLAUDE_CODE_ENTRYPOINT="x")
        rc, out, _ = self.sisi("pick", "routine", env=env)
        self.assertEqual(rc, 1, out)

    def test_5_a_record_naming_an_id_absent_from_the_list_changes_nothing(self):
        self.table(HEADER + ALPHA + BETA)
        rc, out, err = self.sisi("models", "offered", stdin=RAW)
        self.assertEqual(rc, 0, out + err)
        bad = self.write(os.path.join(self.tmp, "bad.md"), HEADER + "| ghost | `ghost run \"<brief>\"` | routine | free | quick | |\n")
        rc, out, err = self.sisi("models", "offered", "--record", bad)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("Nothing was changed", out + err)
        self.assertFalse(os.path.exists(os.path.join(self.data, "offered", "unknown.wheel.md")))

    def test_6_a_valid_record_makes_pick_print_the_wheel_rows_call(self):
        self.table(HEADER + ALPHA + BETA)
        self.sisi("models", "offered", stdin=RAW)
        cell = "`alpha run \"<brief>\"`"
        good = self.write(os.path.join(self.tmp, "good.md"), HEADER + "| alpha | %s | routine | free | quick | |\n" % cell)
        rc, out, err = self.sisi("models", "offered", "--record", good)
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(os.path.exists(os.path.join(self.data, "offered", "unknown.wheel.md")))
        rc, out, _ = self.sisi("pick", "routine")
        self.assertEqual(rc, 0, out)
        self.assertIn("how to call it: " + cell, out)

    def test_7_piped_list_prints_the_chore_line_with_an_id(self):
        self.table(HEADER + ALPHA)
        rc, out, err = self.sisi("models", "offered", stdin="list\n")
        self.assertEqual(rc, 0, out + err)
        self.assertRegex(out, r"sisi chore: models offered [0-9a-f]{8}")

    def test_8_a_provisional_row_for_a_new_offered_model_gets_picked(self):
        self.table(HEADER + ALPHA + BETA)
        self.offered_file("alpha\nsubq/subq-savant-latest\n")
        cell = "`opencode run -m subq/subq-savant-latest \"<brief>\"`"
        rec = self.write(os.path.join(self.tmp, "rec.md"), HEADER + ALPHA +
                         "| subq/subq-savant-latest | %s | routine | free trial | fast | new: listed by the harness, not yet researched |\n" % cell)
        rc, out, err = self.sisi("models", "offered", "--record", rec)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("sisi models research", out + err)
        seen = set()
        for _ in range(30):
            rc, out, _ = self.sisi("pick", "routine")
            self.assertEqual(rc, 0, out)
            seen.add(self.picked(out))
        self.assertIn("subq/subq-savant-latest", seen)

    def test_9_provider_prefix_slash_and_comma_boundaries_accepted_while_suffix_slash_rejected(self):
        self.sisi("models", "offered", stdin="opencode-go/deepseek-v4.1-flash\ngemini-2.5/extra\n")
        good = self.write(os.path.join(self.tmp, "good.md"), HEADER +
                          "| deepseek-v4.1-flash | `delegate_task model=opencode-go/deepseek-v4.1-flash, fast` | routine | free | fast | |\n")
        rc, out, err = self.sisi("models", "offered", "--record", good)
        self.assertEqual(rc, 0, out + err)
        bad = self.write(os.path.join(self.tmp, "bad.md"), HEADER +
                         "| gemini-2.5 | `delegate_task model=gemini-2.5` | routine | free | fast | |\n")
        rc, out, err = self.sisi("models", "offered", "--record", bad)
        self.assertEqual(rc, 1, out + err)

    def test_10_models_offered_chore_allowed_with_default_subagent_while_research_chore_requires_pick(self):
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": {"enforce": True}}))
        self.table(HEADER + ALPHA)
        e = dict(self.env, SISI_SESSION_ID="s1")
        self.sisi("tick", stdin=json.dumps({"session_id": "s1", "cwd": self.proj}), env=e)
        self.sisi("prompt", stdin=json.dumps({"session_id": "s1", "cwd": self.proj, "prompt": "go"}), env=e)
        self.sisi("done", "--goal", "ship the change cleanly", "--check", "unit tests pass cleanly", "--next", "merge to main", env=e)
        rc, out, _ = self.sisi("models", "offered", stdin="gamma\n", env=e)
        self.assertEqual(rc, 0, out)
        chore_line = out.splitlines()[0]
        rc_p, out_p, _ = self.sisi("pick", "routine", env=e)
        self.assertEqual(rc_p, 1, out_p)
        self.assertIn("hand the printed `models offered` chore to any model the host offers", out_p)
        _, out_w, _ = self.sisi("watch", stdin=json.dumps({
            "session_id": "s1", "cwd": self.proj, "hook_event_name": "PreToolUse",
            "tool_name": "Agent", "tool_input": {"prompt": chore_line + "\nRun `sisi chore show`"},
        }), env=e)
        self.assertEqual(out_w.strip(), "", out_w)
        rc_r, out_r, _ = self.sisi("models", "research", env=e)
        self.assertEqual(rc_r, 0, out_r)
        res_line = out_r.splitlines()[0]
        _, out_w2, _ = self.sisi("watch", stdin=json.dumps({
            "session_id": "s1", "cwd": self.proj, "hook_event_name": "PreToolUse",
            "tool_name": "Agent", "tool_input": {"prompt": res_line + "\nRun `sisi chore show`"},
        }), env=e)
        self.assertEqual(json.loads(out_w2)["hookSpecificOutput"]["permissionDecision"], "deny", out_w2)

    def effort(self, raw, cell, expect):
        """Pick the one worker `example` with this call cell against this raw list; the effort line shows only when `expect`."""
        self.table(HEADER + "| example | %s | routine | free | quick | |\n" % cell)
        self.offered_file(raw)
        rc, out, _ = self.sisi("pick", "routine")
        self.assertEqual(rc, 0, out)
        want = 'delegate_task target.options.reasoningEffort = "persistent"'
        self.assertEqual(want in out, expect, out)
        if expect:
            self.assertEqual(out.count("reasoningEffort"), 1, out)

    def test_11_persistent_reasoning_effort_is_told_only_for_the_advertising_provider_and_model(self):
        opt = [{"id": "reasoningEffort", "values": ["medium", "persistent"]}]
        prov = lambda pid, mid, o=opt, run=True: {"providerInstanceId": pid, "canRunChildTask": run, "models": [{"id": mid, "options": o}]}
        cell, cell2 = "`delegate_task provider codex, model example`", "`delegate_task providerInstanceId=codex model=example`"
        for raw in (json.dumps({"providers": [prov("codex", "example")]}), json.dumps([prov("codex", "example")])):
            self.effort(raw, cell, True)  # both shapes
            self.effort(raw, cell2, True)
            self.effort(raw, 'delegate_task {"target":{"providerInstanceId":"codex","model":"example"}}', True)
            self.effort(raw, 'delegate_task provider "codex", model "example"', True)
            self.effort(raw, cell2 + " target.options.reasoningEffort=low", False)
        self.effort(json.dumps([prov("other", "example"), prov("codex", "example", [])]), cell, False)  # same id, wrong provider
        self.effort(json.dumps([prov("codex", "example", [{"id": "reasoningEffort", "values": ["medium"]}])]), cell, False)
        self.effort(json.dumps([prov("codex", "example", run=False)]), cell, False)  # cannot run a child
        for raw in ("example\n", '{"providers": 3, "m": "example"}', '[null, 5, {"models": "x"}, {"providerInstanceId": "codex", "canRunChildTask": true, "models": [7, {"id": "example", "options": 4}]}]'):
            self.effort(raw, cell, False)  # malformed: no crash, no line
        self.effort(json.dumps([prov("codex", "example")]), "`alpha run \"<brief>\"`", False)  # a cell naming no provider or model
        self.effort(json.dumps([prov("codex", "example")]), "other provider codex model example", False)
        self.effort("[" * 3000 + '"example"' + "]" * 3000, cell, False)


if __name__ == "__main__":
    unittest.main()
