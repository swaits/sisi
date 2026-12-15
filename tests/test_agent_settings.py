"""agent_settings.sync: sisi's defaults in a tool's TOML settings go in, and come out again to the byte."""
import itertools, json, os, sys, unittest
from unittest import mock

try:
    from tests import support
except ImportError:
    import support

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sisi import agent_settings, store

SPEC = {"file": "config.toml", "limit": "max_concurrent_threads_per_session", "alias": "max_threads", "effort": "persistent"}
LIMIT = SPEC["limit"]


def model(slug, priority, *efforts, visibility="list"):
    return {"slug": slug, "priority": priority, "visibility": visibility,
            "supported_reasoning_levels": [{"effort": e} for e in efforts]}


@unittest.skipUnless(agent_settings.tomllib, "TOML settings require Python 3.11")
class AgentSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = support.scratch(self, "sisi-test-")
        self.d = os.path.join(self.tmp, "tool")
        os.mkdir(self.d)
        self.path = os.path.join(self.d, "config.toml")
        for p in (mock.patch.object(store, "DATA", os.path.join(self.tmp, "data")), mock.patch.dict(os.environ, HOME=self.tmp)):
            p.start()
            self.addCleanup(p.stop)
        self.cache([model("hidden", 0, "low", visibility="hide"), model("plain", 2, "low"), model("deep", 1, "low", "persistent")])

    def cache(self, models):
        self.put(json.dumps({"models": models}).encode(), "models_cache.json")

    def put(self, raw, name="config.toml"):
        with open(os.path.join(self.d, name), "wb") as f:
            f.write(raw)

    def raw(self):
        with open(self.path, "rb") as f:
            return f.read()

    def sync(self, mode="add"):
        return agent_settings.sync(self.d, SPEC, mode)

    def conf(self):
        return agent_settings.tomllib.loads(self.raw().decode())

    def test_round_trips_to_the_byte(self):
        heads = ["", "\n", "# note\n", "#:schema ./s.json\n", 'model = "deep"\n', 'model = "plain"\n', "x = nan\n",
                 't = """\n[agents]\n%s = 128 # added by sisi\n"""\n' % LIMIT]
        tails = ["", "[agents]", "[agents]\n", " [ 'agents' ] # mine\nmax_depth = 2\n", "agents.max_depth = 2\n",
                 "[agents.one]\na = 1\n", "[agents]\nmax_threads = 4\n", "[agents]\n%s = 9" % LIMIT,
                 'model_reasoning_effort = "low"', "agents = { max_depth = 1 }\n", "[[agents]]\na = 1\n", "[z]\nk = 1979-05-27\n# é end"]
        n = 0
        for head, tail, crlf in itertools.product(heads, tails, (False, True)):
            before = (head + tail).replace("\n", "\r\n" if crlf else "\n").encode()
            with self.subTest(before=before):
                self.put(before)
                self.sync()
                after, was, now = self.raw(), agent_settings.tomllib.loads(before.decode()), self.conf()
                if isinstance(now.get("agents"), dict) and "{" not in tail:
                    mine = was.get("agents", {})
                    self.assertEqual(now["agents"].get(LIMIT), mine.get(LIMIT, None if "max_threads" in mine else 128))
                else:
                    self.assertEqual(now.get("agents"), was.get("agents"))
                self.assertEqual(now.get("model_reasoning_effort"),
                                 was.get("model_reasoning_effort", None if was.get("model") == "plain" else "persistent"))
                self.sync()
                self.assertEqual(self.raw(), after, "a second add changed the file")
                self.sync("remove")
                self.assertEqual(self.raw(), before)
                n += 1
        self.assertGreaterEqual(n, 100)

    def test_a_file_sisi_made_goes_when_emptied(self):
        self.assertIn(LIMIT, self.sync())
        self.assertEqual(self.conf(), {"agents": {LIMIT: 128}, "model_reasoning_effort": "persistent"})
        self.assertEqual(self.sync(), "")
        self.sync("remove")
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.sync("remove"), "")
        self.assertFalse(os.path.exists(self.path), "a remove with nothing there made a file")
        self.sync()
        self.put(self.raw() + b"[mine]\na = 1\n")
        self.sync("remove")
        self.assertEqual(self.raw(), b"[mine]\na = 1\n")

    def test_an_edited_default_is_the_persons(self):
        self.sync()
        self.put(self.raw().replace(b"= 128", b"= 7").replace(b'"persistent"', b'"high"'))
        self.sync()
        self.sync("remove")
        self.assertEqual(self.conf(), {"agents": {LIMIT: 7}, "model_reasoning_effort": "high"})

    def test_effort_follows_the_model(self):
        self.put(b'model = "deep"\n')
        self.sync()
        self.put(self.raw().replace(b"deep", b"plain"))
        self.assertIn("model_reasoning_effort", self.sync())
        self.assertNotIn("model_reasoning_effort", self.conf())

    def test_effort_follows_the_selected_profile_and_requires_a_listed_model(self):
        for selection in (b'model = "unlisted"\n', b'profile = "work"\n[profiles.work]\nmodel = "plain"\n'):
            with self.subTest(selection=selection):
                self.put(b'model = "deep"\n')
                self.sync()
                self.put(self.raw().replace(b'model = "deep"\n', selection))
                self.sync()
                self.assertNotIn("model_reasoning_effort", self.conf())

    def test_a_bad_cache_sets_no_effort_and_drops_none(self):
        bad = [b"", b"{", b"[]", b'{"models": 3}', b'{"models": [1, {"slug": []}]}', b"[" * 100000, b"\xff",
               json.dumps({"models": [dict(model("deep", 1), supported_reasoning_levels=7)]}).encode()]
        for raw in bad:
            with self.subTest(raw=raw[:30]):
                self.put(b'model = "deep"\n')
                self.put(raw, "models_cache.json")
                self.assertIn("model_reasoning_effort", self.sync())
                self.assertNotIn("model_reasoning_effort", self.conf())
        self.cache([model("deep", 1, "persistent")])
        self.sync()
        os.remove(os.path.join(self.d, "models_cache.json"))
        self.sync()
        self.assertEqual(self.conf()["model_reasoning_effort"], "persistent")

    def test_an_unsafe_file_is_refused_untouched(self):
        for raw in (b"a = \n", b"\xff", b"a = 1\na = 2\n", b"a = " + b"[" * 50000, b"#" * (agent_settings.MOST + 1)):
            for mode in ("add", "remove"):
                with self.subTest(raw=raw[:20], mode=mode):
                    self.put(raw)
                    self.assertRaises((ValueError, OSError), self.sync, mode)
                    self.assertEqual(self.raw(), raw)
        os.remove(self.path)
        real = os.path.join(self.tmp, "real.toml")
        open(real, "w").close()
        os.symlink(real, self.path)
        self.assertRaises((ValueError, OSError), self.sync)
        self.assertEqual(os.path.getsize(real), 0)
        os.remove(self.path)
        os.mkfifo(self.path)
        self.assertRaises((ValueError, OSError), self.sync)

    def test_read_only_config_is_not_replaced(self):
        self.put(b"# read only\n")
        os.chmod(self.path, 0o400)
        self.assertRaises(OSError, self.sync)
        self.assertEqual(self.raw(), b"# read only\n")

    def test_an_older_python_changes_nothing(self):
        self.put(b"a = 1\n")
        with mock.patch.object(agent_settings, "tomllib", None):
            self.assertIn("3.11", self.sync())
        self.assertEqual(self.raw(), b"a = 1\n")


if __name__ == "__main__":
    unittest.main()
