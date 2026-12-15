"""Exercise the native weekly meter, the picker, and fallback without spending real quota."""
import datetime, json, os, sys, time, unittest
from unittest import mock
try:
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)
from sisi import models

TABLE = """| worker | provider | maker | how to call it | use for | cost | efficiency | good at | notes |
|---|---|---|---|---|---|---|---|---|
| swift | Work plan | first | delegate_task provider codex, model swift | ordinary | flat | week: none | | |
| other | Other plan | second | delegate_task provider beta, model other | ordinary | flat | week: none | | |
| junior | Other plan | second | delegate_task provider beta, model junior | routine | free | | | |
"""


class Weekly(unittest.TestCase):
    ENFORCE = True
    project, sisi, read, write, table = (test_core.Core.project, test_core.Core.sisi, test_core.Core.read,
                                        test_core.Core.write, test_core.Core.table)

    def setUp(self):
        test_core.Core.setUp(self)
        self.table(TABLE)
        self.now = int(time.time())
        self.home = os.path.join(self.tmp, "agent")
        self.env["CODEX_HOME"] = self.home
        self.env.pop("CODEX_THREAD_ID", None)
        self.log = os.path.join(self.home, time.strftime("sessions/%Y/%m/%d"), "rollout-test.jsonl")
        os.makedirs(os.path.dirname(self.log))

    def event(self, used=68, left=6, age=0, slot="primary", **fields):
        t = datetime.datetime.fromtimestamp(self.now - age, datetime.timezone.utc)
        meter = dict(used_percent=used, resets_at=self.now + left * 86400, window_minutes=10080)
        limits = {"limit_id": "codex", slot: {**meter, **fields}}
        return json.dumps(dict(timestamp=t.isoformat(), type="event_msg", payload=dict(type="token_count", rate_limits=limits))) + "\n"

    def test_real_picker_reserves_the_weekly_plan_only_when_another_maker_can_do_the_work(self):
        self.write(self.log, "private transcript\n" + self.event())
        for cmd in (("models",), ("pick", "ordinary"), ("pick", "ordinary", "--review-of", "other")):
            rc, out, err = self.sisi(*cmd)
            self.assertEqual((rc, err), (0, ""), out)
            self.assertIn("68%", out)
            self.assertIn("14%", out)
            self.assertNotIn("private transcript", out)
            if cmd[0] == "pick":
                self.assertTrue(out.startswith("worker: " + ("other" if len(cmd) == 2 else "swift")), out)
                self.assertEqual("No other eligible" in out, len(cmd) > 2)

    def test_resumed_thread_still_writes_in_the_directory_for_the_day_it_started(self):
        created = self.now - 8 * 86400
        stamp = "%012x" % (created * 1000)
        tid = stamp[:8] + "-" + stamp[8:] + "-7222-8222-0123456789ab"
        old = os.path.join(self.home, time.strftime("sessions/%Y/%m/%d", time.localtime(created)))
        os.makedirs(old)
        self.write(os.path.join(old, "rollout-" + tid + ".jsonl"), self.event())
        with mock.patch.dict(os.environ, CODEX_HOME=self.home, CODEX_THREAD_ID=tid):
            self.assertIn("codex", models.weekly(self.now))

    def test_allow_rounding_and_short_bursts_then_release_the_reserve_as_time_catches_up(self):
        for used, elapsed, expected in [(55, .5, False), (56, .5, True), (56, .6, False), (100, .999, True)]:
            with mock.patch.object(models, "weekly", return_value={"codex": (used, elapsed)}):
                reserve, note = models.reserve_weekly(self.now)
                self.assertEqual("codex" in reserve, expected)
                self.assertIn("%d%%" % used, note)

    def test_even_a_much_faster_worker_cannot_consume_the_reserve(self):
        for i in range(100):
            chosen = models.choose(TABLE, "ordinary", speed={"swift": [1], "other": [50]},
                                   rand=lambda: i / 100, reserve={"codex"})
            self.assertEqual(chosen[0], "other")
        self.assertEqual(models.choose(TABLE, "ordinary", skip={"other"}, reserve={"codex"})[0], "swift")
        self.assertIsNone(models.choose(TABLE, "ordinary", skip={"other", "swift"}, reserve={"codex"}))

    def test_unknown_cost_is_a_fallback_and_free_is_known(self):
        for cost in ("unknown", "unknown (not priced in the table)", "unpriced", "?", "-", ""):
            table = TABLE.replace("flat", cost, 1).replace("flat", "free")
            self.assertEqual(models.choose(table, "ordinary", rand=lambda: 0)[0], "other", cost)
            self.assertEqual(models.choose(table, "ordinary", skip={"other"})[0], "swift", cost)

    def test_weekly_meter_reads_either_slot_and_prefers_the_latest_valid_record(self):
        with mock.patch.dict(os.environ, CODEX_HOME=self.home):
            for slot in ("primary", "secondary"):
                self.write(self.log, "x" * 300000 + "\n" + self.event(91, age=10) + self.event(32, slot=slot) + "{")
                self.assertEqual(models.weekly(self.now)["codex"], (32, 1 - 6 / 7))
            self.write(self.log, self.event(5))
            self.assertEqual(models.weekly(self.now)["codex"][0], 5)

    def test_missing_stale_foreign_or_damaged_observations_do_not_invent_usage(self):
        with mock.patch.dict(os.environ, CODEX_HOME=self.home):
            self.assertEqual(models.weekly(self.now), {})
            for event in (self.event(age=7200), self.event(-1), self.event(101), self.event(True), self.event("9"),
                          self.event(0, 0), self.event(left=8), self.event(window_minutes=300), self.event(age=-1000),
                          self.event().replace('"codex"', '"other"'), self.event().replace('"event_msg"', '"response_item"'),
                          self.event(resets_at="tomorrow"), self.event(float("nan")), '{"payload":[]}\n', 'null\n'):
                self.write(self.log, event)
                self.assertEqual(models.weekly(self.now), {}, event)
            real = self.write(self.log + ".private", self.event())
            os.unlink(self.log)
            os.symlink(real, self.log)
            self.assertEqual(models.weekly(self.now), {})

    def test_pressure_follows_the_provider_instance_not_the_row_label(self):
        for target in ['"providerInstanceId":"codex"', "providerInstanceId=codex", "provider 'codex'"]:
            table = TABLE.replace("provider codex", target)
            self.assertEqual(models.choose(table, "ordinary", reserve={"codex"}, rand=lambda: 0)[0], "other")
        table = TABLE.replace("Work plan", "codex").replace("provider codex", "provider codex-alt")
        self.assertEqual(models.choose(table, "ordinary", reserve={"codex"}, rand=lambda: 0)[0], "swift")
