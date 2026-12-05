"""Fault 42: a worker judged out with a provider message naming a reset time is not picked again, for any class,
until that time. The records below are the person's own, word for word, from the night the wheel picked Muse again."""
import calendar
import contextlib
import glob
import hashlib
import io
import json
import os
import random
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

try:  # the module, not its class: its tests must not run twice
    from tests import support
except ImportError:
    import support

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = os.path.expanduser("~")
sys.path.insert(0, REPO)
from sisi import models, store

FMT = "%Y-%m-%dT%H:%M:%S"
at = lambda s: time.mktime(time.strptime(s, FMT))
stamp = lambda t: time.strftime(FMT, time.localtime(t))
RESET = calendar.timegm(time.strptime("2026-12-07T00:00:00", FMT))  # the time the provider's message names
REAL = [  # outcomes.jsonl, 2026-12-03: each Muse model's `out` before the wheel gave it out again
    {"ended": "2026-12-03T11:39:58", "minutes": 1, "model": "muse-wonder-1.0", "project": "highroute", "started": "2026-12-03T11:39:43", "ts": "2026-12-03T11:39:58",
     "verdict": "out", "why": "API error 429: Subscription quota exhausted. Your usage window resets at 2026-12-07T00:00:00Z", "worker": "muse-wonder-1.0"},
    {"ended": "2026-12-03T17:37:42", "minutes": 1, "model": "muse-wonder-full-1.0", "project": "Kat-murder-mystery", "started": "2026-12-03T17:37:15", "ts": "2026-12-03T17:37:42",
     "verdict": "out", "why": "API error 429: Subscription quota exhausted. Your usage window resets at 2026-12-07T00:00:00Z.", "worker": "muse-wonder-full-1.0"},
    {"ended": "2026-12-03T20:38:31", "minutes": 1, "model": "muse-ember-1.0", "project": "sisi", "started": "2026-12-03T20:38:14", "ts": "2026-12-03T20:38:31",
     "verdict": "out", "why": "API error 429: Subscription quota exhausted. Your usage window resets at 2026-12-07T00:00:00Z.", "worker": "muse-ember-1.0"},
]
AGAIN = ("2026-12-04T01:20:27", "2026-12-04T02:19:23", "2026-12-04T06:46:30")  # when the wheel gave out wonder-full, wonder and ember again (split-6, 7, 8)
MUSE = {"muse-ember-1.0": "routine", "muse-wonder-1.0": "ordinary", "muse-wonder-full-1.0": "ordinary"}
OTHER = {"deepseek-v4.1-flash": "routine", "claude-sonnet-5-5": "ordinary", "claude-fable-5-2": "hard"}
HEAD = ("| worker | provider | maker | how to call it | use for | cost | efficiency | good at, bad at | notes |\n"
        "|---|---|---|---|---|---|---|---|---|\n")
ROW = "| %s | %s | %s | delegate_task model %s | %s | flat | measured | work | |\n"
TABLE = HEAD + "".join(ROW % (w, "Muse Code Power Usage", "meta", w, c) for w, c in MUSE.items()) + "".join(
    ROW % (w, "Plan " + w, w.split("-")[0], w, c) for w, c in OTHER.items())


def tree():
    out = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(REPO, "sisi", "*")) + glob.glob(os.path.join(REPO, "canon", "*"))):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out.update(p.encode() + f.read())
    return out.hexdigest()


