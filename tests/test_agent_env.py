"""`sisi install` fills in Claude's missing subagent limit (env.CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS) beside its hooks:
a person's own value stays, a second install changes nothing, and uninstall takes out only a setting sisi put in
that still holds sisi's value. Temporary home and store; Core.setUp proves ~/.claude/CLAUDE.md unchanged."""
import json, os, shutil, unittest
from unittest import mock
try:  # the module, not its class: its tests must not run twice
    from tests import test_core
except ImportError:
    import test_core

KEY = "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"


class AgentEnv(unittest.TestCase):
    ENFORCE = False
    setUp, project, sisi, read, write, harness, mkdir = (test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi,
                                                         test_core.Core.read, test_core.Core.write, test_core.Core.harness, test_core.Core.mkdir)

    def settings(self, doc):
        """Put `doc` (None: no file) where Claude keeps its settings; returns the file's path."""
        shutil.rmtree(os.path.join(self.tmp, "home"), ignore_errors=True)
        home = self.harness(".claude")
        self.path = os.path.join(home, ".claude", "settings.json")
        doc is None or self.write(self.path, json.dumps(doc, indent=2) + "\n")
        return self.path

    def run_sisi(self, *args):
        self.assertEqual(self.sisi(*args)[0], 0)
        return self.read(self.path) if os.path.exists(self.path) else None

    def undone(self, text, doc):
        """The file after uninstall; an empty hooks object it leaves behind (as it always did) is not a difference."""
        return text if not text or doc and "hooks" in doc else json.dumps({k: v for k, v in json.loads(text).items() if v != {} or k != "hooks"}, indent=2) + "\n"

    def test_a_missing_limit_is_added_once_and_uninstall_restores_the_file_exactly(self):
        for doc in ({"model": "x", "env": {"OTHER": "1"}, "hooks": {"Notification": [{"hooks": [{"command": "foreign"}]}]}},
                    {"model": "x"}, {"env": {}}, {"env": {"OTHER": "1"}, "model": "x"}, None):
            path = self.settings(doc)
            before = self.read(path) if doc is not None else None
            first = self.run_sisi("install")
            self.assertEqual(json.loads(first)["env"][KEY], "128")
            self.assertEqual(self.run_sisi("install"), first, "a second install changes nothing")
            self.assertEqual(self.undone(self.run_sisi("uninstall"), doc), before, doc)

    def test_the_persons_own_value_stays_through_install_and_uninstall(self):
        for value in ("64", "128", "0"):
            path = self.settings({"env": {KEY: value}})
            before = self.read(path)
            self.assertEqual(json.loads(self.run_sisi("install"))["env"][KEY], value)
            self.assertEqual(self.undone(self.run_sisi("uninstall"), {"env": 1}), before, value)

    def test_a_value_changed_after_install_is_not_taken_out(self):
        path = self.settings({"model": "x"})
        self.run_sisi("install")
        edited = json.loads(self.read(path))
        edited["env"][KEY] = "200"
        self.write(path, json.dumps(edited, indent=2) + "\n")
        self.run_sisi("install")
        self.assertEqual(json.loads(self.read(path))["env"][KEY], "200")
        self.run_sisi("uninstall")
        self.assertEqual(json.loads(self.undone(self.read(path), {})), {"model": "x", "env": {KEY: "200"}})
        edited["env"][KEY] = "128"  # the person typing sisi's value later is theirs, not sisi's
        self.write(path, json.dumps(edited, indent=2) + "\n")
        self.run_sisi("uninstall")
        self.assertEqual(json.loads(self.read(path))["env"], {KEY: "128"})

    def test_failed_uninstall_can_be_retried(self):
        path = self.settings({"model": "x"})
        before = self.run_sisi("install")
        os.chmod(path, 0o400)
        self.assertNotEqual(self.sisi("uninstall")[0], 0)
        self.assertEqual(self.read(path), before)
        os.chmod(path, 0o600)
        self.assertNotIn("env", json.loads(self.run_sisi("uninstall")))

    def test_unwritable_state_leaves_settings_intact_in_both_directions(self):
        from sisi import install, store
        path = self.settings({"model": "x"})
        state, write = self.env["SISI_STATE"], store.write
        def readonly(p, text):
            if os.path.dirname(p) == state:
                raise PermissionError("unwritable state")
            write(p, text)
        with mock.patch.object(store, "DATA", self.data), mock.patch.object(store, "STATE", state):
            for wanted in ([("Start", {"hooks": []})], []):
                if not wanted:
                    self.run_sisi("install")
                before = self.read(path)
                with mock.patch.object(store, "write", readonly):
                    self.assertRaises(OSError, install._sync, path, wanted, {KEY: "128"})
                self.assertEqual(self.read(path), before)

    def test_a_concurrent_settings_change_survives(self):
        from sisi import install, store
        path = self.settings({"env": {"EDITOR": "a"}})
        load = install._load
        edited = '{"env": {"EDITOR": "b"}}'
        def concurrent(p):
            initial = load(p)
            self.write(p, edited)
            return initial
        with mock.patch.object(store, "DATA", self.data), mock.patch.object(store, "STATE", self.env["SISI_STATE"]), mock.patch.object(install, "_load", concurrent):
            self.assertRaises((ValueError, OSError), install._sync, path, [("Start", {})], {KEY: "128"})
        self.assertEqual(self.read(path), edited)

    def test_an_env_that_is_not_an_object_is_left_alone_and_the_hooks_are_still_wired(self):
        for bad in ([], None, "x"):
            path = self.settings({"env": bad})
            self.assertEqual(json.loads(self.run_sisi("install"))["env"], bad)
            self.assertIn("hooks", json.loads(self.read(path)))
            self.run_sisi("uninstall")
            self.assertEqual(json.loads(self.undone(self.read(path), {})), {"env": bad})

    def test_nothing_is_written_to_the_homes_but_the_settings_file_and_its_backup(self):
        home = os.path.dirname(os.path.dirname(self.settings({"model": "x"})))
        self.run_sisi("install")
        names = sorted(os.listdir(os.path.join(home, ".claude")))
        self.assertEqual(names, ["CLAUDE.md", "settings.json", "settings.json.before-sisi"])
        self.assertNotIn(KEY, self.read(home, ".claude", "settings.json.before-sisi"))


if __name__ == "__main__":
    unittest.main()
