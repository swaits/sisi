"""A pick whose class has no allowed worker takes the nearest other class by itself and says so: a hard review of work by
the only hard worker's maker goes one class down to another maker. In-process tests in a temporary home and store."""
import sys, unittest
try:  # the modules, not their classes: their tests must not run twice
    from tests import test_core
except ImportError:
    import test_core
sys.path.insert(0, test_core.REPO)

HEAD = "| worker | provider | maker | how to call it | use for | cost | efficiency | good at, bad at | notes |\n|---|---|---|---|---|---|---|---|---|\n"
row = lambda name, maker, cls: "| %s | %s plan | %s | host subagent `%s` | %s | flat | 5h: 100 req (https://example.test/%s) | broad | |\n" % (
    name, maker, maker, name, cls, name)
# the reported shape: the only hard worker and the cheap ones share a maker; the other makers sit one class down
REPORTED = HEAD + row("small", "acme", "routine") + row("mid", "acme", "ordinary") + row("other", "zeta", "ordinary") + row("big", "acme", "hard")


class ReviewFallback(unittest.TestCase):
    ENFORCE = True
    setUp, project, sisi, hook, table, read, write, in_process = (
        test_core.Core.setUp, test_core.Core.project, test_core.Core.sisi, test_core.Core.hook,
        test_core.Core.table, test_core.Core.read, test_core.Core.write, test_core.Core.in_process)

    def pick(self, *args):
        from sisi import models
        return self.in_process(models.pick, list(args), self.tmp, lambda: 0.0)

    def test_a_hard_review_of_the_only_hard_makers_work_goes_one_class_down_to_another_maker(self):
        self.table(REPORTED)
        rc, out = self.pick("hard", "--review-of", "big")
        self.assertEqual((rc, "worker: other " in out), (0, True), out)
        self.assertIn("fallback: no hard worker is on the wheel (big: same maker as the work under review); picked from ordinary", out)
        rc, out = self.pick("hard")                                                   # no fallback when the class has a worker
        self.assertEqual((rc, "worker: big " in out, "fallback:" in out), (0, True, False), out)

    def test_the_order_is_one_down_then_further_down_then_up_and_never_into_deep(self):
        t = HEAD + row("small", "zeta", "routine") + row("mid", "acme", "ordinary") + row("big", "acme", "hard") + row("deepest", "zeta", "deep")
        self.table(t)
        rc, out = self.pick("hard", "--review-of", "big")                              # ordinary has only the same maker: on down
        self.assertEqual((rc, "worker: small " in out, "picked from routine" in out), (0, True, True), out)
        rc, out = self.pick("ordinary", "--review-of", "mid")                          # down before up
        self.assertEqual((rc, "worker: small " in out), (0, True), out)
        self.table(HEAD + row("small", "acme", "routine") + row("mid", "acme", "ordinary") + row("big", "zeta", "hard") + row("deepest", "zeta", "deep"))
        rc, out = self.pick("routine", "--review-of", "small")                         # nothing below: up, past the same maker
        self.assertEqual((rc, "worker: big " in out, "picked from hard" in out), (0, True, True), out)
        self.table(HEAD + row("mid", "acme", "ordinary") + row("big", "acme", "hard") + row("deepest", "zeta", "deep"))
        rc, out = self.pick("hard", "--review-of", "big")                              # only deep has another maker: give up, naming each
        self.assertEqual(rc, 1, out)
        self.assertIn("every worker of class hard, ordinary is out or excluded: big (same maker as the work under review); "
                      "mid (same maker as the work under review).", out)
        self.assertNotIn("deepest", out)
        rc, out = self.pick("deep", "--review-of", "deepest")                          # a deep node may come down
        self.assertEqual((rc, "worker: big " in out), (0, True), out)

    def test_out_workers_send_a_review_on_and_a_plain_pick_still_says_when_its_class_is_back(self):
        from sisi import models
        self.table(REPORTED + row("second", "zeta", "hard"))
        rc, out = self.pick("hard", "--review-of", "big")                              # another maker in the class: no fallback
        self.assertEqual((rc, "worker: second " in out, "fallback:" in out), (0, True, False), out)
        self.assertEqual(self.in_process(models.judge, ["second", "out", "usage limit reached"], self.tmp)[0], 0)
        rc, out = self.pick("hard", "--review-of", "big", "--not", "other")            # no other maker left anywhere: each one's reason
        self.assertEqual(rc, 1, out)
        for want in ("class hard, ordinary, routine is", "big (same maker", "second (out since", "mid (same maker", "other (", "small (same maker", "The first is back on the wheel at"):
            self.assertIn(want, out)
        self.assertNotIn("Choose again", out)
        self.table(REPORTED)
        self.assertEqual(self.in_process(models.judge, ["big", "out", "usage limit reached"], self.tmp)[0], 0)
        rc, out = self.pick("hard")                                                   # not a review: as before, the class and when it is back
        self.assertEqual((rc, "every worker of class hard is out or excluded: big (out since" in out), (1, True), out)

    def test_no_pick_gives_up_while_an_allowed_worker_of_another_maker_exists(self):
        import itertools
        from sisi import models
        names, tried, gave_up = ("w0", "w1", "w2", "w3"), 0, 0
        for classes in itertools.product(("routine", "ordinary", "hard"), repeat=4):
            for makers in (("a", "a", "b", "b"), ("a", "b", "a", "b"), ("a", "a", "a", "b"), ("a", "a", "a", "a")):
                self.table(HEAD + "".join(row(n, m, c) for n, m, c in zip(names, makers, classes)))
                rc, out = self.pick(classes[0], "--review-of", "w0")
                allowed = [n for n, m in zip(names, makers) if m != makers[0]]
                tried += 1
                gave_up += rc != 0
                self.assertEqual(rc == 0, bool(allowed), (classes, makers, out))
                rc == 0 and self.assertIn(out.split("worker: ")[1].split()[0], allowed, out)
        self.assertEqual((tried, gave_up), (324, 81))                                # 81: every worker shares the author's maker


if __name__ == "__main__":
    unittest.main()
