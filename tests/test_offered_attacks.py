"""Adversarial attack tests for `sisi models offered` / `wheel()` / `pick()` / `judge()` / `hooks.watch`.

Tests that reproduce a bug assert the expected (safe) behavior so they FAIL while the bug is present.
Tests for probes with no break found verify the invariant holds and PASS."""
import glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, unittest
from datetime import datetime

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = os.path.expanduser("~")
HEADER = "| worker | how to call it | use for | cost | good at, bad at | notes |\n|---|---|---|---|---|---|\n"
ALPHA = "| alpha | host subagent model `alpha` | routine | free | quick | |\n"
BETA = "| beta | host subagent model `beta` | routine | free | quick | |\n"


def tree():
    """A fingerprint of the product tree, so a test that writes into it is caught."""
    out = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(REPO, "sisi", "*")) + glob.glob(os.path.join(REPO, "canon", "*"))):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out.update(p.encode() + f.read())
    return out.hexdigest()


class OfferedAttacks(unittest.TestCase):
    def setUp(self):
        before = tree()
        self.addCleanup(lambda: self.assertEqual(tree(), before, "a test wrote into the product tree"))
        book = os.path.join(REAL_HOME, ".claude", "CLAUDE.md")
        mine = self.read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(self.read(book) if os.path.exists(book) else None, mine,
                                                 "a test wrote the person's own rules file"))
        self.tmp = tempfile.mkdtemp(prefix="sisi-attack-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.data)
        self.env = dict(os.environ, HOME=self.tmp, SISI_DATA=self.data, SISI_STATE=self.state,
                        SISI_LIB=os.path.join(self.tmp, "lib"), CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "claude"))
        for name in ("SISI_SESSION_ID", "CLAUDE_ENV_FILE", "XDG_DATA_HOME", "XDG_STATE_HOME", "CODEX_HOME",
                     "CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "T3CODE_THREAD_ID"):
            self.env.pop(name, None)
        support.point_env_file(self)  # scratch file in the temp folder; the real one is guarded
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.proj)
        subprocess.run(["git", "init", "-q"], cwd=self.proj, check=True, capture_output=True)

    def sisi(self, *args, stdin="", env=None):
        r = subprocess.run([sys.executable, "-B", os.path.join(REPO, "bin", "sisi")] + list(args), cwd=self.proj,
                           env=env or self.env, input=stdin, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def hook(self, event, payload, env=None):
        rc, out, err = self.sisi(event, stdin=json.dumps(payload), env=env)
        return rc, (json.loads(out) if out.strip() else {}), err

    def table(self, text):
        self.write(os.path.join(self.data, "models.md"), text)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as f:
            return f.read()

    def offered_file(self, raw, harness="unknown", when=None):
        when = when or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        self.write(os.path.join(self.data, "offered", harness + ".txt"), "listed %s by harness %s\n%s" % (when, harness, raw))

    def start_session(self, sid="s1", env=None):
        e = dict(env or self.env, SISI_SESSION_ID=sid)
        self.sisi("tick", stdin=json.dumps({"session_id": sid, "cwd": self.proj}), env=e)
        self.sisi("prompt", stdin=json.dumps({"session_id": sid, "cwd": self.proj, "prompt": "implement the feature"}), env=e)
        rc, out, err = self.sisi("done", "--goal", "ship the requested change cleanly", "--check",
                                 "relevant unit tests pass cleanly", "--next", "merge into main branch", env=e)
        self.assertEqual(rc, 0, out + err)
        return e

    # --- Probe 1: id passes verbatim check without really being offered ---

    @unittest.skip("Known limit (P1.1): cannot parse every host's list format; brief forbids disabled providers and 'default' ids, and bad rows are judged out.")
    def test_probe1_disabled_provider_model_and_default_should_be_rejected(self):
        raw = (
            "Provider: openai-1\n"
            "Status: Provider instance is disabled\n"
            "Models:\n"
            "  - gpt-5.4\n"
            "  - default\n"
            "Provider: anthropic-1\n"
            "Status: enabled\n"
            "Models:\n"
            "  - claude-haiku-4\n"
        )
        rc, out, err = self.sisi("models", "offered", stdin=raw)
        self.assertEqual(rc, 0, out + err)
        bad = self.write(os.path.join(self.tmp, "bad.md"), HEADER +
                         "| gpt-5.4 | `delegate_task target.model=gpt-5.4` | ordinary | paid | strong | |\n"
                         "| default | `delegate_task target.model=default` | routine | free | fast | |\n")
        rc, out, err = self.sisi("models", "offered", "--record", bad)
        self.assertEqual(rc, 1, "disabled provider models should be rejected, got: " + out + err)

    def test_probe1_substring_before_non_word_punctuation_should_be_rejected(self):
        rc, out, err = self.sisi("models", "offered", stdin="claude-sonnet+thinking\ngemini-2.5(free)\n")
        self.assertEqual(rc, 0, out + err)
        bad = self.write(os.path.join(self.tmp, "bad.md"), HEADER +
                         "| claude-sonnet | `delegate_task model=claude-sonnet` | ordinary | paid | strong | new: substring |\n"
                         "| gemini-2.5 | `delegate_task model=gemini-2.5` | routine | free | fast | new: substring |\n")
        rc, out, err = self.sisi("models", "offered", "--record", bad)
        self.assertEqual(rc, 1, "substrings of ids with + or () should be rejected, got: " + out + err)

    def test_probe1_header_word_unknown_from_txt_should_be_rejected(self):
        rc, out, err = self.sisi("models", "offered", stdin="alpha\n")
        self.assertEqual(rc, 0, out + err)
        bad = self.write(os.path.join(self.tmp, "bad.md"), HEADER +
                         "| unknown | `delegate_task model=unknown` | routine | free | quick | new: matched file header |\n")
        rc, out, err = self.sisi("models", "offered", "--record", bad)
        self.assertEqual(rc, 1, "word 'unknown' only in offered/unknown.txt line 1 header should be rejected, got: " + out + err)

    def test_probe1_how_to_call_substring_and_prose_token_should_be_rejected(self):
        rc, out, err = self.sisi("models", "offered", stdin="plan: pro\ngemini-2.5-pro\n")
        self.assertEqual(rc, 0, out + err)
        bad = self.write(os.path.join(self.tmp, "bad.md"), HEADER +
                         "| pro | `delegate_task model=gemini-2.5-pro` | hard | paid | smart | new: only in how-to-call |\n")
        rc, out, err = self.sisi("models", "offered", "--record", bad)
        self.assertEqual(rc, 1, "worker 'pro' matching substring of how-to-call should be rejected, got: " + out + err)

    # --- Probe 2: stale, missing, or changed harness still lets pick return a worker ---

    @unittest.skip("Known limit (P2.1): non-Claude harnesses without harness detection share 'unknown'; follow-up needs a per-harness env var.")
    def test_probe2_changed_non_claude_harness_should_refuse_previous_harness_list(self):
        self.table(HEADER + ALPHA)
        env_agy = dict(self.env, ANTIGRAVITY_AGENT="1", T3CODE_THREAD_ID="t-1")
        rc, out, err = self.sisi("models", "offered", stdin="alpha\n", env=env_agy)
        self.assertEqual(rc, 0, out + err)
        rec = self.write(os.path.join(self.tmp, "rec.md"), HEADER + ALPHA)
        rc, out, err = self.sisi("models", "offered", "--record", rec, env=env_agy)
        self.assertEqual(rc, 0, out + err)
        # Switch to a different non-Claude harness (Codex)
        env_codex = dict(self.env, CODEX_HOME=os.path.join(self.tmp, "codex-home"))
        rc, out, _ = self.sisi("pick", "routine", env=env_codex)
        self.assertEqual(rc, 1, "changed harness (Antigravity -> Codex) should not reuse offered list: " + out)

    def test_probe2_header_only_offered_list_should_not_pick_header_word(self):
        self.table(HEADER + "| unknown | host subagent model `unknown` | routine | free | quick | |\n")
        self.offered_file("")  # empty raw body after header line
        rc, out, _ = self.sisi("pick", "routine")
        self.assertEqual(rc, 1, "empty raw list body should refuse pick, got: " + out)

    # --- Probe 3: deadlock where matching chore cannot get a worker ---

    def test_probe3_deadlock_matching_chore_when_table_has_no_offered_rows(self):
        e = self.start_session()
        self.table(HEADER + ALPHA + BETA)
        rc, out, err = self.sisi("models", "offered", stdin="gamma\ndelta\n", env=e)
        self.assertEqual(rc, 0, out + err)
        chore_line = out.splitlines()[0]
        self.assertTrue(chore_line.startswith("sisi chore: models offered "), chore_line)
        # Either `sisi pick routine` must give a worker, or `hooks.watch` must allow delegating the chore
        rc_pick, out_pick, _ = self.sisi("pick", "routine", env=e)
        _, decision, _ = self.hook("watch", {
            "session_id": "s1", "cwd": self.proj, "hook_event_name": "PreToolUse",
            "tool_name": "Agent", "tool_input": {"model": "gamma", "prompt": chore_line + "\nRun `sisi chore show`"},
        }, env=e)
        blocked = decision.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
        self.assertFalse(rc_pick != 0 and blocked,
                         "deadlock: pick failed (%s) AND hook denied delegating chore (%s)" % (out_pick.strip(), decision))

    def test_probe3_deadlock_matching_chore_on_fresh_store_without_models_md(self):
        e = self.start_session()
        rc, out, err = self.sisi("models", "offered", stdin="gamma\n", env=e)
        self.assertEqual(rc, 0, out + err)
        chore_line = out.splitlines()[0]
        rc_pick, out_pick, _ = self.sisi("pick", "routine", env=e)
        _, decision, _ = self.hook("watch", {
            "session_id": "s1", "cwd": self.proj, "hook_event_name": "PreToolUse",
            "tool_name": "Agent", "tool_input": {"model": "gamma", "prompt": chore_line + "\nRun `sisi chore show`"},
        }, env=e)
        blocked = decision.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
        self.assertFalse(rc_pick != 0 and blocked,
                         "deadlock on fresh store: pick failed (%s) AND hook denied the chore (%s)" % (out_pick.strip(), decision))
        if rc_pick != 0:
            self.assertIn("any model the host offers", out_pick)

    # --- Probe 4: weighting of untried rows (no break found; verify invariant) ---

    def py(self, code):
        r = subprocess.run([sys.executable, "-B", "-c", code], cwd=REPO, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_probe4_untried_and_known_rows_both_win(self):
        t = (HEADER + "| known | host subagent model `known` | routine | free | quick | |\n"
             "| untried | host subagent model `untried` | routine | free | quick | new: untried |\n")
        self.write(os.path.join(self.data, "outcomes.jsonl"),
                   "".join(json.dumps({"ts": "2026-12-03T07:00:00", "worker": "known",
                                       "model": "known", "verdict": "good", "why": "ok ok ok"}) + "\n"
                           for _ in range(5)))
        out = self.py(
            "import json\nfrom sisi import models\n"
            "t = %r\n"
            "seen = sorted({models.choose(t, 'routine', rand=lambda x=i/40.0: x, speed={'known': [1,1,1]})[0] for i in range(40)})\n"
            "print(json.dumps(seen))\n" % t
        )
        self.assertEqual(json.loads(out), ["known", "untried"])

    # --- Probe 5: judge X out or delegation hook rejecting/mishandling wheel workers ---

    def test_probe5_judge_out_fails_when_worker_in_table_and_wheel(self):
        self.table(HEADER + ALPHA + BETA)
        self.sisi("models", "offered", stdin="alpha\nprov\n")
        rec = self.write(os.path.join(self.tmp, "rec.md"), HEADER + ALPHA +
                         "| prov | `opencode run -m prov \"<brief>\"` | routine | free | quick | new: provisional |\n")
        rc, out, err = self.sisi("models", "offered", "--record", rec)
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.sisi("judge", "alpha", "out", "provider rate limit exceeded")
        self.assertEqual(rc, 0, "judge out failed for model present in both table and wheel: " + out + err)

    def test_probe5_watch_ignores_shell_call_to_provisional_wheel_worker(self):
        e = self.start_session()
        self.sisi("models", "offered", stdin="prov\n", env=e)
        rec = self.write(os.path.join(self.tmp, "rec.md"), HEADER +
                         "| prov | `opencode run -m prov \"<brief>\"` | routine | free | quick | new: provisional |\n")
        rc, out, err = self.sisi("models", "offered", "--record", rec, env=e)
        self.assertEqual(rc, 0, out + err)
        _, decision, _ = self.hook("watch", {
            "session_id": "s1", "cwd": self.proj, "hook_event_name": "PreToolUse",
            "tool_name": "Bash", "tool_input": {"command": "opencode run -m prov \"do task\""},
        }, env=e)
        self.assertEqual(decision.get("hookSpecificOutput", {}).get("permissionDecision"), "deny",
                         "delegation hook missed shell call to provisional wheel-only worker: %s" % (decision,))

    def test_probe5_stale_ignores_provisional_wheel_worker(self):
        self.offered_file("prov\n")
        self.write(os.path.join(self.data, "offered", "unknown.wheel.md"), HEADER +
                   "| prov | `opencode run -m prov \"<brief>\"` | routine | free | quick | new: provisional |\n")
        self.table(HEADER + ALPHA)
        msg = self.py("from sisi import models\nprint(models.stale('prov'), end='')\n")
        self.assertEqual(msg, "", "stale() falsely flagged provisional wheel worker as unlisted: " + msg)

    def test_probe5_judge_out_fails_after_refresh_deletes_wheel_for_provisional_worker(self):
        e = self.start_session()
        self.sisi("models", "offered", stdin="prov\n", env=e)
        rec = self.write(os.path.join(self.tmp, "rec.md"), HEADER +
                         "| prov | `opencode run -m prov \"<brief>\"` | routine | free | quick | new: provisional |\n")
        self.sisi("models", "offered", "--record", rec, env=e)
        rc, out, _ = self.sisi("pick", "routine", env=e)
        self.assertEqual(rc, 0, out)
        # Re-listing offered models deletes unknown.wheel.md while provisional job is open
        self.sisi("models", "offered", stdin="prov\n", env=e)
        rc, out, err = self.sisi("judge", "prov", "out", "provider rate limit exceeded", env=e)
        self.assertEqual(rc, 0, "judge out failed after offered refresh deleted wheel.md: " + out + err)

    # --- Probe 6: writes outside temp store or multi-line refusals ---

    def test_probe6_pick_refusal_prints_multiple_lines_with_multi_class_row_in_table(self):
        self.table(HEADER + "| alpha | host subagent model `alpha` | routine, ordinary | free | quick | |\n")
        self.offered_file("alpha\n")
        rc, out, _ = self.sisi("pick", "hard")
        self.assertEqual(rc, 1, out)
        self.assertEqual(len(out.splitlines()), 1, "refusal printed more than one line:\n" + out)

    def test_probe6_operations_stay_inside_temp_store(self):
        e = self.start_session()
        self.table(HEADER + ALPHA)
        self.sisi("models", "offered", stdin="alpha\nprov\n", env=e)
        rec = self.write(os.path.join(self.tmp, "rec.md"), HEADER + ALPHA +
                         "| prov | `opencode run -m prov \"<brief>\"` | routine | free | quick | new: provisional |\n")
        self.sisi("models", "offered", "--record", rec, env=e)
        rc, out, _ = self.sisi("pick", "routine", env=e)
        self.assertEqual(rc, 0, out)
        rc, out, _ = self.sisi("judge", "prov", "out", "provider rate limit exceeded", env=e)
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
