"""`sisi fault --started|--blocked|--fixed N` finds fault N by its id from any folder. Black-box CLI tests in a temporary home and store."""
import json, os, sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)


class FaultLookup(unittest.TestCase):
    ENFORCE = False
    setUp, project, sisi, hook, read, write = (test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook,
                                              test_core.Core.read, test_core.Core.write)

    def folder(self, name):
        """A plain folder outside every repository, like a scratch folder an agent's shell runs in."""
        path = os.path.join(self.tmp, "scratch", name)
        os.makedirs(path)
        return path

    def lists(self):
        """{project key: the fault list kept under it}"""
        folder = os.path.join(self.tmp, "state", "core-faults")
        return {n[:-5]: json.loads(self.read(folder, n)) for n in sorted(os.listdir(folder))} if os.path.isdir(folder) else {}

    def opened(self, text, cwd=None):
        """The key of the project whose fault was just opened"""
        rc, out, _ = self.sisi("fault", text, cwd=cwd)
        self.assertEqual((rc, out.split()[0]), (0, "#1"), out)
        return next(k for k, d in self.lists().items() if any(f["text"] == text for f in d["items"]))

    def test_a_fault_is_found_by_its_id_from_an_unrelated_folder(self):
        alpha = self.opened("The build folder grows on every run and is never cleaned")
        far = self.folder("fmt")                                                  # no repository, no faults, no session of its own
        for flag, note in (("--started", "Removing the build folder once its piece merges"),
                           ("--blocked", "Waiting for the owner to say what may go"),
                           ("--fixed", "Removed the build folder and the hook now cleans it")):
            rc, out, _ = self.sisi("fault", flag, "1", note, cwd=far)
            self.assertEqual(rc, 0, out)
            self.assertIn("#1 [%s, " % flag[2:], out)
            self.assertIn(note, out)
            self.assertIn("sisi: #1 is in the project at %s, not this folder." % self.proj, out)  # it says which project's fault it changed
            (key,) = self.lists()
            self.assertEqual(key, alpha)                                         # the scratch folder never got a list of its own
        self.assertEqual(self.lists()[alpha]["items"], [])

    def test_when_several_projects_hold_the_id_nothing_changes_and_each_is_named_with_its_cd(self):
        alpha, beta = self.opened("The alpha build drops rows with empty names"), self.opened("The beta build drops rows with empty names", cwd=self.project("beta"))
        far = self.folder("scratch")
        before = self.lists()
        rc, out, _ = self.sisi("fault", "--started", "1", "Fixing the export in the one project I mean", cwd=far)
        self.assertEqual(rc, 1, out)
        self.assertIn("sisi fault: #1 is in 2 projects and this folder is none of them, so nothing changed.", out)
        self.assertIn("\n  cd %s   #1 [open, " % self.proj, out)                 # the exact cd, and the fault it reaches
        self.assertIn("\n  cd %s   #1 [open, " % os.path.join(self.tmp, "beta"), out)
        self.assertIn("The alpha build drops rows", out)
        self.assertIn("The beta build drops rows", out)
        self.assertEqual(self.lists(), before)                                   # nothing changed anywhere
        rc, out, _ = self.sisi("fault", "--started", "9", "Fixing a fault that was never written down", cwd=far)
        self.assertEqual(rc, 1, out)
        self.assertIn("sisi fault: #9 not found here or in any other project sisi keeps faults for; usage:", out)
        self.assertEqual(self.lists(), before)
        rc, out, _ = self.sisi("fault", "--started", "1", "Fixing the alpha export now for real", cwd=self.proj)  # its own #1, as before
        self.assertEqual(rc, 0, out)
        self.assertNotIn("not this folder", out)
        self.assertEqual([d["items"][0]["state"] for d in self.lists().values()], ["started", "open"])

    def test_the_project_the_hook_used_for_this_session_is_the_one_changed(self):
        alpha = self.opened("The alpha build drops rows with empty names")
        self.opened("The beta build drops rows with empty names", cwd=self.project("beta"))
        far = self.folder("scratch")
        self.assertEqual(self.hook("tick", sid="s1")[0], 0)                       # this session began in alpha
        self.assertIn("#1 [open, ", self.hook("prompt", sid="s1", prompt="fix the fault the hook lists")[1])
        rc, out, _ = self.sisi("fault", "--started", "1", "Fixing the fault the hook just showed me", cwd=far, sid="s1")
        self.assertEqual(rc, 0, out)
        self.assertIn("#1 [started, ", out.splitlines()[0])                      # the first line is the fault, wherever it was
        self.assertIn("The alpha build drops rows with empty names", out)
        self.assertIn("is in the project at %s, not this folder." % self.proj, out)
        self.assertEqual([d["items"][0]["state"] for d in self.lists().values()], ["started", "open"])
        self.assertEqual(alpha, next(k for k, d in self.lists().items() if d["items"][0]["state"] == "started"))

    def test_a_list_that_has_not_recorded_its_folder_is_named_by_its_key_until_its_next_change(self):
        alpha = self.opened("The alpha build drops rows with empty names")       # written by this sisi: it records its folder
        self.assertEqual(self.lists()[alpha]["root"], self.proj)
        path = os.path.join(self.tmp, "state", "core-faults", alpha + ".json")
        legacy = self.lists()[alpha]
        del legacy["root"]                                                        # as every list written before folders were recorded
        self.write(path, json.dumps(legacy))
        beta = self.project("beta")
        self.opened("The beta build drops rows with empty names", cwd=beta)
        rc, out, _ = self.sisi("fault", "--started", "1", "Fixing the export in the one project I mean", cwd=self.folder("scratch"))
        self.assertEqual(rc, 1, out)
        self.assertIn("#1 is in 2 projects", out)
        self.assertIn("\n  %s (its folder is not recorded yet)   #1 [open, " % alpha, out)
        self.assertNotIn("cd %s" % self.proj, out)
        self.assertIn("\n  cd %s   #1 [open, " % beta, out)
        rc, out, _ = self.sisi("fault", "--started", "1", "Fixing the alpha build from inside alpha", cwd=self.proj)
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(self.read(path))["root"], self.proj)          # recorded at its next change
        self.assertEqual(json.loads(self.read(path))["items"][0]["state"], "started")


if __name__ == "__main__":
    unittest.main()
