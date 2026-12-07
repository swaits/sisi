"""deny_shell in config.json: a shell command matching a [regex, message] pair is denied by the PreToolUse hook (a reminder when enforce is false).
Temp store and temp home through in_process; the person's own rules file is guarded by Core.setUp."""
import json, os, sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)


class ShellDeny(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, write, read, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.write, test_core.Core.read, test_core.Core.in_process)
    PREFIXED = ["^(?!prlimit --core=1:1 -- )(make|cargo)\\b", "build under prlimit"]

    def config(self, **core):
        os.makedirs(self.data, exist_ok=True)
        self.write(os.path.join(self.data, "config.json"), json.dumps({"core": core}))

    def call(self, command, subagent=False, tool="Bash"):
        """The hook's decision for a shell call: ("deny", reason), ("note", text) or None."""
        from sisi import hooks
        fields = {"session_id": "s1", "cwd": self.proj, "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}}
        subagent and fields.update(agent_id="a1")
        rc, out = self.in_process(hooks.watch, hooks.normalize(fields))
        self.assertEqual(rc, 0)
        if not out:
            return None
        doc = json.loads(out)["hookSpecificOutput"]
        return ("deny", doc["permissionDecisionReason"]) if doc.get("permissionDecision") == "deny" else ("note", doc["additionalContext"])

    def test_the_default_denies_a_broad_kill_and_a_push_piped_into_a_filter(self):
        for command in ("pkill -f opencode", "killall node", "cd x && pkill  -f foo", "git push origin main | tail", "git push --force origin main 2>&1 | tail -3"):
            kind, why = self.call(command)
            self.assertEqual(kind, "deny", command)
            self.assertTrue(why.startswith("sisi: ") and why.endswith("(deny_shell in config.json)"), why)
        self.assertIn("exact PID", self.call("pkill -f x")[1])
        self.assertIn("own exit code", self.call("git push | tail")[1])

    def test_ordinary_commands_pass(self):
        for command in ("kill 123", "pkill -x opencode", "git push origin main && echo ok", "git push origin main || echo failed", "git push && git log | tail", "git push origin main; git log | tail", "ls | tail"):
            self.assertIsNone(self.call(command), command)

    def test_a_worker_is_held_to_it_too(self):
        self.assertEqual(self.call("pkill -f opencode", subagent=True)[0], "deny")
        self.assertIsNone(self.call("kill 123", subagent=True))

    def test_only_shell_calls_are_checked(self):
        self.assertIsNone(self.call("pkill -f x", tool="Read"))

    def test_sisi_own_commands_are_free(self):
        self.assertIsNone(self.call('sisi retro --improve "never pkill -f a worker"'))

    def test_a_users_list_replaces_the_default(self):
        self.config(deny_shell=[self.PREFIXED])
        self.assertEqual(self.call("make test")[0], "deny")
        self.assertIn("build under prlimit", self.call("cargo build")[1])
        self.assertIsNone(self.call("prlimit --core=1:1 -- make test"))
        self.assertIsNone(self.call("pkill -f opencode"))  # the default is replaced, not added to

    def test_a_bad_pattern_or_pair_is_skipped_and_the_next_one_still_applies(self):
        self.config(deny_shell=[["([unclosed", "x"], "not a pair", [5, "x"], ["only a regex"], ["^make\\b", "no make"]])
        self.assertEqual(self.call("make")[0], "deny")
        self.assertIsNone(self.call("ls"))
        self.config(deny_shell="not a list")
        self.assertIsNone(self.call("pkill -f x"))

    def test_with_enforce_off_it_is_a_reminder_not_a_denial(self):
        self.config(enforce=False)
        kind, text = self.call("pkill -f opencode")
        self.assertEqual(kind, "note")
        self.assertIn("exact PID", text)


if __name__ == "__main__":
    unittest.main()
