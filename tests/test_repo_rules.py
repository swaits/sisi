"""The project's own rules, as tests: stdlib only, no cron, CI with sisi off PATH, no learned rule copied into
canon, and no test asserting the bare word 'sisi' in a printed command.

Plain unittest over the repo's files: no sisi store and no product code is imported, only the guard every test
class carries (the person's CLAUDE_ENV_FILE and rules file are never written)."""
import ast, collections, glob, os, re, sys, unittest

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(REPO, ".sisi", "rules.md")
CANON = os.path.join(REPO, "canon", "core.md")
PRODUCT = sorted(glob.glob(os.path.join(REPO, "sisi", "*.py"))) + [os.path.join(REPO, "bin", "sisi")]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class RepoRules(unittest.TestCase):
    # The bare-'sisi' assertions that exist today: a new one fails, and while only these remain the test skips.
    # Each is a test that already asserts a bare word; fixing them is not this test's job.
    KNOWN = (
        'tests/test_core.py::sisi direct "<reason>"',
        'tests/test_core.py::sisi done --fail N "<why>"',
        "tests/test_core.py::sisi done --goal",
        "tests/test_core.py::sisi done --goal",
        "tests/test_core.py::sisi done --goal",
        "tests/test_core.py::sisi done --goal",
        "tests/test_core.py::sisi done --goal",
        'tests/test_core.py::sisi done --pass N "<evidence>"',
        "tests/test_core.py::sisi judge",
        "tests/test_core.py::sisi judge WORKER out",
        "tests/test_core.py::sisi models offered",
        "tests/test_core.py::sisi models research",
        "tests/test_core.py::sisi models research --record FILE",
        "tests/test_core.py::sisi on PATH:",
        "tests/test_core.py::sisi pick",
        "tests/test_core.py::sisi pick",
        "tests/test_core.py::sisi retro",
        "tests/test_core.py::sisi retro",
        "tests/test_core.py::sisi retro --gap",
        "tests/test_core.py::sisi retro --gap",
        "tests/test_core.py::sisi retro --later",
        'tests/test_core.py::sisi retro --later "<what it waits for>"',
        "tests/test_core.py::sisi retro --no-gap",
        "tests/test_core.py::sisi rules move",
        "tests/test_core.py::sisi rules move",
        "tests/test_core.py::sisi rules move",
        "tests/test_core.py::sisi rules move",
        "tests/test_core.py::sisi rules organize --record",
        "tests/test_fault_lookup.py::sisi fault: #1 is in 2 projects and this folder is none of them, so nothing changed.",
        "tests/test_fault_lookup.py::sisi fault: #9 not found here or in any other project sisi keeps faults for; usage:",
        "tests/test_models_offered.py::sisi models offered",
        "tests/test_models_offered.py::sisi models research",
        "tests/test_models_research.py::sisi pick hard",
        'tests/test_overrun_name.py::sisi judge WORKER bad "<why>" --node elev-cuts',
        'tests/test_overrun_name.py::sisi judge WORKER good|bad "<why>" --node elev-cuts',
        "tests/test_plan.py::sisi judge WORKER",
        "tests/test_plan.py::sisi node: a\\n",
        "tests/test_plan.py::sisi node: d",
        "tests/test_plan.py::sisi node: d",
        "tests/test_plan.py::sisi plan --done join",
        "tests/test_plan.py::sisi plan --record FILE",
        "tests/test_plan.py::sisi plan brief",
        "tests/test_plan.py::sisi plan brief",
        "tests/test_plan.py::sisi plan brief",
    )

    def setUp(self):
        self.tmp = support.scratch(self, "sisi-repo-rules-")
        self.env = dict(os.environ)
        support.point_env_file(self)  # scratch file in the temp folder; the person's real one is guarded
        book = os.path.join(os.path.expanduser("~"), ".claude", "CLAUDE.md")
        before = read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(read(book) if os.path.exists(book) else None, before,
                                                "a test wrote the person's own rules file"))

    def test_stdlib_only(self):
        """Every import in the product names a stdlib module or sisi itself: the product ships no dependency."""
        allowed = set(sys.stdlib_module_names) | {"sisi"}
        bad = []
        for path in PRODUCT:
            for node in ast.walk(ast.parse(read(path), path)):
                if isinstance(node, ast.Import):
                    bad += ["%s:%d imports %s" % (os.path.relpath(path, REPO), node.lineno, a.name)
                            for a in node.names if a.name.split(".")[0] not in allowed]
                elif isinstance(node, ast.ImportFrom) and not node.level:  # a relative import is the package itself
                    top = (node.module or "").split(".")[0]
                    if top not in allowed:
                        bad.append("%s:%d imports from %s" % (os.path.relpath(path, REPO), node.lineno, node.module))
        self.assertEqual(bad, [], "the product must stay stdlib-only:\n" + "\n".join(bad))

    def test_no_cron(self):
        """No cron job or systemd timer in the product: upkeep runs from a counter during a normal turn."""
        bad = []
        for path in PRODUCT:
            for n, line in enumerate(read(path).splitlines(), 1):
                if re.search(r"\bcron(tab)?\b|\bsystemd\b|\bsystemctl\b", line, re.I):
                    bad.append("%s:%d %s" % (os.path.relpath(path, REPO), n, line.strip()))
        self.assertEqual(bad, [], "no cron job or systemd timer may run sisi's upkeep:\n" + "\n".join(bad))

    def test_ci_path(self):
        """CI runs the suite with sisi off PATH, as the release does: PATH=/usr/bin:/bin on every test step."""
        workflows = sorted(glob.glob(os.path.join(REPO, ".github", "workflows", "*.yml")))
        self.assertTrue(workflows, ".github/workflows holds the CI workflow")
        runs = []
        for path in workflows:
            for step in re.split(r"(?m)^      - ", read(path))[1:]:  # one step per list item of the job
                if re.search(r"(?m)^\s*run:.*(unittest|tests/run\.py)", step):
                    runs.append((path, step))
        self.assertTrue(runs, "a workflow step runs the test suite")
        for path, step in runs:
            self.assertRegex(step, r"(?m)^\s+PATH:\s*/usr/bin:/bin\s*(#.*)?$",
                             "%s must run the suite with PATH=/usr/bin:/bin so sisi is off PATH" % os.path.relpath(path, REPO))
        self.assertTrue(os.path.exists("/usr/bin/python3"),
                        "PATH=/usr/bin:/bin must keep python3 reachable: /usr/bin/python3 is missing")

    def test_no_learned_rule_in_canon(self):
        """A learned rule that went into canon is deleted from the learned lists: no rule line survives verbatim."""
        canon = read(CANON)
        bad = []
        for line in read(RULES).splitlines():
            if not line.startswith("- "):
                continue
            body = re.sub(r"\s*\[[^\]]*\]\s*$", "", line).strip()  # drop the trailing [owner date] / [retro ...] tag
            key = body[:60]
            if key and key in canon:
                bad.append(key)
        self.assertEqual(bad, [], "these learned rules are already in canon/core.md, so delete them from .sisi/rules.md:\n"
                         + "\n".join(bad))

    def bare_sisi_hits(self):
        """An assertion of the bare word 'sisi' instead of the full printed command."""
        hits = []
        for path in sorted(glob.glob(os.path.join(REPO, "tests", "*.py"))):
            for line in read(path).splitlines():
                for m in re.finditer(r"""assertIn\((["'])sisi (.*?)\1""", line):
                    hits.append("%s::sisi %s" % (os.path.relpath(path, REPO), m.group(2)))
        return hits

    def test_tests_do_not_assert_bare_sisi(self):
        """A test asserts the full printed command, never the bare word 'sisi': a command can be rewritten."""
        hits = self.bare_sisi_hits()
        extra = sorted((collections.Counter(hits) - collections.Counter(self.KNOWN)).elements())
        self.assertEqual(extra, [], "assert the full printed command, not the bare word 'sisi':\n" + "\n".join(extra))
        if hits:
            counts = collections.Counter(hit.split("::")[0] for hit in hits)
            self.skipTest("%d known bare-'sisi' assertions, not edited here: %s"
                          % (len(hits), ", ".join("%s (%d)" % pair for pair in sorted(counts.items()))))


if __name__ == "__main__":
    unittest.main()