class OutLock(unittest.TestCase):
    def setUp(self):
        before = tree()
        self.addCleanup(lambda: self.assertEqual(tree(), before, "a test wrote into the product tree"))
        book = os.path.join(REAL_HOME, ".claude", "CLAUDE.md")
        mine = self.read(book) if os.path.exists(book) else None
        self.addCleanup(lambda: self.assertEqual(self.read(book) if os.path.exists(book) else None, mine, "a test wrote the person's own rules file"))
        self.tmp = support.scratch(self, "sisi-out-lock-")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)
        self.env = {"HOME": self.tmp, "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "claude")}
        support.point_env_file(self)  # scratch file in the temp folder; the real one is guarded

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def in_process(self, fn, *args):
        out, here = io.StringIO(), os.getcwd()
        os.chdir(self.tmp)
        try:
            with mock.patch.object(store, "DATA", self.data), mock.patch.object(store, "STATE", os.path.join(self.tmp, "state")), \
                    mock.patch.object(store, "LIB", os.path.join(self.tmp, "lib")), mock.patch.object(store, "HOME", self.tmp), \
                    mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out):
                for name in ("SISI_SESSION_ID", "XDG_DATA_HOME", "XDG_STATE_HOME", "SISI_DATA", "SISI_STATE"):
                    os.environ.pop(name, None)
                return fn(*args), out.getvalue()
        finally:
            os.chdir(here)

    def pick(self, now, *args):
        """`sisi pick ARGS` at the time `now`, once per place the wheel can stop: the set of workers given ("" for a refusal)."""
        def spin():
            path = models.offered("txt")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            for name, text in ((path, "listed %s by harness test\n%s\n" % (stamp(now), "\n".join(list(MUSE) + list(OTHER)))),
                               (os.path.join(self.data, "models.md"), TABLE),
                               (os.path.join(self.data, "outcomes.jsonl"), "".join(json.dumps(r, sort_keys=True) + "\n" for r in self.log))):
                with open(name, "w", encoding="utf-8") as f:
                    f.write(text)
            got = set()
            with mock.patch.object(time, "time", lambda: now):
                for i in range(20):
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        rc = models.pick(list(args), self.tmp, lambda: (i + 0.5) / 20)
                    got.add(out.getvalue().split("worker: ", 1)[1].split()[0] if rc in (0, None) and "worker: " in out.getvalue() else "")
            return got
        return self.in_process(spin)[0]

    def test_fault_42_the_real_muse_messages_keep_muse_off_every_wheel_until_the_stated_reset(self):
        self.log = REAL
        nots = lambda *ws: [x for w in ws for x in ("--not", w)]
        for when in AGAIN + (stamp(RESET - 60),):
            now = at(when) if when in AGAIN else RESET - 60
            for cls in ("routine", "ordinary", "hard", "deep"):
                self.assertFalse(self.pick(now, cls) & set(MUSE), "%s at %s" % (cls, when))
            # with every other worker excluded, the wheel refuses rather than hand out a locked one
            self.assertEqual(self.pick(now, "routine", *nots("deepseek-v4.1-flash")), {""}, when)
            self.assertEqual(self.pick(now, "ordinary", *nots("claude-sonnet-5-5")), {""}, when)
            # a review of sonnet's work cannot go to sonnet and the other ordinary workers are locked: it takes the nearest
            # class with another maker, and with that worker excluded too it refuses rather than hand out a locked one
            self.assertEqual(self.pick(now, "ordinary", "--review-of", "claude-sonnet-5-5"), {"deepseek-v4.1-flash"}, when)
            self.assertEqual(self.pick(now, "ordinary", "--review-of", "claude-sonnet-5-5", *nots("deepseek-v4.1-flash")), {""}, when)
        # after the reset the message names, they are back
        self.assertEqual(self.pick(RESET + 1, "routine", *nots("deepseek-v4.1-flash")), {"muse-ember-1.0"})
        self.assertEqual(self.pick(RESET + 1, "ordinary", "--review-of", "claude-sonnet-5-5"), {"muse-wonder-1.0", "muse-wonder-full-1.0"})

    def test_a_job_begun_before_the_limit_and_judged_after_it_does_not_unlock(self):
        """Two jobs ran at once on one worker; one hit the limit, the other had begun earlier and was judged good later."""
        late = {"ended": "2026-12-03T12:23:32", "minutes": 43, "model": "muse-wonder-1.0", "started": "2026-12-03T11:20:09", "ts": "2026-12-03T12:23:32",
                "verdict": "good", "why": "review-claims: all claims held", "worker": "muse-wonder-1.0"}
        self.log = REAL[:1] + [late]
        for kind in ("good", "bad", "floor"):
            late["verdict"] = kind
            self.assertEqual(self.pick(at(AGAIN[1]), "ordinary", "--not", "claude-sonnet-5-5"), {""}, kind)
        # a job begun after the limit was said, and judged good, shows the worker is back
        self.log = REAL[:1] + [dict(late, started="2026-12-03T11:45:00", verdict="good")]
        self.assertEqual(self.pick(at(AGAIN[1]), "ordinary", "--not", "claude-sonnet-5-5", "--not", "muse-wonder-full-1.0"), {"muse-wonder-1.0"})

    def test_the_wheel_never_returns_a_locked_out_worker(self):
        """The reach: random histories against an oracle written apart from the product. A worker is locked while a
        message stating a reset, its own or a plan-mate's, is still ahead and no job it began since then was judged."""
        rng, base, spins, locked_seen = random.Random(42), at("2026-12-03T00:00:00"), 0, 0
        plan = {w: "muse" for w in MUSE} | {w: w for w in OTHER}
        rows, pool = models.rows(TABLE), {w: models.pkey(r[7]) for r in models.rows(TABLE) for w in [models.short(r[0])]}
        for _ in range(1500):
            log, lock, t = [], {}, base  # lock: {worker: (until, said)}
            for _ in range(rng.randint(1, 12)):
                t += rng.randint(1, 20 * 3600)
                w, begun = rng.choice(list(plan)), t - rng.randint(1, 3 * 3600)
                kind = rng.choice(("out", "out", "good", "bad", "floor"))
                if kind == "out":
                    until = t + rng.randint(60, 9 * 86400)
                    left = int(until - t)
                    why = rng.choice(("API error 429: Subscription quota exhausted. Your usage window resets at %sZ" % time.strftime(FMT, time.gmtime(until)),
                                      "Individual quota reached. Please upgrade your subscription to increase your limits. Resets in %dh%dm%ds." % (left // 3600, left % 3600 // 60, left % 60)))
                    for x in plan:
                        if plan[x] == plan[w]: lock[x] = (until if x == w else max(until, lock.get(x, (0,))[0]), t)  # its own newest word stands; a plan-mate's never shortens
                elif w in lock and begun >= lock[w][1]:
                    del lock[w]
                log.append({"ts": stamp(t), "started": stamp(begun), "model": w, "worker": w, "verdict": kind, "why": why if kind == "out" else "judged"})
            now = t + rng.randint(1, 10 * 86400)
            locked = {w for w, (until, _) in lock.items() if now < until}
            locked_seen += len(locked)
            gone = models.outs(log, now, pool)
            for cls in ("routine", "ordinary", "hard"):
                for review in (None, rng.choice(list(plan))):
                    for i in range(10):
                        r = models.choose(TABLE, cls, review=review, rand=lambda: (i + 0.5) / 10, gone=gone, now=now)
                        spins += 1
                        self.assertNotIn(models.short(r[0]) if r else "", locked, (log, stamp(now), cls, review))
        self.assertGreater(locked_seen, 1000)  # the histories did lock workers: the proof is not empty
        print("out-lock reach: %d spins over 1500 random histories, %d worker-locks in force, 0 locked workers returned" % (spins, locked_seen), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
