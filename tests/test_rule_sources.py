"""Every new rule records the session turn it came from in rules/sources.jsonl; the text sisi loads never carries it.
Temp store and temp home; the person's own rules file is guarded by Core.setUp."""
import json, os, sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)


class RuleSources(unittest.TestCase):
    ENFORCE = False
    setUp, project, sisi, hook, tool, done, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook, test_core.Core.tool,
        test_core.Core.done, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)
    WORDS = "Check the row counts before and after every export change"

    def run_sisi(self, *args, **kw):
        self.env["PATH"] = "/usr/bin:/bin"  # sisi off PATH, as CI runs
        return self.sisi(*args, **kw)

    def transcript(self, lines=7, name="t.jsonl"):
        return self.write(os.path.join(self.tmp, name), "".join('{"n": %d}\n' % i for i in range(lines)))

    def seed(self, sid, transcript):
        """Give session `sid` the transcript path, as the hooks do."""
        from sisi import store
        def put():
            with store.session(sid) as s:
                s["project"], s["transcript"] = store.project_key(self.proj), transcript
        self.in_process(put)

    def sources(self):
        path = os.path.join(self.data, "rules", "sources.jsonl")
        return [json.loads(l) for l in self.read(path).splitlines()] if os.path.exists(path) else []

    def test_learn_records_the_session_transcript_and_its_line_count(self):
        t = self.transcript(7)
        self.seed("s1", t)
        rc, out, _ = self.run_sisi("learn", "--level", "user", self.WORDS, sid="s1")
        self.assertEqual(rc, 0, out)
        [rec] = self.sources()
        self.assertEqual((rec["scope"], rec["session"], rec["transcript"], rec["line"]), ("user", "s1", t, 7))
        self.assertTrue(rec["rule"].startswith(self.WORDS) and len(rec["rule"]) <= 80 and rec["time"])

    def test_a_retro_gap_records_its_rule_too(self):
        t = self.transcript(4)
        self.seed("s1", t)
        self.hook("tick")
        self.hook("prompt", prompt="add the export")
        self.done()
        self.tool("Edit")
        self.done("s1", "--pass", "1", "counts matched at 120")
        self.done("s1", "--pass", "2", "empty name exported ok")
        rc, out, _ = self.run_sisi("retro", *test_core.GAP, "--improve", self.WORDS, sid="s1")
        self.assertEqual(rc, 0, out)
        [rec] = self.sources()
        self.assertEqual((rec["scope"], rec["session"], rec["transcript"], rec["line"]), ("project", "s1", t, 4))
        self.assertTrue(rec["rule"].startswith(self.WORDS))

    def test_no_known_transcript_still_writes_the_rule_with_nulls(self):
        rc, out, _ = self.run_sisi("learn", "--level", "user", self.WORDS, sid="s9")  # a session with no record at all
        self.assertEqual(rc, 0, out)
        [rec] = self.sources()
        self.assertEqual((rec["session"], rec["transcript"], rec["line"]), ("s9", None, None))
        self.assertIn(self.WORDS, self.read(self.data, "generated", "core.md"))

    def test_a_transcript_that_is_a_link_gets_no_line_count(self):
        real = self.transcript(5, "real.jsonl")
        link = os.path.join(self.tmp, "link.jsonl")
        os.symlink(real, link)
        self.seed("s1", link)
        self.assertEqual(self.run_sisi("learn", "--level", "user", self.WORDS, sid="s1")[0], 0)
        [rec] = self.sources()
        self.assertEqual((rec["transcript"], rec["line"]), (link, None))

    def test_the_loaded_text_is_the_same_with_or_without_the_sources_file(self):
        from sisi import rules
        t = self.transcript(7)
        self.seed("s1", t)
        self.assertEqual(self.run_sisi("learn", "--level", "user", self.WORDS, sid="s1")[0], 0)
        with_sources = self.read(self.data, "generated", "core.md")
        self.assertIn(self.WORDS, with_sources)
        self.assertNotIn(t, with_sources)
        self.assertNotIn("source:", with_sources)
        os.remove(os.path.join(self.data, "rules", "sources.jsonl"))
        self.in_process(rules.build_rulebook)
        self.assertEqual(self.read(self.data, "generated", "core.md"), with_sources)

    def test_the_organize_brief_gives_each_rule_its_source(self):
        from sisi import rules
        t = self.transcript(7)
        self.seed("s1", t)
        self.assertEqual(self.run_sisi("learn", "--level", "user", self.WORDS, sid="s1")[0], 0)
        self.assertEqual(self.run_sisi("learn", "--level", "user", "A rule with no known source line at all", sid="s2")[0], 0)
        brief = self.in_process(rules.organize_brief, self.proj)[0]
        self.assertIn("source: %s:7" % t, brief)
        self.assertEqual(brief.count("source: "), 1)


if __name__ == "__main__":
    unittest.main()
